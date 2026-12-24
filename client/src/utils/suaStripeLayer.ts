import type {
	CustomLayerInterface,
	CustomRenderMethodInput,
	Map as Maplibre,
	MapSourceDataEvent,
} from "maplibre-gl";
import { getAirspaceColor, hexToRgb, isSuaMoaType } from "./airspaceColors.ts";

export const SUA_STRIPE_LAYER_ID = "airspaces-sua-pinstripes";

const AIRSPACE_SOURCE_ID = "src-airspaces";
const AIRSPACE_SOURCE_LAYER = "airspaces";

const STENCIL_BIT_MOA = 0x01;
const STENCIL_BIT_PRW = 0x02;
const STENCIL_BIT_POLY = 0x04;

const PRW_STRIPE_OPACITY = 0.42;
const MOA_STRIPE_OPACITY = 0.35;
const INNER_TINT_OPACITY = 0.06;

// Subdivide long polygon edges (> ~2.8 deg at equator) so edges curve cleanly in Globe mode.
const MAX_MERCATOR_SEGMENT_LEN = 0.008;
const MIN_MERCATOR_SEGMENT_LEN = 1e-10;
const MAX_MERCATOR_LAT = 85.051129;

// Tile-edge pad in tile-fraction units: > max band width (8/512 = 0.015625) so real edges
// just outside a tile still contribute their inward band into the tile, while < MapLibre's
// overzoom slice buffer (128/4096 = 0.03125) so artificial clip-wall edges are skipped.
const TILE_EDGE_KEEP_PAD_FRACTION = 0.024;
const TILE_CLIP_EPS = 1e-9;

export interface SuaTileCoord {
	z: number;
	x: number;
	y: number;
}

export interface SuaPolygonDrawItem {
	isMoa: boolean;
	minX: number;
	minY: number;
	maxX: number;
	maxY: number;
	clipMinX: number;
	clipMinY: number;
	clipMaxX: number;
	clipMaxY: number;
	fanStart: number;
	fanCount: number;
	capStart: number;
	capCount: number;
}

export interface SuaGeometryBatch {
	originX: number;
	originY: number;
	simpleVertices: Float32Array;
	capsuleVertices: Float32Array;
	polygons: SuaPolygonDrawItem[];
}

export function lngLatToMercator(lng: number, lat: number): [number, number] {
	const x = (lng + 180) / 360;
	const clampedLat = Math.max(
		-MAX_MERCATOR_LAT,
		Math.min(MAX_MERCATOR_LAT, lat),
	);
	const rad = (clampedLat * Math.PI) / 180;
	const y = 0.5 - Math.log(Math.tan(Math.PI / 4 + rad / 2)) / (2 * Math.PI);
	return [x, y];
}

export function computeSuaBandWidthCssPx(zoom: number): number {
	const t = Math.max(0, Math.min(1, (zoom - 4) / 6));
	return 5 + 3 * t;
}

export function computeSuaBandWidthMercator(zoom: number): number {
	const worldSize = 512 * 2 ** zoom;
	return computeSuaBandWidthCssPx(zoom) / worldSize;
}

/**
 * Computes `mainMatrix * Translate(dx, dy, 0)` in Float64 before narrowing to Float32,
 * preserving sub-pixel precision for Mercator coordinates even at z16+.
 */
export function buildShiftedMercatorMatrix(
	mainMatrix: ArrayLike<number>,
	dx: number,
	dy: number,
): Float32Array {
	const out = new Float32Array(16);
	for (let i = 0; i < 12; i++) {
		out[i] = mainMatrix[i];
	}
	for (let row = 0; row < 4; row++) {
		out[12 + row] =
			mainMatrix[12 + row] + dx * mainMatrix[row] + dy * mainMatrix[4 + row];
	}
	return out;
}

interface RawSuaPolygon {
	isMoa: boolean;
	rings: [number, number][][];
	minX: number;
	minY: number;
	maxX: number;
	maxY: number;
	clipMinX: number;
	clipMinY: number;
	clipMaxX: number;
	clipMaxY: number;
	edgeKeepMinX: number;
	edgeKeepMinY: number;
	edgeKeepMaxX: number;
	edgeKeepMaxY: number;
	hasTileClip: boolean;
}

function quantizeCoord(v: number): number {
	return Math.round(v * 1e5);
}

function buildPolygonDedupKey(
	isMoa: boolean,
	tile: SuaTileCoord | undefined,
	rings: number[][][],
): string | null {
	const outer = rings[0];
	if (!outer || outer.length < 3) return null;
	const n = outer.length;
	const p0 = outer[0];
	const p1 = outer[Math.floor(n / 4)];
	const p2 = outer[Math.floor(n / 2)];
	const p3 = outer[Math.floor((3 * n) / 4)];
	const tilePrefix = tile ? `${tile.z}/${tile.x}/${tile.y}` : "global";
	return `${tilePrefix}:${isMoa ? 1 : 0}:${rings.length}:${n}:${quantizeCoord(p0[0])},${quantizeCoord(p0[1])}:${quantizeCoord(p1[0])},${quantizeCoord(p1[1])}:${quantizeCoord(p2[0])},${quantizeCoord(p2[1])}:${quantizeCoord(p3[0])},${quantizeCoord(p3[1])}`;
}

function convertAndSubdivideRing(ring: number[][]): [number, number][] {
	const raw: [number, number][] = [];
	for (let i = 0; i < ring.length; i++) {
		const coord = ring[i];
		if (!coord || coord.length < 2) continue;
		const pt = lngLatToMercator(coord[0], coord[1]);
		if (raw.length > 0) {
			const prev = raw[raw.length - 1];
			if (
				Math.hypot(pt[0] - prev[0], pt[1] - prev[1]) < MIN_MERCATOR_SEGMENT_LEN
			) {
				continue;
			}
		}
		raw.push(pt);
	}
	if (raw.length >= 2) {
		const first = raw[0];
		const last = raw[raw.length - 1];
		if (
			Math.hypot(last[0] - first[0], last[1] - first[1]) <
			MIN_MERCATOR_SEGMENT_LEN
		) {
			raw.pop();
		}
	}
	if (raw.length < 3) return [];

	const out: [number, number][] = [];
	for (let i = 0; i < raw.length; i++) {
		const a = raw[i];
		const b = raw[(i + 1) % raw.length];
		out.push(a);
		const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
		if (len > MAX_MERCATOR_SEGMENT_LEN) {
			const steps = Math.ceil(len / MAX_MERCATOR_SEGMENT_LEN);
			for (let s = 1; s < steps; s++) {
				const t = s / steps;
				out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
			}
		}
	}
	return out;
}

function segmentIntersectsBox(
	ax: number,
	ay: number,
	bx: number,
	by: number,
	minX: number,
	minY: number,
	maxX: number,
	maxY: number,
): boolean {
	if (Math.max(ax, bx) < minX || Math.min(ax, bx) > maxX) return false;
	if (Math.max(ay, by) < minY || Math.min(ay, by) > maxY) return false;
	return true;
}

export interface SuaFeatureLike {
	properties?: Record<string, unknown> | null;
	tile?: SuaTileCoord;
	geometry?: {
		type?: string;
		coordinates?: unknown;
	} | null;
}

export function buildSuaPolygonBatch(
	features: readonly SuaFeatureLike[],
): SuaGeometryBatch {
	const seen = new Set<string>();
	const rawPolys: RawSuaPolygon[] = [];
	let globalMinX = Infinity;
	let globalMinY = Infinity;
	let globalMaxX = -Infinity;
	let globalMaxY = -Infinity;

	const pushPolygonCoords = (
		isMoa: boolean,
		tile: SuaTileCoord | undefined,
		ringsRaw: number[][][],
	) => {
		const key = buildPolygonDedupKey(isMoa, tile, ringsRaw);
		if (!key || seen.has(key)) return;
		seen.add(key);

		const rings: [number, number][][] = [];
		let minX = Infinity;
		let minY = Infinity;
		let maxX = -Infinity;
		let maxY = -Infinity;

		for (let r = 0; r < ringsRaw.length; r++) {
			const converted = convertAndSubdivideRing(ringsRaw[r]);
			if (converted.length < 3) {
				if (r === 0) return;
				continue;
			}
			for (let i = 0; i < converted.length; i++) {
				const [x, y] = converted[i];
				if (x < minX) minX = x;
				if (x > maxX) maxX = x;
				if (y < minY) minY = y;
				if (y > maxY) maxY = y;
			}
			rings.push(converted);
		}
		if (rings.length === 0) return;

		let hasTileClip = false;
		let clipMinX = -1e6;
		let clipMinY = -1e6;
		let clipMaxX = 1e6;
		let clipMaxY = 1e6;
		let edgeKeepMinX = -1e6;
		let edgeKeepMinY = -1e6;
		let edgeKeepMaxX = 1e6;
		let edgeKeepMaxY = 1e6;

		if (tile) {
			hasTileClip = true;
			const tileSize = 1 / 2 ** tile.z;
			const tMinX = tile.x * tileSize;
			const tMaxX = (tile.x + 1) * tileSize;
			const tMinY = tile.y * tileSize;
			const tMaxY = (tile.y + 1) * tileSize;
			clipMinX = tMinX - TILE_CLIP_EPS;
			clipMinY = tMinY - TILE_CLIP_EPS;
			clipMaxX = tMaxX + TILE_CLIP_EPS;
			clipMaxY = tMaxY + TILE_CLIP_EPS;
			const edgePad = tileSize * TILE_EDGE_KEEP_PAD_FRACTION;
			edgeKeepMinX = tMinX - edgePad;
			edgeKeepMinY = tMinY - edgePad;
			edgeKeepMaxX = tMaxX + edgePad;
			edgeKeepMaxY = tMaxY + edgePad;

			// Skip polygons whose entire boundary lies outside the tile + band pad
			// (e.g., overzoom-sliced interior rectangles of R-2508 at [-128, 4224]).
			let hasVisibleBoundaryEdge = false;
			outerLoop: for (let r = 0; r < rings.length; r++) {
				const ring = rings[r];
				const n = ring.length;
				for (let i = 0; i < n; i++) {
					const a = ring[i];
					const b = ring[(i + 1) % n];
					if (
						segmentIntersectsBox(
							a[0],
							a[1],
							b[0],
							b[1],
							edgeKeepMinX,
							edgeKeepMinY,
							edgeKeepMaxX,
							edgeKeepMaxY,
						)
					) {
						hasVisibleBoundaryEdge = true;
						break outerLoop;
					}
				}
			}
			if (!hasVisibleBoundaryEdge) return;
		}

		if (minX < globalMinX) globalMinX = minX;
		if (maxX > globalMaxX) globalMaxX = maxX;
		if (minY < globalMinY) globalMinY = minY;
		if (maxY > globalMaxY) globalMaxY = maxY;

		rawPolys.push({
			isMoa,
			rings,
			minX,
			minY,
			maxX,
			maxY,
			clipMinX,
			clipMinY,
			clipMaxX,
			clipMaxY,
			edgeKeepMinX,
			edgeKeepMinY,
			edgeKeepMaxX,
			edgeKeepMaxY,
			hasTileClip,
		});
	};

	for (let fIdx = 0; fIdx < features.length; fIdx++) {
		const feat = features[fIdx];
		const props = feat.properties;
		if (!props || props.is_sua !== true || props.type === "E") continue;
		const geom = feat.geometry;
		if (!geom || !geom.coordinates) continue;
		const isMoa = isSuaMoaType(String(props.type ?? ""));

		if (geom.type === "Polygon") {
			pushPolygonCoords(isMoa, feat.tile, geom.coordinates as number[][][]);
		} else if (geom.type === "MultiPolygon") {
			const polys = geom.coordinates as number[][][][];
			for (let pIdx = 0; pIdx < polys.length; pIdx++) {
				pushPolygonCoords(isMoa, feat.tile, polys[pIdx]);
			}
		}
	}

	if (rawPolys.length === 0) {
		return {
			originX: 0,
			originY: 0,
			simpleVertices: new Float32Array(0),
			capsuleVertices: new Float32Array(0),
			polygons: [],
		};
	}

	const originX = (globalMinX + globalMaxX) * 0.5;
	const originY = (globalMinY + globalMaxY) * 0.5;

	let totalFanEdges = 0;
	let totalCapEdges = 0;
	for (let i = 0; i < rawPolys.length; i++) {
		const poly = rawPolys[i];
		for (let r = 0; r < poly.rings.length; r++) {
			const ring = poly.rings[r];
			const n = ring.length;
			totalFanEdges += n;
			for (let e = 0; e < n; e++) {
				const a = ring[e];
				const b = ring[(e + 1) % n];
				if (
					!poly.hasTileClip ||
					segmentIntersectsBox(
						a[0],
						a[1],
						b[0],
						b[1],
						poly.edgeKeepMinX,
						poly.edgeKeepMinY,
						poly.edgeKeepMaxX,
						poly.edgeKeepMaxY,
					)
				) {
					totalCapEdges++;
				}
			}
		}
	}

	// Simple buffer: 3 vertices per edge (reused for both Step A XOR fill and Step C ZERO clear).
	const simpleVertices = new Float32Array(totalFanEdges * 3 * 2);
	// Capsule buffer: 6 vertices per kept edge × 7 floats (relMidX, relMidY, tx, ty, halfLen, sx, sy).
	const capsuleVertices = new Float32Array(totalCapEdges * 6 * 7);
	const polygons: SuaPolygonDrawItem[] = [];

	let simpleVertCursor = 0;
	let capVertCursor = 0;

	const writeSimpleVert = (rx: number, ry: number) => {
		const o = simpleVertCursor * 2;
		simpleVertices[o] = rx;
		simpleVertices[o + 1] = ry;
		simpleVertCursor++;
	};

	const writeCapVert = (
		mx: number,
		my: number,
		tx: number,
		ty: number,
		halfLen: number,
		sx: number,
		sy: number,
	) => {
		const o = capVertCursor * 7;
		capsuleVertices[o] = mx;
		capsuleVertices[o + 1] = my;
		capsuleVertices[o + 2] = tx;
		capsuleVertices[o + 3] = ty;
		capsuleVertices[o + 4] = halfLen;
		capsuleVertices[o + 5] = sx;
		capsuleVertices[o + 6] = sy;
		capVertCursor++;
	};

	for (let pIdx = 0; pIdx < rawPolys.length; pIdx++) {
		const poly = rawPolys[pIdx];
		const anchorRx = (poly.minX + poly.maxX) * 0.5 - originX;
		const anchorRy = (poly.minY + poly.maxY) * 0.5 - originY;

		const fanStart = simpleVertCursor;
		const capStart = capVertCursor;

		for (let r = 0; r < poly.rings.length; r++) {
			const ring = poly.rings[r];
			const n = ring.length;
			for (let i = 0; i < n; i++) {
				const a = ring[i];
				const b = ring[(i + 1) % n];
				const ax = a[0] - originX;
				const ay = a[1] - originY;
				const bx = b[0] - originX;
				const by = b[1] - originY;

				// Always emit full closed ring into Step A even-odd XOR fan so interior parity is exact.
				writeSimpleVert(anchorRx, anchorRy);
				writeSimpleVert(ax, ay);
				writeSimpleVert(bx, by);

				if (
					poly.hasTileClip &&
					!segmentIntersectsBox(
						a[0],
						a[1],
						b[0],
						b[1],
						poly.edgeKeepMinX,
						poly.edgeKeepMinY,
						poly.edgeKeepMaxX,
						poly.edgeKeepMaxY,
					)
				) {
					continue;
				}

				const dx = bx - ax;
				const dy = by - ay;
				const len = Math.hypot(dx, dy);
				if (len < MIN_MERCATOR_SEGMENT_LEN) continue;
				const tx = dx / len;
				const ty = dy / len;
				const mx = (ax + bx) * 0.5;
				const my = (ay + by) * 0.5;
				const halfLen = len * 0.5;

				writeCapVert(mx, my, tx, ty, halfLen, -1, -1);
				writeCapVert(mx, my, tx, ty, halfLen, 1, -1);
				writeCapVert(mx, my, tx, ty, halfLen, 1, 1);
				writeCapVert(mx, my, tx, ty, halfLen, -1, -1);
				writeCapVert(mx, my, tx, ty, halfLen, 1, 1);
				writeCapVert(mx, my, tx, ty, halfLen, -1, 1);
			}
		}

		const fanCount = simpleVertCursor - fanStart;
		const capCount = capVertCursor - capStart;
		if (capCount === 0) {
			simpleVertCursor = fanStart;
			continue;
		}

		polygons.push({
			isMoa: poly.isMoa,
			minX: poly.hasTileClip ? Math.max(poly.minX, poly.clipMinX) : poly.minX,
			minY: poly.hasTileClip ? Math.max(poly.minY, poly.clipMinY) : poly.minY,
			maxX: poly.hasTileClip ? Math.min(poly.maxX, poly.clipMaxX) : poly.maxX,
			maxY: poly.hasTileClip ? Math.min(poly.maxY, poly.clipMaxY) : poly.maxY,
			clipMinX: poly.clipMinX - originX,
			clipMinY: poly.clipMinY - originY,
			clipMaxX: poly.clipMaxX - originX,
			clipMaxY: poly.clipMaxY - originY,
			fanStart,
			fanCount,
			capStart,
			capCount,
		});
	}

	return {
		originX,
		originY,
		simpleVertices:
			simpleVertCursor * 2 === simpleVertices.length
				? simpleVertices
				: simpleVertices.subarray(0, simpleVertCursor * 2),
		capsuleVertices:
			capVertCursor * 7 === capsuleVertices.length
				? capsuleVertices
				: capsuleVertices.subarray(0, capVertCursor * 7),
		polygons,
	};
}

// ---------------------------------------------------------------------------
// GLSL ES 3.00 shaders
// ---------------------------------------------------------------------------

const MERCATOR_SIMPLE_VS = `#version 300 es
precision highp float;
uniform mat4 u_matrix;
layout(location = 0) in vec2 a_relPos;
void main() {
	gl_Position = u_matrix * vec4(a_relPos, 0.0, 1.0);
}`;

const EMPTY_FS = `#version 300 es
precision highp float;
out vec4 fragColor;
void main() {
	fragColor = vec4(0.0);
}`;

const MERCATOR_CAPSULE_VS = `#version 300 es
precision highp float;
uniform mat4 u_matrix;
uniform float u_bandWidthMerc;
layout(location = 0) in vec2 a_relMid;
layout(location = 1) in vec2 a_tangent;
layout(location = 2) in float a_halfLen;
layout(location = 3) in vec2 a_corner;
out float v_u;
out float v_v;
out float v_halfLenW;
out vec2 v_relPos;
void main() {
	float w = u_bandWidthMerc;
	vec2 normal = vec2(-a_tangent.y, a_tangent.x);
	vec2 offset = a_corner.x * (a_halfLen + w) * a_tangent
		+ a_corner.y * w * normal;
	vec2 relPos = a_relMid + offset;
	gl_Position = u_matrix * vec4(relPos, 0.0, 1.0);
	float halfLenW = a_halfLen / max(w, 1e-12);
	v_u = a_corner.x * (halfLenW + 1.0);
	v_v = a_corner.y;
	v_halfLenW = halfLenW;
	v_relPos = relPos;
}`;

const MERCATOR_CAPSULE_FS = `#version 300 es
precision highp float;
uniform vec4 u_tileClip;
in float v_u;
in float v_v;
in float v_halfLenW;
in vec2 v_relPos;
out vec4 fragColor;
void main() {
	if (v_relPos.x < u_tileClip.x || v_relPos.x > u_tileClip.z ||
		v_relPos.y < u_tileClip.y || v_relPos.y > u_tileClip.w) {
		discard;
	}
	float dx = max(abs(v_u) - v_halfLenW, 0.0);
	if (dx * dx + v_v * v_v > 1.0) discard;
	fragColor = vec4(0.0);
}`;

function buildGlobeSimpleVS(prelude: string, define: string): string {
	return `#version 300 es
precision highp float;
${prelude}
${define}
uniform vec2 u_origin;
layout(location = 0) in vec2 a_relPos;
out float v_depth;
void main() {
	gl_Position = projectTile(u_origin + a_relPos);
	v_depth = gl_Position.z / gl_Position.w;
}`;
}

const GLOBE_SIMPLE_FS = `#version 300 es
precision highp float;
in float v_depth;
out vec4 fragColor;
void main() {
	if (v_depth > 1.0) discard;
	fragColor = vec4(0.0);
}`;

function buildGlobeCapsuleVS(prelude: string, define: string): string {
	return `#version 300 es
precision highp float;
${prelude}
${define}
uniform vec2 u_origin;
uniform float u_bandWidthMerc;
layout(location = 0) in vec2 a_relMid;
layout(location = 1) in vec2 a_tangent;
layout(location = 2) in float a_halfLen;
layout(location = 3) in vec2 a_corner;
out float v_u;
out float v_v;
out float v_halfLenW;
out float v_depth;
out vec2 v_relPos;
void main() {
	vec2 mercMid = u_origin + a_relMid;
	float w = u_bandWidthMerc * projectLineThickness(mercMid.y);
	vec2 normal = vec2(-a_tangent.y, a_tangent.x);
	vec2 offset = a_corner.x * (a_halfLen + w) * a_tangent
		+ a_corner.y * w * normal;
	vec2 relPos = a_relMid + offset;
	gl_Position = projectTile(u_origin + relPos);
	v_depth = gl_Position.z / gl_Position.w;
	float halfLenW = a_halfLen / max(w, 1e-12);
	v_u = a_corner.x * (halfLenW + 1.0);
	v_v = a_corner.y;
	v_halfLenW = halfLenW;
	v_relPos = relPos;
}`;
}

const GLOBE_CAPSULE_FS = `#version 300 es
precision highp float;
uniform vec4 u_tileClip;
in float v_u;
in float v_v;
in float v_halfLenW;
in float v_depth;
in vec2 v_relPos;
out vec4 fragColor;
void main() {
	if (v_depth > 1.0) discard;
	if (v_relPos.x < u_tileClip.x || v_relPos.x > u_tileClip.z ||
		v_relPos.y < u_tileClip.y || v_relPos.y > u_tileClip.w) {
		discard;
	}
	float dx = max(abs(v_u) - v_halfLenW, 0.0);
	if (dx * dx + v_v * v_v > 1.0) discard;
	fragColor = vec4(0.0);
}`;

const FULLSCREEN_VS = `#version 300 es
precision highp float;
out vec2 v_uv;
void main() {
	vec2 pos = vec2(
		gl_VertexID == 1 ? 3.0 : -1.0,
		gl_VertexID == 2 ? 3.0 : -1.0
	);
	v_uv = pos * 0.5 + 0.5;
	gl_Position = vec4(pos, 0.0, 1.0);
}`;

const STRIPE_FS = `#version 300 es
precision highp float;
uniform vec3 u_color;
uniform float u_stripeOpacity;
uniform float u_tintOpacity;
uniform float u_dpr;
uniform float u_fbHeight;
out vec4 fragColor;
void main() {
	// Single continuous screen-space coordinate system: x_css + y_css_down = const
	// produces seamless 45-degree '/' diagonal pinstripes across every corner & edge.
	vec2 cssPos = vec2(gl_FragCoord.x, u_fbHeight - gl_FragCoord.y) / u_dpr;
	float diag = cssPos.x + cssPos.y;
	const float period = 12.0;
	float phase = mod(diag, period);
	float distToStripe = min(phase, period - phase);
	const float halfWidth = 1.55;
	float aa = (0.75 * 1.41421356) / u_dpr;
	float stripeMask = 1.0 - smoothstep(halfWidth - aa, halfWidth + aa, distToStripe);
	float alpha = mix(u_tintOpacity, u_stripeOpacity, stripeMask);
	fragColor = vec4(u_color * alpha, alpha);
}`;

const COMPOSITE_FS = `#version 300 es
precision highp float;
uniform sampler2D u_tex;
in vec2 v_uv;
out vec4 fragColor;
void main() {
	fragColor = texture(u_tex, v_uv);
}`;

function compileShader(
	gl: WebGL2RenderingContext,
	type: number,
	source: string,
): WebGLShader | null {
	const shader = gl.createShader(type);
	if (!shader) return null;
	gl.shaderSource(shader, source);
	gl.compileShader(shader);
	if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
		console.error(
			"SuaStripeLayer shader compile failed:",
			gl.getShaderInfoLog(shader),
		);
		gl.deleteShader(shader);
		return null;
	}
	return shader;
}

function createProgram(
	gl: WebGL2RenderingContext,
	vsSource: string,
	fsSource: string,
): WebGLProgram | null {
	const vs = compileShader(gl, gl.VERTEX_SHADER, vsSource);
	const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSource);
	if (!vs || !fs) {
		if (vs) gl.deleteShader(vs);
		if (fs) gl.deleteShader(fs);
		return null;
	}
	const prog = gl.createProgram();
	if (!prog) {
		gl.deleteShader(vs);
		gl.deleteShader(fs);
		return null;
	}
	gl.attachShader(prog, vs);
	gl.attachShader(prog, fs);
	gl.linkProgram(prog);
	gl.deleteShader(vs);
	gl.deleteShader(fs);
	if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
		console.error(
			"SuaStripeLayer program link failed:",
			gl.getProgramInfoLog(prog),
		);
		gl.deleteProgram(prog);
		return null;
	}
	return prog;
}

interface GlobePrograms {
	variantName: string;
	simpleProg: WebGLProgram;
	simpleOriginLoc: WebGLUniformLocation | null;
	simpleProjMatrixLoc: WebGLUniformLocation | null;
	simpleFallbackMatrixLoc: WebGLUniformLocation | null;
	simpleTileMercLoc: WebGLUniformLocation | null;
	simpleClipPlaneLoc: WebGLUniformLocation | null;
	simpleTransitionLoc: WebGLUniformLocation | null;
	capsuleProg: WebGLProgram;
	capsuleOriginLoc: WebGLUniformLocation | null;
	capsuleWidthLoc: WebGLUniformLocation | null;
	capsuleTileClipLoc: WebGLUniformLocation | null;
	capsuleProjMatrixLoc: WebGLUniformLocation | null;
	capsuleFallbackMatrixLoc: WebGLUniformLocation | null;
	capsuleTileMercLoc: WebGLUniformLocation | null;
	capsuleClipPlaneLoc: WebGLUniformLocation | null;
	capsuleTransitionLoc: WebGLUniformLocation | null;
}

interface OffscreenFboState {
	width: number;
	height: number;
	samples: number;
	msaaFbo: WebGLFramebuffer | null;
	msaaColorRb: WebGLRenderbuffer | null;
	msaaDepthStencilRb: WebGLRenderbuffer | null;
	resolveFbo: WebGLFramebuffer;
	resolveColorTex: WebGLTexture;
	resolveDepthStencilRb: WebGLRenderbuffer | null;
}

interface SavedGlState {
	framebuffer: WebGLFramebuffer | null;
	readFramebuffer: WebGLFramebuffer | null;
	drawFramebuffer: WebGLFramebuffer | null;
	viewport: Int32Array;
	scissorTest: boolean;
	program: WebGLProgram | null;
	vao: WebGLVertexArrayObject | null;
	arrayBuffer: WebGLBuffer | null;
	activeTexture: number;
	texture0: WebGLTexture | null;
	blend: boolean;
	blendSrcRgb: number;
	blendDstRgb: number;
	blendSrcAlpha: number;
	blendDstAlpha: number;
	blendEqRgb: number;
	blendEqAlpha: number;
	colorMask: boolean[];
	depthTest: boolean;
	depthMask: boolean;
	cullFace: boolean;
	stencilTest: boolean;
	stencilWriteMask: number;
	stencilBackWriteMask: number;
	stencilFunc: number;
	stencilRef: number;
	stencilValueMask: number;
	stencilFail: number;
	stencilPassDepthFail: number;
	stencilPassDepthPass: number;
	stencilBackFunc: number;
	stencilBackRef: number;
	stencilBackValueMask: number;
	stencilBackFail: number;
	stencilBackPassDepthFail: number;
	stencilBackPassDepthPass: number;
	clearColor: Float32Array;
	clearStencil: number;
}

function saveGlState(gl: WebGL2RenderingContext): SavedGlState {
	const activeTexture = gl.getParameter(gl.ACTIVE_TEXTURE) as number;
	gl.activeTexture(gl.TEXTURE0);
	const texture0 = gl.getParameter(
		gl.TEXTURE_BINDING_2D,
	) as WebGLTexture | null;
	gl.activeTexture(activeTexture);

	return {
		framebuffer: gl.getParameter(
			gl.FRAMEBUFFER_BINDING,
		) as WebGLFramebuffer | null,
		readFramebuffer: gl.getParameter(
			gl.READ_FRAMEBUFFER_BINDING,
		) as WebGLFramebuffer | null,
		drawFramebuffer: gl.getParameter(
			gl.DRAW_FRAMEBUFFER_BINDING,
		) as WebGLFramebuffer | null,
		viewport: gl.getParameter(gl.VIEWPORT) as Int32Array,
		scissorTest: gl.isEnabled(gl.SCISSOR_TEST),
		program: gl.getParameter(gl.CURRENT_PROGRAM) as WebGLProgram | null,
		vao: gl.getParameter(
			gl.VERTEX_ARRAY_BINDING,
		) as WebGLVertexArrayObject | null,
		arrayBuffer: gl.getParameter(gl.ARRAY_BUFFER_BINDING) as WebGLBuffer | null,
		activeTexture,
		texture0,
		blend: gl.isEnabled(gl.BLEND),
		blendSrcRgb: gl.getParameter(gl.BLEND_SRC_RGB) as number,
		blendDstRgb: gl.getParameter(gl.BLEND_DST_RGB) as number,
		blendSrcAlpha: gl.getParameter(gl.BLEND_SRC_ALPHA) as number,
		blendDstAlpha: gl.getParameter(gl.BLEND_DST_ALPHA) as number,
		blendEqRgb: gl.getParameter(gl.BLEND_EQUATION_RGB) as number,
		blendEqAlpha: gl.getParameter(gl.BLEND_EQUATION_ALPHA) as number,
		colorMask: gl.getParameter(gl.COLOR_WRITEMASK) as boolean[],
		depthTest: gl.isEnabled(gl.DEPTH_TEST),
		depthMask: gl.getParameter(gl.DEPTH_WRITEMASK) as boolean,
		cullFace: gl.isEnabled(gl.CULL_FACE),
		stencilTest: gl.isEnabled(gl.STENCIL_TEST),
		stencilWriteMask: gl.getParameter(gl.STENCIL_WRITEMASK) as number,
		stencilBackWriteMask: gl.getParameter(gl.STENCIL_BACK_WRITEMASK) as number,
		stencilFunc: gl.getParameter(gl.STENCIL_FUNC) as number,
		stencilRef: gl.getParameter(gl.STENCIL_REF) as number,
		stencilValueMask: gl.getParameter(gl.STENCIL_VALUE_MASK) as number,
		stencilFail: gl.getParameter(gl.STENCIL_FAIL) as number,
		stencilPassDepthFail: gl.getParameter(gl.STENCIL_PASS_DEPTH_FAIL) as number,
		stencilPassDepthPass: gl.getParameter(gl.STENCIL_PASS_DEPTH_PASS) as number,
		stencilBackFunc: gl.getParameter(gl.STENCIL_BACK_FUNC) as number,
		stencilBackRef: gl.getParameter(gl.STENCIL_BACK_REF) as number,
		stencilBackValueMask: gl.getParameter(gl.STENCIL_BACK_VALUE_MASK) as number,
		stencilBackFail: gl.getParameter(gl.STENCIL_BACK_FAIL) as number,
		stencilBackPassDepthFail: gl.getParameter(
			gl.STENCIL_BACK_PASS_DEPTH_FAIL,
		) as number,
		stencilBackPassDepthPass: gl.getParameter(
			gl.STENCIL_BACK_PASS_DEPTH_PASS,
		) as number,
		clearColor: gl.getParameter(gl.COLOR_CLEAR_VALUE) as Float32Array,
		clearStencil: gl.getParameter(gl.STENCIL_CLEAR_VALUE) as number,
	};
}

function bindProgram(
	gl: WebGL2RenderingContext,
	program: WebGLProgram | null,
): void {
	// biome-ignore lint/correctness/useHookAtTopLevel: WebGL2 gl.useProgram is not a React hook
	gl.useProgram(program);
}

function restoreGlState(gl: WebGL2RenderingContext, s: SavedGlState): void {
	gl.bindFramebuffer(gl.FRAMEBUFFER, s.framebuffer);
	gl.bindFramebuffer(gl.READ_FRAMEBUFFER, s.readFramebuffer);
	gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, s.drawFramebuffer);
	gl.viewport(s.viewport[0], s.viewport[1], s.viewport[2], s.viewport[3]);
	if (s.scissorTest) gl.enable(gl.SCISSOR_TEST);
	else gl.disable(gl.SCISSOR_TEST);

	bindProgram(gl, s.program);
	gl.bindVertexArray(s.vao);
	gl.bindBuffer(gl.ARRAY_BUFFER, s.arrayBuffer);

	gl.activeTexture(gl.TEXTURE0);
	gl.bindTexture(gl.TEXTURE_2D, s.texture0);
	gl.activeTexture(s.activeTexture);

	if (s.blend) gl.enable(gl.BLEND);
	else gl.disable(gl.BLEND);
	gl.blendFuncSeparate(
		s.blendSrcRgb,
		s.blendDstRgb,
		s.blendSrcAlpha,
		s.blendDstAlpha,
	);
	gl.blendEquationSeparate(s.blendEqRgb, s.blendEqAlpha);

	gl.colorMask(s.colorMask[0], s.colorMask[1], s.colorMask[2], s.colorMask[3]);
	if (s.depthTest) gl.enable(gl.DEPTH_TEST);
	else gl.disable(gl.DEPTH_TEST);
	gl.depthMask(s.depthMask);
	if (s.cullFace) gl.enable(gl.CULL_FACE);
	else gl.disable(gl.CULL_FACE);

	if (s.stencilTest) gl.enable(gl.STENCIL_TEST);
	else gl.disable(gl.STENCIL_TEST);
	gl.stencilMaskSeparate(gl.FRONT, s.stencilWriteMask);
	gl.stencilMaskSeparate(gl.BACK, s.stencilBackWriteMask);
	gl.stencilFuncSeparate(
		gl.FRONT,
		s.stencilFunc,
		s.stencilRef,
		s.stencilValueMask,
	);
	gl.stencilFuncSeparate(
		gl.BACK,
		s.stencilBackFunc,
		s.stencilBackRef,
		s.stencilBackValueMask,
	);
	gl.stencilOpSeparate(
		gl.FRONT,
		s.stencilFail,
		s.stencilPassDepthFail,
		s.stencilPassDepthPass,
	);
	gl.stencilOpSeparate(
		gl.BACK,
		s.stencilBackFail,
		s.stencilBackPassDepthFail,
		s.stencilBackPassDepthPass,
	);

	gl.clearColor(
		s.clearColor[0],
		s.clearColor[1],
		s.clearColor[2],
		s.clearColor[3],
	);
	gl.clearStencil(s.clearStencil);
}

export interface SuaStripeLayerOptions {
	enabled: boolean;
	isDarkMap: boolean;
}

export class SuaStripeLayer implements CustomLayerInterface {
	readonly id = SUA_STRIPE_LAYER_ID;
	readonly type = "custom" as const;
	readonly renderingMode = "2d" as const;

	private map: Maplibre | null = null;
	private enabled: boolean;
	private isDarkMap: boolean;

	private mercSimpleProg: WebGLProgram | null = null;
	private mercSimpleMatrixLoc: WebGLUniformLocation | null = null;

	private mercCapsuleProg: WebGLProgram | null = null;
	private mercCapsuleMatrixLoc: WebGLUniformLocation | null = null;
	private mercCapsuleWidthLoc: WebGLUniformLocation | null = null;
	private mercCapsuleTileClipLoc: WebGLUniformLocation | null = null;

	private stripeProg: WebGLProgram | null = null;
	private stripeColorLoc: WebGLUniformLocation | null = null;
	private stripeOpacityLoc: WebGLUniformLocation | null = null;
	private stripeTintOpacityLoc: WebGLUniformLocation | null = null;
	private stripeDprLoc: WebGLUniformLocation | null = null;
	private stripeFbHeightLoc: WebGLUniformLocation | null = null;

	private compositeProg: WebGLProgram | null = null;
	private compositeTexLoc: WebGLUniformLocation | null = null;

	private globePrograms: GlobePrograms | null = null;

	private simpleVao: WebGLVertexArrayObject | null = null;
	private simpleVbo: WebGLBuffer | null = null;
	private capsuleVao: WebGLVertexArrayObject | null = null;
	private capsuleVbo: WebGLBuffer | null = null;
	private emptyVao: WebGLVertexArrayObject | null = null;

	private fbo: OffscreenFboState | null = null;
	private fboWarned = false;

	private batch: SuaGeometryBatch = {
		originX: 0,
		originY: 0,
		simpleVertices: new Float32Array(0),
		capsuleVertices: new Float32Array(0),
		polygons: [],
	};
	private gpuDirty = true;
	private refreshRaf: number | null = null;
	private detachListeners: (() => void) | null = null;

	constructor(options: SuaStripeLayerOptions) {
		this.enabled = options.enabled;
		this.isDarkMap = options.isDarkMap;
	}

	setConfig(options: SuaStripeLayerOptions): void {
		const enabledChanged = this.enabled !== options.enabled;
		const themeChanged = this.isDarkMap !== options.isDarkMap;
		this.enabled = options.enabled;
		this.isDarkMap = options.isDarkMap;
		if (!this.map) return;
		if (enabledChanged && this.enabled) {
			this.scheduleRefresh();
		}
		if (enabledChanged || themeChanged) {
			this.map.triggerRepaint();
		}
	}

	onAdd(map: Maplibre, gl: WebGL2RenderingContext): void {
		this.map = map;
		this.initGlResources(gl);

		const onSourceData = (ev: MapSourceDataEvent) => {
			if (ev.sourceId === AIRSPACE_SOURCE_ID) {
				this.scheduleRefresh();
			}
		};
		const onMapChanged = () => {
			this.scheduleRefresh();
		};

		map.on("sourcedata", onSourceData);
		map.on("moveend", onMapChanged);
		map.on("idle", onMapChanged);
		this.detachListeners = () => {
			map.off("sourcedata", onSourceData);
			map.off("moveend", onMapChanged);
			map.off("idle", onMapChanged);
		};

		if (this.enabled) {
			this.refreshGeometryNow();
		}
	}

	onRemove(_map: Maplibre, gl: WebGL2RenderingContext): void {
		this.detachListeners?.();
		this.detachListeners = null;
		if (this.refreshRaf !== null) {
			cancelAnimationFrame(this.refreshRaf);
			this.refreshRaf = null;
		}
		this.disposeGlResources(gl);
		this.map = null;
	}

	private initGlResources(gl: WebGL2RenderingContext): void {
		this.disposeGlResources(gl);

		this.mercSimpleProg = createProgram(gl, MERCATOR_SIMPLE_VS, EMPTY_FS);
		if (this.mercSimpleProg) {
			this.mercSimpleMatrixLoc = gl.getUniformLocation(
				this.mercSimpleProg,
				"u_matrix",
			);
		}

		this.mercCapsuleProg = createProgram(
			gl,
			MERCATOR_CAPSULE_VS,
			MERCATOR_CAPSULE_FS,
		);
		if (this.mercCapsuleProg) {
			this.mercCapsuleMatrixLoc = gl.getUniformLocation(
				this.mercCapsuleProg,
				"u_matrix",
			);
			this.mercCapsuleWidthLoc = gl.getUniformLocation(
				this.mercCapsuleProg,
				"u_bandWidthMerc",
			);
			this.mercCapsuleTileClipLoc = gl.getUniformLocation(
				this.mercCapsuleProg,
				"u_tileClip",
			);
		}

		this.stripeProg = createProgram(gl, FULLSCREEN_VS, STRIPE_FS);
		if (this.stripeProg) {
			this.stripeColorLoc = gl.getUniformLocation(this.stripeProg, "u_color");
			this.stripeOpacityLoc = gl.getUniformLocation(
				this.stripeProg,
				"u_stripeOpacity",
			);
			this.stripeTintOpacityLoc = gl.getUniformLocation(
				this.stripeProg,
				"u_tintOpacity",
			);
			this.stripeDprLoc = gl.getUniformLocation(this.stripeProg, "u_dpr");
			this.stripeFbHeightLoc = gl.getUniformLocation(
				this.stripeProg,
				"u_fbHeight",
			);
		}

		this.compositeProg = createProgram(gl, FULLSCREEN_VS, COMPOSITE_FS);
		if (this.compositeProg) {
			this.compositeTexLoc = gl.getUniformLocation(this.compositeProg, "u_tex");
		}

		const prevVao = gl.getParameter(
			gl.VERTEX_ARRAY_BINDING,
		) as WebGLVertexArrayObject | null;
		const prevBuf = gl.getParameter(
			gl.ARRAY_BUFFER_BINDING,
		) as WebGLBuffer | null;

		this.simpleVao = gl.createVertexArray();
		this.simpleVbo = gl.createBuffer();
		gl.bindVertexArray(this.simpleVao);
		gl.bindBuffer(gl.ARRAY_BUFFER, this.simpleVbo);
		gl.enableVertexAttribArray(0);
		gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 8, 0);

		this.capsuleVao = gl.createVertexArray();
		this.capsuleVbo = gl.createBuffer();
		gl.bindVertexArray(this.capsuleVao);
		gl.bindBuffer(gl.ARRAY_BUFFER, this.capsuleVbo);
		const stride = 7 * 4;
		gl.enableVertexAttribArray(0);
		gl.vertexAttribPointer(0, 2, gl.FLOAT, false, stride, 0);
		gl.enableVertexAttribArray(1);
		gl.vertexAttribPointer(1, 2, gl.FLOAT, false, stride, 8);
		gl.enableVertexAttribArray(2);
		gl.vertexAttribPointer(2, 1, gl.FLOAT, false, stride, 16);
		gl.enableVertexAttribArray(3);
		gl.vertexAttribPointer(3, 2, gl.FLOAT, false, stride, 20);

		this.emptyVao = gl.createVertexArray();

		gl.bindVertexArray(prevVao);
		gl.bindBuffer(gl.ARRAY_BUFFER, prevBuf);

		this.gpuDirty = true;
	}

	private disposeFbo(gl: WebGL2RenderingContext): void {
		if (!this.fbo) return;
		if (this.fbo.msaaFbo) gl.deleteFramebuffer(this.fbo.msaaFbo);
		if (this.fbo.msaaColorRb) gl.deleteRenderbuffer(this.fbo.msaaColorRb);
		if (this.fbo.msaaDepthStencilRb) {
			gl.deleteRenderbuffer(this.fbo.msaaDepthStencilRb);
		}
		gl.deleteFramebuffer(this.fbo.resolveFbo);
		gl.deleteTexture(this.fbo.resolveColorTex);
		if (this.fbo.resolveDepthStencilRb) {
			gl.deleteRenderbuffer(this.fbo.resolveDepthStencilRb);
		}
		this.fbo = null;
	}

	private disposeGlobePrograms(gl: WebGL2RenderingContext): void {
		if (!this.globePrograms) return;
		gl.deleteProgram(this.globePrograms.simpleProg);
		gl.deleteProgram(this.globePrograms.capsuleProg);
		this.globePrograms = null;
	}

	private disposeGlResources(gl: WebGL2RenderingContext): void {
		this.disposeFbo(gl);
		this.disposeGlobePrograms(gl);
		if (this.mercSimpleProg) gl.deleteProgram(this.mercSimpleProg);
		if (this.mercCapsuleProg) gl.deleteProgram(this.mercCapsuleProg);
		if (this.stripeProg) gl.deleteProgram(this.stripeProg);
		if (this.compositeProg) gl.deleteProgram(this.compositeProg);
		if (this.simpleVao) gl.deleteVertexArray(this.simpleVao);
		if (this.simpleVbo) gl.deleteBuffer(this.simpleVbo);
		if (this.capsuleVao) gl.deleteVertexArray(this.capsuleVao);
		if (this.capsuleVbo) gl.deleteBuffer(this.capsuleVbo);
		if (this.emptyVao) gl.deleteVertexArray(this.emptyVao);

		this.mercSimpleProg = null;
		this.mercCapsuleProg = null;
		this.stripeProg = null;
		this.compositeProg = null;
		this.simpleVao = null;
		this.simpleVbo = null;
		this.capsuleVao = null;
		this.capsuleVbo = null;
		this.emptyVao = null;
	}

	private ensureGlobePrograms(
		gl: WebGL2RenderingContext,
		shaderData: CustomRenderMethodInput["shaderData"],
	): GlobePrograms | null {
		if (
			this.globePrograms &&
			this.globePrograms.variantName === shaderData.variantName
		) {
			return this.globePrograms;
		}
		this.disposeGlobePrograms(gl);

		const simpleProg = createProgram(
			gl,
			buildGlobeSimpleVS(shaderData.vertexShaderPrelude, shaderData.define),
			GLOBE_SIMPLE_FS,
		);
		const capsuleProg = createProgram(
			gl,
			buildGlobeCapsuleVS(shaderData.vertexShaderPrelude, shaderData.define),
			GLOBE_CAPSULE_FS,
		);
		if (!simpleProg || !capsuleProg) {
			if (simpleProg) gl.deleteProgram(simpleProg);
			if (capsuleProg) gl.deleteProgram(capsuleProg);
			return null;
		}

		this.globePrograms = {
			variantName: shaderData.variantName,
			simpleProg,
			simpleOriginLoc: gl.getUniformLocation(simpleProg, "u_origin"),
			simpleProjMatrixLoc: gl.getUniformLocation(
				simpleProg,
				"u_projection_matrix",
			),
			simpleFallbackMatrixLoc: gl.getUniformLocation(
				simpleProg,
				"u_projection_fallback_matrix",
			),
			simpleTileMercLoc: gl.getUniformLocation(
				simpleProg,
				"u_projection_tile_mercator_coords",
			),
			simpleClipPlaneLoc: gl.getUniformLocation(
				simpleProg,
				"u_projection_clipping_plane",
			),
			simpleTransitionLoc: gl.getUniformLocation(
				simpleProg,
				"u_projection_transition",
			),
			capsuleProg,
			capsuleOriginLoc: gl.getUniformLocation(capsuleProg, "u_origin"),
			capsuleWidthLoc: gl.getUniformLocation(capsuleProg, "u_bandWidthMerc"),
			capsuleTileClipLoc: gl.getUniformLocation(capsuleProg, "u_tileClip"),
			capsuleProjMatrixLoc: gl.getUniformLocation(
				capsuleProg,
				"u_projection_matrix",
			),
			capsuleFallbackMatrixLoc: gl.getUniformLocation(
				capsuleProg,
				"u_projection_fallback_matrix",
			),
			capsuleTileMercLoc: gl.getUniformLocation(
				capsuleProg,
				"u_projection_tile_mercator_coords",
			),
			capsuleClipPlaneLoc: gl.getUniformLocation(
				capsuleProg,
				"u_projection_clipping_plane",
			),
			capsuleTransitionLoc: gl.getUniformLocation(
				capsuleProg,
				"u_projection_transition",
			),
		};
		return this.globePrograms;
	}

	private ensureFbo(
		gl: WebGL2RenderingContext,
		width: number,
		height: number,
		dpr: number,
	): OffscreenFboState | null {
		if (this.fbo && this.fbo.width === width && this.fbo.height === height) {
			return this.fbo;
		}
		this.disposeFbo(gl);

		const resolveColorTex = gl.createTexture();
		const resolveFbo = gl.createFramebuffer();
		if (!resolveColorTex || !resolveFbo) {
			if (resolveColorTex) gl.deleteTexture(resolveColorTex);
			if (resolveFbo) gl.deleteFramebuffer(resolveFbo);
			return null;
		}

		gl.activeTexture(gl.TEXTURE0);
		gl.bindTexture(gl.TEXTURE_2D, resolveColorTex);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
		gl.texImage2D(
			gl.TEXTURE_2D,
			0,
			gl.RGBA8,
			width,
			height,
			0,
			gl.RGBA,
			gl.UNSIGNED_BYTE,
			null,
		);

		gl.bindFramebuffer(gl.FRAMEBUFFER, resolveFbo);
		gl.framebufferTexture2D(
			gl.FRAMEBUFFER,
			gl.COLOR_ATTACHMENT0,
			gl.TEXTURE_2D,
			resolveColorTex,
			0,
		);

		// Use 4x MSAA at 1x DPR and 2x MSAA at >=2x HiDPI for smooth inner ribbon edges
		// without unnecessary software-rasterizer bandwidth, falling back to 1x if unsupported.
		const maxSamples = (gl.getParameter(gl.MAX_SAMPLES) as number) || 0;
		const desiredSamples = Math.min(dpr >= 2 ? 2 : 4, maxSamples);

		if (desiredSamples >= 2) {
			const msaaFbo = gl.createFramebuffer();
			const msaaColorRb = gl.createRenderbuffer();
			const msaaDepthStencilRb = gl.createRenderbuffer();
			if (msaaFbo && msaaColorRb && msaaDepthStencilRb) {
				gl.bindFramebuffer(gl.FRAMEBUFFER, msaaFbo);

				gl.bindRenderbuffer(gl.RENDERBUFFER, msaaColorRb);
				gl.renderbufferStorageMultisample(
					gl.RENDERBUFFER,
					desiredSamples,
					gl.RGBA8,
					width,
					height,
				);
				gl.framebufferRenderbuffer(
					gl.FRAMEBUFFER,
					gl.COLOR_ATTACHMENT0,
					gl.RENDERBUFFER,
					msaaColorRb,
				);

				gl.bindRenderbuffer(gl.RENDERBUFFER, msaaDepthStencilRb);
				gl.renderbufferStorageMultisample(
					gl.RENDERBUFFER,
					desiredSamples,
					gl.DEPTH24_STENCIL8,
					width,
					height,
				);
				gl.framebufferRenderbuffer(
					gl.FRAMEBUFFER,
					gl.DEPTH_STENCIL_ATTACHMENT,
					gl.RENDERBUFFER,
					msaaDepthStencilRb,
				);

				const msaaOk =
					gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
				gl.bindFramebuffer(gl.FRAMEBUFFER, resolveFbo);
				const resolveOk =
					gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
				gl.bindRenderbuffer(gl.RENDERBUFFER, null);

				if (msaaOk && resolveOk) {
					this.fbo = {
						width,
						height,
						samples: desiredSamples,
						msaaFbo,
						msaaColorRb,
						msaaDepthStencilRb,
						resolveFbo,
						resolveColorTex,
						resolveDepthStencilRb: null,
					};
					return this.fbo;
				}
			}
			if (msaaFbo) gl.deleteFramebuffer(msaaFbo);
			if (msaaColorRb) gl.deleteRenderbuffer(msaaColorRb);
			if (msaaDepthStencilRb) gl.deleteRenderbuffer(msaaDepthStencilRb);
		}

		// Non-MSAA fallback FBO (color texture + DEPTH24_STENCIL8 renderbuffer)
		const resolveDepthStencilRb = gl.createRenderbuffer();
		if (!resolveDepthStencilRb) {
			gl.deleteFramebuffer(resolveFbo);
			gl.deleteTexture(resolveColorTex);
			return null;
		}
		gl.bindFramebuffer(gl.FRAMEBUFFER, resolveFbo);
		gl.bindRenderbuffer(gl.RENDERBUFFER, resolveDepthStencilRb);
		gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH24_STENCIL8, width, height);
		gl.framebufferRenderbuffer(
			gl.FRAMEBUFFER,
			gl.DEPTH_STENCIL_ATTACHMENT,
			gl.RENDERBUFFER,
			resolveDepthStencilRb,
		);
		gl.bindRenderbuffer(gl.RENDERBUFFER, null);

		if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
			if (!this.fboWarned) {
				this.fboWarned = true;
				console.warn(
					"SuaStripeLayer: offscreen stencil FBO incomplete, skipping SUA pinstripes.",
				);
			}
			gl.deleteRenderbuffer(resolveDepthStencilRb);
			gl.deleteFramebuffer(resolveFbo);
			gl.deleteTexture(resolveColorTex);
			return null;
		}

		this.fbo = {
			width,
			height,
			samples: 0,
			msaaFbo: null,
			msaaColorRb: null,
			msaaDepthStencilRb: null,
			resolveFbo,
			resolveColorTex,
			resolveDepthStencilRb,
		};
		return this.fbo;
	}

	private scheduleRefresh(): void {
		if (!this.enabled || !this.map) return;
		if (this.refreshRaf !== null) return;
		this.refreshRaf = requestAnimationFrame(() => {
			this.refreshRaf = null;
			this.refreshGeometryNow();
		});
	}

	private refreshGeometryNow(): void {
		const map = this.map;
		if (!this.enabled || !map || !map.getStyle()) return;
		if (!map.getSource(AIRSPACE_SOURCE_ID)) return;

		let rawFeatures: SuaFeatureLike[] = [];
		try {
			rawFeatures = map.querySourceFeatures(AIRSPACE_SOURCE_ID, {
				sourceLayer: AIRSPACE_SOURCE_LAYER,
			}) as unknown as SuaFeatureLike[];
		} catch {
			return;
		}

		this.batch = buildSuaPolygonBatch(rawFeatures);
		this.gpuDirty = true;
		map.triggerRepaint();
	}

	private uploadGeometryIfDirty(gl: WebGL2RenderingContext): void {
		if (!this.gpuDirty) return;
		this.gpuDirty = false;
		if (!this.simpleVbo || !this.capsuleVbo) return;

		gl.bindVertexArray(null);
		gl.bindBuffer(gl.ARRAY_BUFFER, this.simpleVbo);
		gl.bufferData(gl.ARRAY_BUFFER, this.batch.simpleVertices, gl.DYNAMIC_DRAW);
		gl.bindBuffer(gl.ARRAY_BUFFER, this.capsuleVbo);
		gl.bufferData(gl.ARRAY_BUFFER, this.batch.capsuleVertices, gl.DYNAMIC_DRAW);
	}

	render(gl: WebGL2RenderingContext, options: CustomRenderMethodInput): void {
		const map = this.map;
		if (!this.enabled || !map || gl.isContextLost()) return;

		if (this.batch.polygons.length === 0) {
			if (map.getSource(AIRSPACE_SOURCE_ID)) {
				const raw = map.querySourceFeatures(AIRSPACE_SOURCE_ID, {
					sourceLayer: AIRSPACE_SOURCE_LAYER,
				}) as unknown as SuaFeatureLike[];
				if (raw.length > 0) {
					this.batch = buildSuaPolygonBatch(raw);
					this.gpuDirty = true;
				}
			}
			if (this.batch.polygons.length === 0) return;
		}

		if (
			!this.mercSimpleProg ||
			!this.mercCapsuleProg ||
			!this.stripeProg ||
			!this.compositeProg ||
			!this.simpleVao ||
			!this.capsuleVao ||
			!this.emptyVao
		) {
			this.initGlResources(gl);
			if (
				!this.mercSimpleProg ||
				!this.mercCapsuleProg ||
				!this.stripeProg ||
				!this.compositeProg
			) {
				return;
			}
		}

		const fbWidth = gl.drawingBufferWidth;
		const fbHeight = gl.drawingBufferHeight;
		if (fbWidth <= 0 || fbHeight <= 0) return;

		const dpr = Math.max(
			1,
			fbWidth / Math.max(1, map.getCanvas().clientWidth || fbWidth),
		);

		const saved = saveGlState(gl);
		try {
			this.uploadGeometryIfDirty(gl);

			const fbo = this.ensureFbo(gl, fbWidth, fbHeight, dpr);
			if (!fbo) return;

			const drawFbo = fbo.msaaFbo ?? fbo.resolveFbo;
			gl.bindFramebuffer(gl.FRAMEBUFFER, drawFbo);
			gl.viewport(0, 0, fbWidth, fbHeight);
			gl.disable(gl.SCISSOR_TEST);
			gl.disable(gl.DEPTH_TEST);
			gl.depthMask(false);
			gl.disable(gl.CULL_FACE);

			// Clear isolated offscreen color + stencil buffers (leaves MapLibre's stencil intact!)
			gl.colorMask(true, true, true, true);
			gl.stencilMask(0xff);
			gl.clearColor(0, 0, 0, 0);
			gl.clearStencil(0);
			gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);

			const zoom = map.getZoom();
			const bandWidthMerc = computeSuaBandWidthMercator(zoom);
			const projData = options.defaultProjectionData;
			const isGlobeActive =
				options.shaderData.variantName === "globe" &&
				projData.projectionTransition > 0;

			// Conservative viewport culling & world-copy offsets in Mercator
			const pitch = map.getPitch();
			const bounds = map.getBounds();
			const spanLon = bounds.getEast() - bounds.getWest();
			const doMercatorCull = !isGlobeActive && pitch < 15 && spanLon < 160;
			let viewMinX = -Infinity;
			let viewMaxX = Infinity;
			let viewMinY = -Infinity;
			let viewMaxY = Infinity;
			if (doMercatorCull) {
				const [nwX, nwY] = lngLatToMercator(
					bounds.getWest(),
					bounds.getNorth(),
				);
				const [seX, seY] = lngLatToMercator(
					bounds.getEast(),
					bounds.getSouth(),
				);
				const pad = bandWidthMerc * 4 + 0.002;
				viewMinX = nwX - pad;
				viewMaxX = seX + pad;
				viewMinY = nwY - pad;
				viewMaxY = seY + pad;
			}

			const worldOffsets: number[] = [];
			if (isGlobeActive) {
				worldOffsets.push(0);
			} else {
				const minWrap = Math.max(
					-1,
					Math.floor((bounds.getWest() + 180) / 360),
				);
				const maxWrap = Math.min(1, Math.floor((bounds.getEast() + 180) / 360));
				for (let w = minWrap; w <= maxWrap; w++) {
					worldOffsets.push(w);
				}
				if (worldOffsets.length === 0) worldOffsets.push(0);
			}

			// -----------------------------------------------------------------
			// Pass 1: Stencil write (colorMask OFF)
			// Per tile-clipped polygon:
			//   A) Even-odd XOR polygon interior into STENCIL_BIT_POLY (0x04)
			//   B) Stamp border capsule ribbon (clipped to tile square) into MOA (0x01) or PRW (0x02) where bit 0x04 == 1
			//   C) Clear STENCIL_BIT_POLY (0x04) back to 0 using the exact same polygon fan (tight screen area in both Mercator & Globe!)
			// -----------------------------------------------------------------
			gl.enable(gl.STENCIL_TEST);
			gl.colorMask(false, false, false, false);
			gl.disable(gl.BLEND);

			let anyMoa = false;
			let anyPrw = false;

			if (isGlobeActive) {
				const gp = this.ensureGlobePrograms(gl, options.shaderData);
				if (!gp) return;

				const mainMat = new Float32Array(projData.mainMatrix);
				const fallbackMat = new Float32Array(projData.fallbackMatrix);

				const uploadGlobeUniforms = (
					projLoc: WebGLUniformLocation | null,
					fallbackLoc: WebGLUniformLocation | null,
					tileMercLoc: WebGLUniformLocation | null,
					clipLoc: WebGLUniformLocation | null,
					transLoc: WebGLUniformLocation | null,
					originLoc: WebGLUniformLocation | null,
				) => {
					if (projLoc) gl.uniformMatrix4fv(projLoc, false, mainMat);
					if (fallbackLoc) gl.uniformMatrix4fv(fallbackLoc, false, fallbackMat);
					if (tileMercLoc) {
						gl.uniform4fv(tileMercLoc, projData.tileMercatorCoords);
					}
					if (clipLoc) gl.uniform4fv(clipLoc, projData.clippingPlane);
					if (transLoc) gl.uniform1f(transLoc, projData.projectionTransition);
					if (originLoc) {
						gl.uniform2f(originLoc, this.batch.originX, this.batch.originY);
					}
				};

				bindProgram(gl, gp.simpleProg);
				uploadGlobeUniforms(
					gp.simpleProjMatrixLoc,
					gp.simpleFallbackMatrixLoc,
					gp.simpleTileMercLoc,
					gp.simpleClipPlaneLoc,
					gp.simpleTransitionLoc,
					gp.simpleOriginLoc,
				);

				bindProgram(gl, gp.capsuleProg);
				uploadGlobeUniforms(
					gp.capsuleProjMatrixLoc,
					gp.capsuleFallbackMatrixLoc,
					gp.capsuleTileMercLoc,
					gp.capsuleClipPlaneLoc,
					gp.capsuleTransitionLoc,
					gp.capsuleOriginLoc,
				);
				if (gp.capsuleWidthLoc) {
					gl.uniform1f(gp.capsuleWidthLoc, bandWidthMerc);
				}

				for (let i = 0; i < this.batch.polygons.length; i++) {
					const poly = this.batch.polygons[i];
					const groupBit = poly.isMoa ? STENCIL_BIT_MOA : STENCIL_BIT_PRW;
					if (poly.isMoa) anyMoa = true;
					else anyPrw = true;

					// Step A: even-odd XOR polygon interior -> bit 0x04
					bindProgram(gl, gp.simpleProg);
					gl.bindVertexArray(this.simpleVao);
					gl.stencilMask(STENCIL_BIT_POLY);
					gl.stencilFunc(gl.ALWAYS, 0, STENCIL_BIT_POLY);
					gl.stencilOp(gl.KEEP, gl.KEEP, gl.INVERT);
					gl.drawArrays(gl.TRIANGLES, poly.fanStart, poly.fanCount);

					// Step B: stamp tile-clipped border capsule into groupBit where bit 0x04 == 1
					bindProgram(gl, gp.capsuleProg);
					gl.bindVertexArray(this.capsuleVao);
					if (gp.capsuleTileClipLoc) {
						gl.uniform4f(
							gp.capsuleTileClipLoc,
							poly.clipMinX,
							poly.clipMinY,
							poly.clipMaxX,
							poly.clipMaxY,
						);
					}
					gl.stencilMask(groupBit);
					gl.stencilFunc(
						gl.EQUAL,
						STENCIL_BIT_POLY | groupBit,
						STENCIL_BIT_POLY,
					);
					gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
					gl.drawArrays(gl.TRIANGLES, poly.capStart, poly.capCount);

					// Step C: clear scratch bit 0x04 using the exact same fan footprint (zero fullscreen overdraw!)
					bindProgram(gl, gp.simpleProg);
					gl.bindVertexArray(this.simpleVao);
					gl.stencilMask(STENCIL_BIT_POLY);
					gl.stencilFunc(gl.ALWAYS, 0, STENCIL_BIT_POLY);
					gl.stencilOp(gl.KEEP, gl.KEEP, gl.ZERO);
					gl.drawArrays(gl.TRIANGLES, poly.fanStart, poly.fanCount);
				}
			} else {
				// Mercator fast path with Float64-shifted origin matrix (zero jitter at high zoom)
				for (let wIdx = 0; wIdx < worldOffsets.length; wIdx++) {
					const worldDx = worldOffsets[wIdx];
					const shiftedMatrix = buildShiftedMercatorMatrix(
						projData.mainMatrix,
						this.batch.originX + worldDx,
						this.batch.originY,
					);

					bindProgram(gl, this.mercSimpleProg);
					if (this.mercSimpleMatrixLoc) {
						gl.uniformMatrix4fv(this.mercSimpleMatrixLoc, false, shiftedMatrix);
					}
					bindProgram(gl, this.mercCapsuleProg);
					if (this.mercCapsuleMatrixLoc) {
						gl.uniformMatrix4fv(
							this.mercCapsuleMatrixLoc,
							false,
							shiftedMatrix,
						);
					}
					if (this.mercCapsuleWidthLoc) {
						gl.uniform1f(this.mercCapsuleWidthLoc, bandWidthMerc);
					}

					for (let i = 0; i < this.batch.polygons.length; i++) {
						const poly = this.batch.polygons[i];
						if (doMercatorCull) {
							const pMinX = poly.minX + worldDx;
							const pMaxX = poly.maxX + worldDx;
							if (
								pMaxX < viewMinX ||
								pMinX > viewMaxX ||
								poly.maxY < viewMinY ||
								poly.minY > viewMaxY
							) {
								continue;
							}
						}

						const groupBit = poly.isMoa ? STENCIL_BIT_MOA : STENCIL_BIT_PRW;
						if (poly.isMoa) anyMoa = true;
						else anyPrw = true;

						// Step A: even-odd XOR polygon interior -> bit 0x04
						bindProgram(gl, this.mercSimpleProg);
						gl.bindVertexArray(this.simpleVao);
						gl.stencilMask(STENCIL_BIT_POLY);
						gl.stencilFunc(gl.ALWAYS, 0, STENCIL_BIT_POLY);
						gl.stencilOp(gl.KEEP, gl.KEEP, gl.INVERT);
						gl.drawArrays(gl.TRIANGLES, poly.fanStart, poly.fanCount);

						// Step B: stamp tile-clipped border capsule into groupBit where bit 0x04 == 1
						bindProgram(gl, this.mercCapsuleProg);
						gl.bindVertexArray(this.capsuleVao);
						if (this.mercCapsuleTileClipLoc) {
							gl.uniform4f(
								this.mercCapsuleTileClipLoc,
								poly.clipMinX,
								poly.clipMinY,
								poly.clipMaxX,
								poly.clipMaxY,
							);
						}
						gl.stencilMask(groupBit);
						gl.stencilFunc(
							gl.EQUAL,
							STENCIL_BIT_POLY | groupBit,
							STENCIL_BIT_POLY,
						);
						gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
						gl.drawArrays(gl.TRIANGLES, poly.capStart, poly.capCount);

						// Step C: clear scratch bit 0x04 using the exact same fan footprint
						bindProgram(gl, this.mercSimpleProg);
						gl.bindVertexArray(this.simpleVao);
						gl.stencilMask(STENCIL_BIT_POLY);
						gl.stencilFunc(gl.ALWAYS, 0, STENCIL_BIT_POLY);
						gl.stencilOp(gl.KEEP, gl.KEEP, gl.ZERO);
						gl.drawArrays(gl.TRIANGLES, poly.fanStart, poly.fanCount);
					}
				}
			}

			if (!anyMoa && !anyPrw) return;

			// -----------------------------------------------------------------
			// Pass 2: Fullscreen continuous 45-degree diagonal stripe shading
			// -----------------------------------------------------------------
			gl.colorMask(true, true, true, true);
			gl.stencilMask(0x00);
			gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
			gl.enable(gl.BLEND);
			gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
			gl.blendEquation(gl.FUNC_ADD);

			bindProgram(gl, this.stripeProg);
			gl.bindVertexArray(this.emptyVao);
			if (this.stripeDprLoc) gl.uniform1f(this.stripeDprLoc, dpr);
			if (this.stripeFbHeightLoc)
				gl.uniform1f(this.stripeFbHeightLoc, fbHeight);
			if (this.stripeTintOpacityLoc) {
				gl.uniform1f(this.stripeTintOpacityLoc, INNER_TINT_OPACITY);
			}

			if (anyMoa) {
				const [r, g, b] = hexToRgb(
					getAirspaceColor("MOA", true, this.isDarkMap),
				);
				if (this.stripeColorLoc) {
					gl.uniform3f(this.stripeColorLoc, r / 255, g / 255, b / 255);
				}
				if (this.stripeOpacityLoc) {
					gl.uniform1f(this.stripeOpacityLoc, MOA_STRIPE_OPACITY);
				}
				// PRW takes precedence over MOA on shared borders to avoid muddy alpha overlap
				gl.stencilFunc(
					gl.EQUAL,
					STENCIL_BIT_MOA,
					STENCIL_BIT_MOA | STENCIL_BIT_PRW,
				);
				gl.drawArrays(gl.TRIANGLES, 0, 3);
			}

			if (anyPrw) {
				const [r, g, b] = hexToRgb(getAirspaceColor("R", true, this.isDarkMap));
				if (this.stripeColorLoc) {
					gl.uniform3f(this.stripeColorLoc, r / 255, g / 255, b / 255);
				}
				if (this.stripeOpacityLoc) {
					gl.uniform1f(this.stripeOpacityLoc, PRW_STRIPE_OPACITY);
				}
				gl.stencilFunc(gl.EQUAL, STENCIL_BIT_PRW, STENCIL_BIT_PRW);
				gl.drawArrays(gl.TRIANGLES, 0, 3);
			}

			// Resolve MSAA offscreen color renderbuffer into resolve texture
			if (fbo.msaaFbo) {
				gl.bindFramebuffer(gl.READ_FRAMEBUFFER, fbo.msaaFbo);
				gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, fbo.resolveFbo);
				gl.blitFramebuffer(
					0,
					0,
					fbWidth,
					fbHeight,
					0,
					0,
					fbWidth,
					fbHeight,
					gl.COLOR_BUFFER_BIT,
					gl.NEAREST,
				);
			}

			// -----------------------------------------------------------------
			// Composite Pass: blend offscreen color texture into MapLibre's FB
			// (stencil test disabled so MapLibre's default FB stencil is untouched)
			// -----------------------------------------------------------------
			gl.bindFramebuffer(gl.FRAMEBUFFER, saved.framebuffer);
			gl.viewport(
				saved.viewport[0],
				saved.viewport[1],
				saved.viewport[2],
				saved.viewport[3],
			);
			gl.disable(gl.STENCIL_TEST);
			gl.disable(gl.DEPTH_TEST);
			gl.enable(gl.BLEND);
			gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
			gl.blendEquation(gl.FUNC_ADD);

			bindProgram(gl, this.compositeProg);
			gl.bindVertexArray(this.emptyVao);
			gl.activeTexture(gl.TEXTURE0);
			gl.bindTexture(gl.TEXTURE_2D, fbo.resolveColorTex);
			if (this.compositeTexLoc) gl.uniform1i(this.compositeTexLoc, 0);
			gl.drawArrays(gl.TRIANGLES, 0, 3);
		} finally {
			restoreGlState(gl, saved);
		}
	}
}
