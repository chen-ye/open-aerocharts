const FT_TO_M = 0.3048;

export type LonLat = [number, number];
export type Point2D = [number, number];
export type Segment2D = [Point2D, Point2D];

export interface GeoJsonLineFeature<
	P extends Record<string, unknown> = Record<string, unknown>,
> {
	type: "Feature";
	geometry: {
		type: "LineString";
		coordinates: LonLat[];
	};
	properties: P;
}

export interface GeoJsonPolygonFeature<
	P extends Record<string, unknown> = Record<string, unknown>,
> {
	type: "Feature";
	geometry: {
		type: "Polygon";
		coordinates: LonLat[][];
	};
	properties: P;
}

export interface GeoJsonFeatureCollection<F> {
	type: "FeatureCollection";
	features: F[];
}

export interface RawMvtFeatureLike {
	properties?: Record<string, unknown> | null;
	geometry?: {
		type?: string;
		coordinates?: unknown;
	} | null;
}

export interface EnuProjection {
	readonly lon0: number;
	readonly lat0: number;
	readonly mPerDegLon: number;
	readonly mPerDegLat: number;
	toEnu: (lon: number, lat: number) => Point2D;
	toLonLat: (eastM: number, northM: number) => LonLat;
}

export interface RunwayObb {
	originX: number;
	originY: number;
	ux: number;
	uy: number;
	px: number;
	py: number;
	minAlong: number;
	maxAlong: number;
	halfWidth: number;
}

export interface RunwayRecord {
	key: string;
	airportId: string;
	runwayId: string;
	end1Lon: number;
	end1Lat: number;
	end2Lon: number;
	end2Lat: number;
	end1Label: string;
	end2Label: string;
	end1DispFt: number;
	end2DispFt: number;
	end1HasIls: boolean;
	end2HasIls: boolean;
	end1IlsType: string;
	end2IlsType: string;
	markingType: string;
	surfaceType: string;
	widthFt: number;
	lengthFt: number;
}

export type RunwayMarkingTier = "none" | "basic" | "npi" | "pir";

export interface RunwayPrecedenceScore {
	/** 3 = Precision (PIR or any ILS), 2 = Non-Precision (NPI), 1 = Basic/Visual, 0 = Unmarked/Unpaved/Water */
	categoryTier: number;
	/** 5 = CAT III, 4 = CAT II, 3 = ILS / ILS/DME, 2 = LOC / LDA / SDF, 0 = none */
	ilsGrade: number;
	lengthFt: number;
	widthFt: number;
	/** Optional approach light tie-break when length & width are identical */
	alsGrade: number;
	runwayId: string;
}

export type RunwayMarkingLineKind =
	| "centerline"
	| "piano_key"
	| "thr_bar_end"
	| "thr_bar_displaced"
	| "displaced_shaft"
	| "edge_stripe";

export type RunwayMarkingPolyKind =
	| "displaced_arrowhead"
	| "intersection_mask"
	| "aiming_point"
	| "tdz_bar";

export type HoldShortLineKind = "hold_short_solid" | "hold_short_dashed";

export interface ProceduralRunwayMarkingsResult {
	lines: GeoJsonFeatureCollection<
		GeoJsonLineFeature<{ kind: RunwayMarkingLineKind; key: string }>
	>;
	polygons: GeoJsonFeatureCollection<
		GeoJsonPolygonFeature<{ kind: RunwayMarkingPolyKind; key: string }>
	>;
	dedupedRunways: RunwayRecord[];
}

export interface ProceduralHoldShortsResult {
	lines: GeoJsonFeatureCollection<
		GeoJsonLineFeature<{
			kind: HoldShortLineKind;
			holdKind: string;
			key: string;
		}>
	>;
	casings: GeoJsonFeatureCollection<
		GeoJsonPolygonFeature<{ kind: "hold_short_casing"; key: string }>
	>;
}

export interface ClippedTaxiwayLabelProps extends Record<string, unknown> {
	airport_id: string;
	designator: string;
	is_short: boolean;
}

/**
 * Build a local WGS84 ellipsoidal East-North-Up tangent-plane projection in meters.
 */
export function createEnuProjection(lon0: number, lat0: number): EnuProjection {
	const latRad = (lat0 * Math.PI) / 180;
	const mPerDegLat =
		111132.92 - 559.82 * Math.cos(2 * latRad) + 1.175 * Math.cos(4 * latRad);
	const rawLonScale =
		111412.84 * Math.cos(latRad) - 93.5 * Math.cos(3 * latRad);
	const mPerDegLon = Math.max(1e-3, Math.abs(rawLonScale));

	return {
		lon0,
		lat0,
		mPerDegLon,
		mPerDegLat,
		toEnu: (lon: number, lat: number): Point2D => [
			(lon - lon0) * mPerDegLon,
			(lat - lat0) * mPerDegLat,
		],
		toLonLat: (eastM: number, northM: number): LonLat => [
			lon0 + eastM / mPerDegLon,
			lat0 + northM / mPerDegLat,
		],
	};
}

function parseFiniteNum(val: unknown): number | null {
	if (typeof val === "number") {
		return Number.isFinite(val) ? val : null;
	}
	if (typeof val === "string") {
		const trimmed = val.trim();
		if (!trimmed) return null;
		const n = Number(trimmed);
		return Number.isFinite(n) ? n : null;
	}
	return null;
}

function parseBool(val: unknown): boolean {
	if (typeof val === "boolean") return val;
	if (typeof val === "number") return val !== 0;
	if (typeof val === "string") {
		const s = val.trim().toLowerCase();
		return s === "true" || s === "1" || s === "yes";
	}
	return false;
}

function cleanUpper(val: unknown): string {
	if (typeof val !== "string") return "";
	const s = val.trim().toUpperCase();
	return s === "NONE" ? "" : s;
}

function rawUpper(val: unknown): string {
	if (typeof val !== "string") return "";
	return val.trim().toUpperCase();
}

function isUnpavedOrWater(r: RunwayRecord): boolean {
	return (
		r.surfaceType === "W" ||
		r.surfaceType === "S" ||
		r.surfaceType === "5" ||
		r.markingType === "BUOY"
	);
}

/**
 * Classify a runway into its FAA AC 150/5340-1M painted marking tier.
 * Explicit `NONE`, `BUOY`, water (`W`), and unpaved (`S`, `5`) surfaces receive no painted markings.
 */
export function classifyRunwayMarkingTier(r: RunwayRecord): RunwayMarkingTier {
	if (isUnpavedOrWater(r) || r.markingType === "NONE") {
		return "none";
	}
	const ilsGrade = Math.max(
		classifyIlsGrade(r.end1IlsType, r.end1HasIls),
		classifyIlsGrade(r.end2IlsType, r.end2HasIls),
	);
	if (r.markingType === "PIR" || ilsGrade >= 3) {
		return "pir";
	}
	if (r.markingType === "NPI" || ilsGrade === 2) {
		return "npi";
	}
	return "basic";
}

export function classifyIlsGrade(ilsTypeRaw: string, hasIls: boolean): number {
	const t = ilsTypeRaw.trim().toUpperCase();
	if (!t || t === "NONE") {
		return hasIls ? 3 : 0;
	}
	if (/\b(?:CAT(?:EGORY)?\s*(?:III|3)|III[ABC]?)\b/.test(t)) {
		return 5;
	}
	if (/\b(?:CAT(?:EGORY)?\s*(?:II|2)|II)\b/.test(t)) {
		return 4;
	}
	if (t.startsWith("ILS")) {
		return 3;
	}
	if (
		t.startsWith("LOC") ||
		t.startsWith("LDA") ||
		t.startsWith("SDF") ||
		t.startsWith("IGS")
	) {
		return 2;
	}
	return hasIls ? 3 : 0;
}

function classifyAlsGrade(alsRaw: string | undefined): number {
	if (!alsRaw) return 0;
	const a = alsRaw.trim().toUpperCase();
	if (!a || a === "NONE") return 0;
	if (a === "ALSF2" || a === "ALSF-2") return 4;
	if (a === "ALSF1" || a === "ALSF-1") return 3;
	if (a === "SSALR" || a === "MALSR") return 2;
	return 1;
}

/**
 * Compute FAA AC 150/5340-1M §2.1.4 intersection marking precedence score.
 */
export function getRunwayPrecedenceScore(
	rwy: RunwayRecord,
	alsByAirportEnd?: ReadonlyMap<string, string>,
): RunwayPrecedenceScore {
	const grade1 = classifyIlsGrade(rwy.end1IlsType, rwy.end1HasIls);
	const grade2 = classifyIlsGrade(rwy.end2IlsType, rwy.end2HasIls);
	const ilsGrade = Math.max(grade1, grade2);

	const mk = rwy.markingType;
	let categoryTier = 1;
	if (isUnpavedOrWater(rwy) || mk === "NONE") {
		categoryTier = 0;
	} else if (
		mk === "PIR" ||
		rwy.end1HasIls ||
		rwy.end2HasIls ||
		ilsGrade >= 3
	) {
		categoryTier = 3;
	} else if (mk === "NPI" || ilsGrade === 2) {
		categoryTier = 2;
	}

	let effectiveLengthFt = rwy.lengthFt;
	if (effectiveLengthFt <= 0) {
		const midLon = 0.5 * (rwy.end1Lon + rwy.end2Lon);
		const midLat = 0.5 * (rwy.end1Lat + rwy.end2Lat);
		const proj = createEnuProjection(midLon, midLat);
		const [x1, y1] = proj.toEnu(rwy.end1Lon, rwy.end1Lat);
		const [x2, y2] = proj.toEnu(rwy.end2Lon, rwy.end2Lat);
		effectiveLengthFt = Math.hypot(x2 - x1, y2 - y1) / FT_TO_M;
	}

	let alsGrade = 0;
	if (alsByAirportEnd && rwy.airportId) {
		if (rwy.end1Label) {
			alsGrade = Math.max(
				alsGrade,
				classifyAlsGrade(
					alsByAirportEnd.get(`${rwy.airportId}:${rwy.end1Label}`),
				),
			);
		}
		if (rwy.end2Label) {
			alsGrade = Math.max(
				alsGrade,
				classifyAlsGrade(
					alsByAirportEnd.get(`${rwy.airportId}:${rwy.end2Label}`),
				),
			);
		}
	}

	return {
		categoryTier,
		ilsGrade,
		lengthFt: effectiveLengthFt,
		widthFt: rwy.widthFt,
		alsGrade,
		runwayId: rwy.runwayId,
	};
}

/**
 * Sort comparator ordering runways from highest FAA precedence (index 0) to lowest.
 * Negative return value means `a` has higher precedence than `b` and occludes `b`.
 */
export function compareRunwayPrecedence(
	a: RunwayRecord,
	b: RunwayRecord,
	alsByAirportEnd?: ReadonlyMap<string, string>,
): number {
	const sa = getRunwayPrecedenceScore(a, alsByAirportEnd);
	const sb = getRunwayPrecedenceScore(b, alsByAirportEnd);

	if (sa.categoryTier !== sb.categoryTier) {
		return sb.categoryTier - sa.categoryTier;
	}
	if (sa.ilsGrade !== sb.ilsGrade) {
		return sb.ilsGrade - sa.ilsGrade;
	}
	if (Math.abs(sa.lengthFt - sb.lengthFt) > 1e-3) {
		return sb.lengthFt - sa.lengthFt;
	}
	if (Math.abs(sa.widthFt - sb.widthFt) > 1e-3) {
		return sb.widthFt - sa.widthFt;
	}
	if (sa.alsGrade !== sb.alsGrade) {
		return sb.alsGrade - sa.alsGrade;
	}
	return sa.runwayId.localeCompare(sb.runwayId);
}

/**
 * Exact 2D Liang-Barsky subtraction of an oriented bounding box's open interior from a line segment.
 * Returns 0, 1, or 2 exterior sub-segments of length >= `minPieceLenM`.
 */
export function subtractSegmentByObb(
	seg: Segment2D,
	obb: RunwayObb,
	minPieceLenM = 0,
): Segment2D[] {
	const [a, b] = seg;
	const dax = a[0] - obb.originX;
	const day = a[1] - obb.originY;
	const dbx = b[0] - obb.originX;
	const dby = b[1] - obb.originY;

	const sA = dax * obb.ux + day * obb.uy;
	const qA = dax * obb.px + day * obb.py;
	const sB = dbx * obb.ux + dby * obb.uy;
	const qB = dbx * obb.px + dby * obb.py;

	const ds = sB - sA;
	const dq = qB - qA;

	let t0 = 0;
	let t1 = 1;

	const clip = (p: number, r: number): boolean => {
		if (Math.abs(p) < 1e-12) {
			// Parallel to edge: if on or outside boundary (r <= 0), segment does not enter open interior
			return r > 1e-9;
		}
		const t = r / p;
		if (p < 0) {
			if (t > t1 - 1e-9) return false;
			if (t > t0) t0 = t;
		} else {
			if (t < t0 + 1e-9) return false;
			if (t < t1) t1 = t;
		}
		return true;
	};

	if (
		!clip(-ds, sA - obb.minAlong) ||
		!clip(ds, obb.maxAlong - sA) ||
		!clip(-dq, qA + obb.halfWidth) ||
		!clip(dq, obb.halfWidth - qA)
	) {
		return [seg];
	}

	if (t0 >= t1 - 1e-9) {
		return [seg];
	}

	const out: Segment2D[] = [];
	const dx = b[0] - a[0];
	const dy = b[1] - a[1];
	const segLen = Math.hypot(dx, dy);

	if (t0 > 1e-6 && t0 * segLen >= minPieceLenM) {
		out.push([a, [a[0] + t0 * dx, a[1] + t0 * dy]]);
	}
	if (1 - t1 > 1e-6 && (1 - t1) * segLen >= minPieceLenM) {
		out.push([[a[0] + t1 * dx, a[1] + t1 * dy], b]);
	}
	return out;
}

export function subtractSegmentByObbs(
	seg: Segment2D,
	obbs: readonly RunwayObb[],
	minPieceLenM = 0,
): Segment2D[] {
	let pieces: Segment2D[] = [seg];
	for (const obb of obbs) {
		if (pieces.length === 0) break;
		const next: Segment2D[] = [];
		for (const p of pieces) {
			const clipped = subtractSegmentByObb(p, obb, minPieceLenM);
			for (const c of clipped) {
				next.push(c);
			}
		}
		pieces = next;
	}
	return pieces;
}

/**
 * Subtract a union of OBBs from a multi-vertex 2D polyline and stitch contiguous surviving vertices.
 */
export function subtractPolylineByObbs(
	pts: readonly Point2D[],
	obbs: readonly RunwayObb[],
	minChainLenM = 0,
): Point2D[][] {
	if (pts.length < 2) return [];
	if (obbs.length === 0) {
		return polylineLength(pts) >= minChainLenM ? [[...pts]] : [];
	}

	const rawSegs: Segment2D[] = [];
	for (let i = 0; i < pts.length - 1; i++) {
		const a = pts[i];
		const b = pts[i + 1];
		if (Math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-4) continue;
		const pieces = subtractSegmentByObbs([a, b], obbs, 0.05);
		for (const piece of pieces) {
			rawSegs.push(piece);
		}
	}

	if (rawSegs.length === 0) return [];

	const chains: Point2D[][] = [];
	let current: Point2D[] = [rawSegs[0][0], rawSegs[0][1]];

	for (let i = 1; i < rawSegs.length; i++) {
		const [segStart, segEnd] = rawSegs[i];
		const prevEnd = current[current.length - 1];
		if (
			Math.hypot(segStart[0] - prevEnd[0], segStart[1] - prevEnd[1]) <= 1e-3
		) {
			current.push(segEnd);
		} else {
			if (polylineLength(current) >= minChainLenM) {
				chains.push(current);
			}
			current = [segStart, segEnd];
		}
	}
	if (polylineLength(current) >= minChainLenM) {
		chains.push(current);
	}
	return chains;
}

function polylineLength(pts: readonly Point2D[]): number {
	let sum = 0;
	for (let i = 0; i < pts.length - 1; i++) {
		sum += Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
	}
	return sum;
}

/**
 * Sutherland-Hodgman clip of a 2D convex/simple polygon ring (without duplicate closing vertex)
 * against an oriented bounding box.
 */
export function clipPolygonToObb(
	ring: readonly Point2D[],
	obb: RunwayObb,
): Point2D[] {
	if (ring.length < 3) return [];

	const evalCoord = (pt: Point2D, axisX: number, axisY: number): number =>
		(pt[0] - obb.originX) * axisX + (pt[1] - obb.originY) * axisY;

	const clipHalfPlane = (
		poly: readonly Point2D[],
		signedDist: (pt: Point2D) => number,
	): Point2D[] => {
		if (poly.length === 0) return [];
		const out: Point2D[] = [];
		for (let i = 0; i < poly.length; i++) {
			const curr = poly[i];
			const prev = poly[(i + poly.length - 1) % poly.length];
			const dCurr = signedDist(curr);
			const dPrev = signedDist(prev);
			const currIn = dCurr >= -1e-9;
			const prevIn = dPrev >= -1e-9;

			if (currIn !== prevIn) {
				const denom = dPrev - dCurr;
				const t = Math.abs(denom) > 1e-12 ? dPrev / denom : 0.5;
				out.push([
					prev[0] + t * (curr[0] - prev[0]),
					prev[1] + t * (curr[1] - prev[1]),
				]);
			}
			if (currIn) {
				out.push(curr);
			}
		}
		return out;
	};

	let clipped: Point2D[] = [...ring];
	clipped = clipHalfPlane(
		clipped,
		(pt) => evalCoord(pt, obb.ux, obb.uy) - obb.minAlong,
	);
	clipped = clipHalfPlane(
		clipped,
		(pt) => obb.maxAlong - evalCoord(pt, obb.ux, obb.uy),
	);
	clipped = clipHalfPlane(
		clipped,
		(pt) => evalCoord(pt, obb.px, obb.py) + obb.halfWidth,
	);
	clipped = clipHalfPlane(
		clipped,
		(pt) => obb.halfWidth - evalCoord(pt, obb.px, obb.py),
	);

	if (clipped.length < 3) return [];
	return polygonAreaAbs(clipped) >= 1e-3 ? clipped : [];
}

function polygonAreaAbs(ring: readonly Point2D[]): number {
	let twiceArea = 0;
	for (let i = 0; i < ring.length; i++) {
		const a = ring[i];
		const b = ring[(i + 1) % ring.length];
		twiceArea += a[0] * b[1] - b[0] * a[1];
	}
	return 0.5 * Math.abs(twiceArea);
}

function obbCorners(obb: RunwayObb, extraHalfWidth = 0): Point2D[] {
	const hw = obb.halfWidth + extraHalfWidth;
	const toPt = (s: number, q: number): Point2D => [
		obb.originX + s * obb.ux + q * obb.px,
		obb.originY + s * obb.uy + q * obb.py,
	];
	return [
		toPt(obb.minAlong, -hw),
		toPt(obb.maxAlong, -hw),
		toPt(obb.maxAlong, hw),
		toPt(obb.minAlong, hw),
	];
}

export function deduplicateRunways(
	rawFeatures: readonly RawMvtFeatureLike[],
): RunwayRecord[] {
	const deduped = new Map<string, RunwayRecord>();

	for (const feat of rawFeatures) {
		const p = feat.properties;
		if (!p) continue;
		const airportId = String(p.airport_id ?? "").trim();
		const runwayId = String(p.runway_id ?? "").trim();
		const end1Lon = parseFiniteNum(p.end1_lon);
		const end1Lat = parseFiniteNum(p.end1_lat);
		const end2Lon = parseFiniteNum(p.end2_lon);
		const end2Lat = parseFiniteNum(p.end2_lat);
		if (
			end1Lon === null ||
			end1Lat === null ||
			end2Lon === null ||
			end2Lat === null
		) {
			continue;
		}

		const key =
			airportId || runwayId
				? `${airportId}:${runwayId}`
				: `${end1Lon.toFixed(5)},${end1Lat.toFixed(5)}:${end2Lon.toFixed(5)},${end2Lat.toFixed(5)}`;

		if (!deduped.has(key)) {
			const rawWidth = parseFiniteNum(p.width);
			const rawLength = parseFiniteNum(p.length);
			const rawDisp1 = parseFiniteNum(p.end1_displaced_thr_ft);
			const rawDisp2 = parseFiniteNum(p.end2_displaced_thr_ft);

			deduped.set(key, {
				key,
				airportId,
				runwayId,
				end1Lon,
				end1Lat,
				end2Lon,
				end2Lat,
				end1Label: String(p.end1_label ?? "")
					.trim()
					.toUpperCase(),
				end2Label: String(p.end2_label ?? "")
					.trim()
					.toUpperCase(),
				end1DispFt: rawDisp1 !== null && rawDisp1 > 0 ? rawDisp1 : 0,
				end2DispFt: rawDisp2 !== null && rawDisp2 > 0 ? rawDisp2 : 0,
				end1HasIls: parseBool(p.end1_has_ils),
				end2HasIls: parseBool(p.end2_has_ils),
				end1IlsType: cleanUpper(p.end1_ils_type),
				end2IlsType: cleanUpper(p.end2_ils_type),
				markingType: rawUpper(p.marking_type),
				surfaceType: rawUpper(p.surface_type),
				widthFt: rawWidth !== null && rawWidth > 0 ? rawWidth : 100,
				lengthFt: rawLength !== null && rawLength > 0 ? rawLength : 0,
			});
		}
	}

	return Array.from(deduped.values()).sort((a, b) =>
		a.key.localeCompare(b.key),
	);
}

export function extractAlsLookupFromRunwayLabels(
	rawLabelFeatures: readonly RawMvtFeatureLike[],
): Map<string, string> {
	const map = new Map<string, string>();
	for (const feat of rawLabelFeatures) {
		const p = feat.properties;
		if (!p) continue;
		const apt = String(p.airport_id ?? "").trim();
		const lbl = String(p.label ?? "")
			.trim()
			.toUpperCase();
		const als = cleanUpper(p.als_type);
		if (apt && lbl && als) {
			map.set(`${apt}:${lbl}`, als);
		}
	}
	return map;
}

const AIMING_POINT_MIN_LEN_M = 4200 * FT_TO_M; // ~1,280 m (FAA AC 150/5340-1M §2.5)
const AIMING_POINT_START_M = 1020 * FT_TO_M; // ~311 m from landing threshold
const AIMING_POINT_LEN_M = 150 * FT_TO_M; // ~45.7 m
const TDZ_MIN_LEN_M = 4000 * FT_TO_M; // ~1,220 m (FAA AC 150/5340-1M §2.6)
const TDZ_BAR_LEN_M = 75 * FT_TO_M; // ~22.9 m
const TDZ_REF_WIDTH_M = 150 * FT_TO_M; // 45.72 m reference width for AC 150/5340-1M scaling
const EDGE_STRIPE_MIN_WIDTH_FT = 60;
const EDGE_STRIPE_INSET_M = 1.5;

// FAA AC 150/5340-1M §2.6.3 touchdown zone pair schedule (1,000 ft slot occupied by aiming point)
const TDZ_SLOTS = [
	{ distFt: 500, barsPerSide: 3 },
	{ distFt: 1500, barsPerSide: 2 },
	{ distFt: 2000, barsPerSide: 2 },
	{ distFt: 2500, barsPerSide: 1 },
	{ distFt: 3000, barsPerSide: 1 },
] as const;

interface ProjectedRunway {
	rec: RunwayRecord;
	markingTier: RunwayMarkingTier;
	x1: number;
	y1: number;
	L: number;
	W: number;
	ux: number;
	uy: number;
	px: number;
	py: number;
	obbExact: RunwayObb;
	obbOccluder: RunwayObb;
}

/**
 * Synthesize ground-scale FAA AC 150/5340-1M procedural runway markings with §2.1.4
 * intersecting-runway precedence occlusion.
 */
export function buildProceduralRunwayMarkings(
	rawRunwayFeatures: readonly RawMvtFeatureLike[],
	alsByAirportEnd?: ReadonlyMap<string, string>,
): ProceduralRunwayMarkingsResult {
	const dedupedRunways = deduplicateRunways(rawRunwayFeatures);
	const byAirport = new Map<string, RunwayRecord[]>();

	for (const rwy of dedupedRunways) {
		const groupKey = rwy.airportId || rwy.key;
		let list = byAirport.get(groupKey);
		if (!list) {
			list = [];
			byAirport.set(groupKey, list);
		}
		list.push(rwy);
	}

	const lineFeatures: GeoJsonLineFeature<{
		kind: RunwayMarkingLineKind;
		key: string;
	}>[] = [];
	const polyFeatures: GeoJsonPolygonFeature<{
		kind: RunwayMarkingPolyKind;
		key: string;
	}>[] = [];

	for (const airportRunways of byAirport.values()) {
		// Sort highest precedence first
		airportRunways.sort((a, b) =>
			compareRunwayPrecedence(a, b, alsByAirportEnd),
		);

		let sumLon = 0;
		let sumLat = 0;
		for (const r of airportRunways) {
			sumLon += r.end1Lon + r.end2Lon;
			sumLat += r.end1Lat + r.end2Lat;
		}
		const nPts = airportRunways.length * 2;
		const proj = createEnuProjection(sumLon / nPts, sumLat / nPts);

		const projected: ProjectedRunway[] = [];
		for (const r of airportRunways) {
			const [x1, y1] = proj.toEnu(r.end1Lon, r.end1Lat);
			const [x2, y2] = proj.toEnu(r.end2Lon, r.end2Lat);
			const dx = x2 - x1;
			const dy = y2 - y1;
			const L = Math.hypot(dx, dy);
			if (!Number.isFinite(L) || L < 120) continue;

			const ux = dx / L;
			const uy = dy / L;
			const px = -uy;
			const py = ux;
			const W = Math.min(90, Math.max(15, r.widthFt * FT_TO_M));

			const obbExact: RunwayObb = {
				originX: x1,
				originY: y1,
				ux,
				uy,
				px,
				py,
				minAlong: 0,
				maxAlong: L,
				halfWidth: 0.5 * W,
			};
			const obbOccluder: RunwayObb = {
				...obbExact,
				minAlong: -0.8,
				maxAlong: L + 0.8,
				halfWidth: 0.5 * W + 0.8,
			};

			projected.push({
				rec: r,
				markingTier: classifyRunwayMarkingTier(r),
				x1,
				y1,
				L,
				W,
				ux,
				uy,
				px,
				py,
				obbExact,
				obbOccluder,
			});
		}

		for (let idx = 0; idx < projected.length; idx++) {
			const pr = projected[idx];
			const { rec: r, markingTier, x1, y1, L, W, ux, uy, px, py } = pr;
			const higherMarked = projected
				.slice(0, idx)
				.filter((dom) => dom.markingTier !== "none");
			const higherOccluders = higherMarked.map((dom) => dom.obbOccluder);

			// Emit subtle pavement mask inside crossing intersections so inferior runways-outline
			// does not draw tic-tac-toe lines across the dominant marked runway surface.
			for (const dom of higherMarked) {
				const domInset: RunwayObb = {
					...dom.obbExact,
					halfWidth: Math.max(2, dom.obbExact.halfWidth - 0.7),
				};
				const infWideCorners = obbCorners(pr.obbExact, 2.0);
				const maskEnu = clipPolygonToObb(infWideCorners, domInset);
				if (maskEnu.length >= 3) {
					const ringWgs = maskEnu.map(([e, n]) => proj.toLonLat(e, n));
					ringWgs.push(ringWgs[0]);
					polyFeatures.push({
						type: "Feature",
						geometry: {
							type: "Polygon",
							coordinates: [ringWgs],
						},
						properties: {
							kind: "intersection_mask",
							key: dom.rec.key,
						},
					});
				}
			}

			if (markingTier === "none") {
				continue;
			}

			const hasPrecisionOrNpi = markingTier === "npi" || markingTier === "pir";
			const hasEdgeStripes =
				hasPrecisionOrNpi && r.widthFt >= EDGE_STRIPE_MIN_WIDTH_FT;

			const localToEnu = (alongM: number, acrossM: number): Point2D => [
				x1 + alongM * ux + acrossM * px,
				y1 + alongM * uy + acrossM * py,
			];

			const emitClippedSegment = (
				aAlong: number,
				aAcross: number,
				bAlong: number,
				bAcross: number,
				kind: RunwayMarkingLineKind,
				minPieceLenM: number,
			) => {
				const rawSeg: Segment2D = [
					localToEnu(aAlong, aAcross),
					localToEnu(bAlong, bAcross),
				];
				const surviving =
					higherOccluders.length > 0
						? subtractSegmentByObbs(rawSeg, higherOccluders, minPieceLenM)
						: [rawSeg];
				for (const [p0, p1] of surviving) {
					lineFeatures.push({
						type: "Feature",
						geometry: {
							type: "LineString",
							coordinates: [
								proj.toLonLat(p0[0], p0[1]),
								proj.toLonLat(p1[0], p1[1]),
							],
						},
						properties: {
							kind,
							key: r.key,
						},
					});
				}
			};

			const emitClippedRect = (
				aAlong: number,
				bAlong: number,
				aAcross: number,
				bAcross: number,
				kind: RunwayMarkingPolyKind,
				minLenM: number,
			) => {
				const sLo = Math.min(aAlong, bAlong);
				const sHi = Math.max(aAlong, bAlong);
				const qLo = Math.min(aAcross, bAcross);
				const qHi = Math.max(aAcross, bAcross);
				const spanLen = sHi - sLo;
				if (spanLen < minLenM || qHi - qLo < 0.25) return;

				const toRectWgs = (t0: number, t1: number): LonLat[] => {
					const u0 = sLo + t0 * spanLen;
					const u1 = sLo + t1 * spanLen;
					const cornersEnu: Point2D[] = [
						localToEnu(u0, qLo),
						localToEnu(u1, qLo),
						localToEnu(u1, qHi),
						localToEnu(u0, qHi),
					];
					const ring = cornersEnu.map(([e, n]) => proj.toLonLat(e, n));
					ring.push(ring[0]);
					return ring;
				};

				if (higherOccluders.length === 0) {
					polyFeatures.push({
						type: "Feature",
						geometry: { type: "Polygon", coordinates: [toRectWgs(0, 1)] },
						properties: { kind, key: r.key },
					});
					return;
				}

				const toNormalizedIntervals = (q: number): [number, number][] => {
					const seg: Segment2D = [localToEnu(sLo, q), localToEnu(sHi, q)];
					const pieces = subtractSegmentByObbs(seg, higherOccluders, 0);
					const out: [number, number][] = [];
					for (const [p0, p1] of pieces) {
						const t0 = ((p0[0] - x1) * ux + (p0[1] - y1) * uy - sLo) / spanLen;
						const t1 = ((p1[0] - x1) * ux + (p1[1] - y1) * uy - sLo) / spanLen;
						const lo = clamp01(Math.min(t0, t1));
						const hi = clamp01(Math.max(t0, t1));
						if (hi - lo > 1e-6) out.push([lo, hi]);
					}
					return out;
				};

				const qMid = 0.5 * (qLo + qHi);
				const minT = minLenM / spanLen;
				const surviving = intersectIntervalLists(
					intersectIntervalLists(
						toNormalizedIntervals(qLo),
						toNormalizedIntervals(qMid),
						minT,
					),
					toNormalizedIntervals(qHi),
					minT,
				);

				for (const [t0, t1] of surviving) {
					const u0 = sLo + t0 * spanLen;
					const u1 = sLo + t1 * spanLen;
					const rectEnu: Point2D[] = [
						localToEnu(u0, qLo),
						localToEnu(u1, qLo),
						localToEnu(u1, qHi),
						localToEnu(u0, qHi),
					];
					if (
						higherOccluders.some(
							(obb) => clipPolygonToObb(rectEnu, obb).length >= 3,
						)
					) {
						continue;
					}
					polyFeatures.push({
						type: "Feature",
						geometry: { type: "Polygon", coordinates: [toRectWgs(t0, t1)] },
						properties: { kind, key: r.key },
					});
				}
			};

			let d1 = r.end1DispFt * FT_TO_M;
			let d2 = r.end2DispFt * FT_TO_M;
			if (d1 + d2 >= L - 60) {
				d1 = 0;
				d2 = 0;
			}
			const usableLen = L - d1 - d2;

			// Side/edge stripes run continuously along NPI/PIR runways >= 60 ft wide
			if (hasEdgeStripes) {
				const edgeAcross = 0.5 * W - EDGE_STRIPE_INSET_M;
				for (const side of [-1, 1] as const) {
					emitClippedSegment(
						1.5,
						side * edgeAcross,
						L - 1.5,
						side * edgeAcross,
						"edge_stripe",
						2.0,
					);
				}
			}

			// Precompute AC 150/5340-1M lateral geometry scaled to min(W, 150 ft)
			const refW = Math.min(W, TDZ_REF_WIDTH_M);
			const widthScale = refW / TDZ_REF_WIDTH_M;
			const edgeReserve = hasEdgeStripes ? EDGE_STRIPE_INSET_M + 0.6 : 0.8;
			const edgeLimit = 0.5 * W - edgeReserve;

			const buildEnd = (
				physAlong: number,
				dir: 1 | -1,
				dispM: number,
			): number => {
				const isDisplaced = dispM >= 15;
				const thrBase = physAlong + dir * (isDisplaced ? dispM : 0);
				const thrAlong = physAlong + dir * (isDisplaced ? dispM : 2.5);
				const barHalfSpan = (isDisplaced ? 0.46 : 0.43) * W;

				emitClippedSegment(
					thrAlong,
					-barHalfSpan,
					thrAlong,
					barHalfSpan,
					isDisplaced ? "thr_bar_displaced" : "thr_bar_end",
					1.0,
				);

				let clearDist = isDisplaced ? dispM + 4 : 6;

				if (hasPrecisionOrNpi) {
					const keyStart = isDisplaced ? dispM + 9 : 9;
					const keyLen = Math.min(39, Math.max(18, usableLen * 0.1));
					const keyEnd = keyStart + keyLen;
					let fracOffsets: readonly number[];
					if (r.widthFt >= 175) {
						fracOffsets = [0.1, 0.21, 0.32, 0.43];
					} else if (r.widthFt >= 120) {
						fracOffsets = [0.13, 0.27, 0.41];
					} else if (r.widthFt >= 70) {
						fracOffsets = [0.16, 0.36];
					} else {
						fracOffsets = [0.24];
					}

					for (const f of fracOffsets) {
						for (const side of [-1, 1] as const) {
							const across = side * f * W;
							emitClippedSegment(
								physAlong + dir * keyStart,
								across,
								physAlong + dir * keyEnd,
								across,
								"piano_key",
								1.5,
							);
						}
					}
					clearDist = keyEnd;

					// Aiming points: 1,020 ft from landing threshold, 150 ft long (usable >= 4,200 ft)
					if (usableLen >= AIMING_POINT_MIN_LEN_M) {
						const apInner = 0.24 * refW;
						const apOuter = Math.min(0.44 * refW, edgeLimit);
						if (apOuter - apInner >= 1.0) {
							const apStart = thrBase + dir * AIMING_POINT_START_M;
							const apEnd =
								thrBase + dir * (AIMING_POINT_START_M + AIMING_POINT_LEN_M);
							for (const side of [-1, 1] as const) {
								emitClippedRect(
									apStart,
									apEnd,
									side * apInner,
									side * apOuter,
									"aiming_point",
									4.0,
								);
							}
						}
					}

					// Touchdown zone bars: PIR runways >= 4,000 ft usable, omitted past 0.45 * usableLen
					if (markingTier === "pir" && usableLen >= TDZ_MIN_LEN_M) {
						const maxTdzEndM = 0.45 * usableLen;
						const tdzInner = 36 * FT_TO_M * widthScale;
						const rawBarW = 6 * FT_TO_M * widthScale;
						const rawGap = 5 * FT_TO_M * widthScale;
						const availW = edgeLimit - tdzInner;
						const maxGroupW = 3 * rawBarW + 2 * rawGap;
						const groupFit = availW > 0 ? Math.min(1, availW / maxGroupW) : 0;
						const barW = rawBarW * groupFit;
						const barGap = rawGap * groupFit;

						if (barW >= 0.3) {
							for (const slot of TDZ_SLOTS) {
								const slotStartM = slot.distFt * FT_TO_M;
								const slotEndM = slotStartM + TDZ_BAR_LEN_M;
								if (slotEndM > maxTdzEndM) continue;

								const tStart = thrBase + dir * slotStartM;
								const tEnd = thrBase + dir * slotEndM;
								for (let k = 0; k < slot.barsPerSide; k++) {
									const qInner = tdzInner + k * (barW + barGap);
									const qOuter = qInner + barW;
									for (const side of [-1, 1] as const) {
										emitClippedRect(
											tStart,
											tEnd,
											side * qInner,
											side * qOuter,
											"tdz_bar",
											2.0,
										);
									}
								}
							}
						}
					}
				}

				if (isDisplaced && dispM >= 30) {
					const leadMarginEnd = 10;
					const leadMarginStart = 12;
					const usable = Math.max(18, dispM - leadMarginEnd - leadMarginStart);
					const count = Math.max(1, Math.round(usable / 58));
					const pitch = usable / count;
					const headLen = Math.min(17, Math.max(10, 0.28 * W));
					const headHalfW = Math.min(7.5, Math.max(4.5, 0.135 * W));
					const shaftLen = Math.min(30, Math.max(12, pitch * 0.56));

					for (let i = 0; i < count; i++) {
						const tipDist = dispM - leadMarginEnd - i * pitch;
						const baseDist = tipDist - headLen;
						const tailDist = Math.max(6, tipDist - shaftLen);

						const triEnu: Point2D[] = [
							localToEnu(physAlong + dir * tipDist, 0),
							localToEnu(physAlong + dir * baseDist, -headHalfW),
							localToEnu(physAlong + dir * baseDist, headHalfW),
						];
						const occluded = higherOccluders.some(
							(obb) => clipPolygonToObb(triEnu, obb).length >= 3,
						);
						if (!occluded) {
							const ringWgs = triEnu.map(([e, n]) => proj.toLonLat(e, n));
							ringWgs.push(ringWgs[0]);
							polyFeatures.push({
								type: "Feature",
								geometry: {
									type: "Polygon",
									coordinates: [ringWgs],
								},
								properties: {
									kind: "displaced_arrowhead",
									key: r.key,
								},
							});
						}

						if (baseDist - tailDist >= 4) {
							emitClippedSegment(
								physAlong + dir * tailDist,
								0,
								physAlong + dir * (baseDist + 1),
								0,
								"displaced_shaft",
								2.0,
							);
						}
					}
				}

				return clearDist;
			};

			const clear1 = buildEnd(0, 1, d1);
			const clear2 = buildEnd(L, -1, d2);

			// Leave a clean designator bay inward of the piano keys for rotated runways-label numbers
			const rawSpan = L - clear1 - clear2;
			const designatorBayM = rawSpan >= 280 ? 38 : rawSpan >= 160 ? 26 : 14;
			const cStart = clear1 + designatorBayM;
			const cEnd = L - clear2 - designatorBayM;
			const cSpan = cEnd - cStart;

			if (cSpan > 25) {
				const dashLen = 36.576; // FAA 120 ft
				const gapLen = 24.384; // FAA 80 ft
				const cycle = dashLen + gapLen;
				const nDashes = Math.max(1, Math.floor((cSpan + gapLen) / cycle));
				const totalPatternLen = nDashes * dashLen + (nDashes - 1) * gapLen;
				const offset = cStart + 0.5 * (cSpan - totalPatternLen);

				for (let i = 0; i < nDashes; i++) {
					const s0 = offset + i * cycle;
					const s1 = Math.min(cEnd, s0 + dashLen);
					if (s1 - s0 < 6) continue;
					emitClippedSegment(s0, 0, s1, 0, "centerline", 2.0);
				}
			}
		}
	}

	return {
		lines: { type: "FeatureCollection", features: lineFeatures },
		polygons: { type: "FeatureCollection", features: polyFeatures },
		dedupedRunways,
	};
}

function extractLineCoordinateChains(
	geom: RawMvtFeatureLike["geometry"],
): LonLat[][] {
	if (!geom || !geom.coordinates) return [];
	if (geom.type === "LineString" && Array.isArray(geom.coordinates)) {
		const pts = toLonLatArray(geom.coordinates);
		return pts.length >= 2 ? [pts] : [];
	}
	if (geom.type === "MultiLineString" && Array.isArray(geom.coordinates)) {
		const out: LonLat[][] = [];
		for (const sub of geom.coordinates) {
			if (Array.isArray(sub)) {
				const pts = toLonLatArray(sub);
				if (pts.length >= 2) out.push(pts);
			}
		}
		return out;
	}
	return [];
}

function extractPolygonExteriorRings(
	geom: RawMvtFeatureLike["geometry"],
): LonLat[][] {
	if (!geom || !geom.coordinates) return [];
	if (geom.type === "Polygon" && Array.isArray(geom.coordinates)) {
		const ext = geom.coordinates[0];
		if (Array.isArray(ext)) {
			const pts = toLonLatArray(ext);
			return pts.length >= 3 ? [pts] : [];
		}
	}
	if (geom.type === "MultiPolygon" && Array.isArray(geom.coordinates)) {
		const out: LonLat[][] = [];
		for (const poly of geom.coordinates) {
			if (Array.isArray(poly) && Array.isArray(poly[0])) {
				const pts = toLonLatArray(poly[0]);
				if (pts.length >= 3) out.push(pts);
			}
		}
		return out;
	}
	return [];
}

function toLonLatArray(raw: readonly unknown[]): LonLat[] {
	const out: LonLat[] = [];
	for (const item of raw) {
		if (
			Array.isArray(item) &&
			item.length >= 2 &&
			typeof item[0] === "number" &&
			typeof item[1] === "number" &&
			Number.isFinite(item[0]) &&
			Number.isFinite(item[1])
		) {
			out.push([item[0], item[1]]);
		}
	}
	return out;
}

function canonicalChainKey(coords: readonly LonLat[], decimals = 5): string {
	const fwd = coords
		.map(([lon, lat]) => `${lon.toFixed(decimals)},${lat.toFixed(decimals)}`)
		.join(";");
	const rev = [...coords]
		.reverse()
		.map(([lon, lat]) => `${lon.toFixed(decimals)},${lat.toFixed(decimals)}`)
		.join(";");
	return fwd.localeCompare(rev) <= 0 ? fwd : rev;
}

function interpolateAlongPolyline(
	pts: readonly Point2D[],
	cumDist: readonly number[],
	targetDist: number,
): Point2D {
	const total = cumDist[cumDist.length - 1];
	if (targetDist <= 0) return pts[0];
	if (targetDist >= total) return pts[pts.length - 1];
	for (let i = 0; i < pts.length - 1; i++) {
		const d0 = cumDist[i];
		const d1 = cumDist[i + 1];
		if (targetDist <= d1 || i === pts.length - 2) {
			const segLen = d1 - d0;
			const t = segLen > 1e-9 ? (targetDist - d0) / segLen : 0;
			return [
				pts[i][0] + t * (pts[i + 1][0] - pts[i][0]),
				pts[i][1] + t * (pts[i + 1][1] - pts[i][1]),
			];
		}
	}
	return pts[pts.length - 1];
}

function extractPolylineSlice(
	pts: readonly Point2D[],
	cumDist: readonly number[],
	s0: number,
	s1: number,
): Point2D[] {
	if (s1 - s0 <= 1e-4) return [];
	const slice: Point2D[] = [interpolateAlongPolyline(pts, cumDist, s0)];
	for (let i = 1; i < pts.length - 1; i++) {
		const d = cumDist[i];
		if (d > s0 + 1e-4 && d < s1 - 1e-4) {
			slice.push(pts[i]);
		}
	}
	slice.push(interpolateAlongPolyline(pts, cumDist, s1));
	return slice;
}

interface LonLatPolygon {
	outer: LonLat[];
	holes: LonLat[][];
	minLon: number;
	maxLon: number;
	minLat: number;
	maxLat: number;
}

interface EnuPolygon {
	outer: Point2D[];
	holes: Point2D[][];
	minX: number;
	maxX: number;
	minY: number;
	maxY: number;
}

function stripClosingDuplicate(ring: LonLat[]): LonLat[] {
	if (ring.length >= 2) {
		const first = ring[0];
		const last = ring[ring.length - 1];
		if (
			Math.abs(first[0] - last[0]) <= 1e-12 &&
			Math.abs(first[1] - last[1]) <= 1e-12
		) {
			return ring.slice(0, -1);
		}
	}
	return ring;
}

function extractPolygonsWithHoles(
	features: readonly RawMvtFeatureLike[],
): LonLatPolygon[] {
	const out: LonLatPolygon[] = [];
	const pushRawPoly = (rawRings: readonly unknown[]) => {
		if (!Array.isArray(rawRings[0])) return;
		const outer = stripClosingDuplicate(toLonLatArray(rawRings[0]));
		if (outer.length < 3) return;
		const holes: LonLat[][] = [];
		for (let i = 1; i < rawRings.length; i++) {
			const rawHole = rawRings[i];
			if (!Array.isArray(rawHole)) continue;
			const hole = stripClosingDuplicate(toLonLatArray(rawHole));
			if (hole.length >= 3) holes.push(hole);
		}
		let minLon = Number.POSITIVE_INFINITY;
		let maxLon = Number.NEGATIVE_INFINITY;
		let minLat = Number.POSITIVE_INFINITY;
		let maxLat = Number.NEGATIVE_INFINITY;
		for (const [lon, lat] of outer) {
			if (lon < minLon) minLon = lon;
			if (lon > maxLon) maxLon = lon;
			if (lat < minLat) minLat = lat;
			if (lat > maxLat) maxLat = lat;
		}
		out.push({ outer, holes, minLon, maxLon, minLat, maxLat });
	};

	for (const feat of features) {
		const geom = feat.geometry;
		if (!geom || !geom.coordinates) continue;
		if (geom.type === "Polygon" && Array.isArray(geom.coordinates)) {
			pushRawPoly(geom.coordinates);
		} else if (
			geom.type === "MultiPolygon" &&
			Array.isArray(geom.coordinates)
		) {
			for (const poly of geom.coordinates) {
				if (Array.isArray(poly)) pushRawPoly(poly);
			}
		}
	}
	return out;
}

function projectPolygonToEnu(
	poly: LonLatPolygon,
	proj: EnuProjection,
): EnuPolygon {
	const outer = poly.outer.map(([lon, lat]) => proj.toEnu(lon, lat));
	const holes = poly.holes.map((h) =>
		h.map(([lon, lat]) => proj.toEnu(lon, lat)),
	);
	let minX = Number.POSITIVE_INFINITY;
	let maxX = Number.NEGATIVE_INFINITY;
	let minY = Number.POSITIVE_INFINITY;
	let maxY = Number.NEGATIVE_INFINITY;
	for (const [x, y] of outer) {
		if (x < minX) minX = x;
		if (x > maxX) maxX = x;
		if (y < minY) minY = y;
		if (y > maxY) maxY = y;
	}
	return { outer, holes, minX, maxX, minY, maxY };
}

function isPointOnSegment2D(
	pt: Point2D,
	a: Point2D,
	b: Point2D,
	eps = 1e-7,
): boolean {
	const abx = b[0] - a[0];
	const aby = b[1] - a[1];
	const apx = pt[0] - a[0];
	const apy = pt[1] - a[1];
	const lenSq = abx * abx + aby * aby;
	if (lenSq <= 1e-18) {
		return Math.hypot(apx, apy) <= eps;
	}
	const len = Math.sqrt(lenSq);
	const cross = Math.abs(apx * aby - apy * abx);
	if (cross > eps * len) return false;
	const dot = apx * abx + apy * aby;
	return dot >= -eps * len && dot <= lenSq + eps * len;
}

function pointInRingEvenOdd(pt: Point2D, ring: readonly Point2D[]): boolean {
	let inside = false;
	const px = pt[0];
	const py = pt[1];
	for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
		const xi = ring[i][0];
		const yi = ring[i][1];
		const xj = ring[j][0];
		const yj = ring[j][1];
		if (yi > py !== yj > py) {
			const xCross = xi + ((py - yi) * (xj - xi)) / (yj - yi);
			if (px < xCross) inside = !inside;
		}
	}
	return inside;
}

function isPointOnRingBoundary(
	pt: Point2D,
	ring: readonly Point2D[],
	eps = 1e-7,
): boolean {
	for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
		if (isPointOnSegment2D(pt, ring[j], ring[i], eps)) return true;
	}
	return false;
}

function isPointInEnuPolygon(pt: Point2D, poly: EnuPolygon): boolean {
	if (
		pt[0] < poly.minX - 1e-7 ||
		pt[0] > poly.maxX + 1e-7 ||
		pt[1] < poly.minY - 1e-7 ||
		pt[1] > poly.maxY + 1e-7
	) {
		return false;
	}
	const onOuter = isPointOnRingBoundary(pt, poly.outer);
	if (!onOuter && !pointInRingEvenOdd(pt, poly.outer)) return false;
	for (const hole of poly.holes) {
		if (!isPointOnRingBoundary(pt, hole) && pointInRingEvenOdd(pt, hole)) {
			return false;
		}
	}
	return true;
}

function unionIntervals(
	intervals: readonly [number, number][],
	eps = 1e-6,
): [number, number][] {
	if (intervals.length === 0) return [];
	const sorted = [...intervals].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
	const merged: [number, number][] = [[sorted[0][0], sorted[0][1]]];
	for (let i = 1; i < sorted.length; i++) {
		const [s, e] = sorted[i];
		const last = merged[merged.length - 1];
		if (s <= last[1] + eps) {
			if (e > last[1]) last[1] = e;
		} else {
			merged.push([s, e]);
		}
	}
	return merged;
}

function clamp01(v: number): number {
	return Math.min(1, Math.max(0, v));
}

function clipSegmentToPolygonIntervals(
	a: Point2D,
	b: Point2D,
	poly: EnuPolygon,
): [number, number][] {
	const segMinX = Math.min(a[0], b[0]);
	const segMaxX = Math.max(a[0], b[0]);
	const segMinY = Math.min(a[1], b[1]);
	const segMaxY = Math.max(a[1], b[1]);
	if (
		segMaxX < poly.minX - 1e-6 ||
		segMinX > poly.maxX + 1e-6 ||
		segMaxY < poly.minY - 1e-6 ||
		segMinY > poly.maxY + 1e-6
	) {
		return [];
	}

	const dx = b[0] - a[0];
	const dy = b[1] - a[1];
	const lenSq = dx * dx + dy * dy;
	if (lenSq <= 1e-12) return [];
	const segLen = Math.sqrt(lenSq);

	const ts: number[] = [0, 1];
	const collectRingIntersections = (ring: readonly Point2D[]) => {
		for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
			const c = ring[j];
			const d = ring[i];
			const ex = d[0] - c[0];
			const ey = d[1] - c[1];
			const denom = dx * ey - dy * ex;
			const acx = c[0] - a[0];
			const acy = c[1] - a[1];
			if (Math.abs(denom) > 1e-12) {
				const t = (acx * ey - acy * ex) / denom;
				const u = (acx * dy - acy * dx) / denom;
				if (t >= -1e-9 && t <= 1 + 1e-9 && u >= -1e-9 && u <= 1 + 1e-9) {
					ts.push(clamp01(t));
				}
			} else if (Math.abs(acx * dy - acy * dx) <= 1e-9 * segLen) {
				const tC = (acx * dx + acy * dy) / lenSq;
				const adx = d[0] - a[0];
				const ady = d[1] - a[1];
				const tD = (adx * dx + ady * dy) / lenSq;
				if (tC >= -1e-9 && tC <= 1 + 1e-9) ts.push(clamp01(tC));
				if (tD >= -1e-9 && tD <= 1 + 1e-9) ts.push(clamp01(tD));
			}
		}
	};

	collectRingIntersections(poly.outer);
	for (const hole of poly.holes) {
		collectRingIntersections(hole);
	}

	ts.sort((x, y) => x - y);
	const uniqueTs: number[] = [ts[0]];
	for (let i = 1; i < ts.length; i++) {
		if (ts[i] - uniqueTs[uniqueTs.length - 1] > 1e-7) {
			uniqueTs.push(ts[i]);
		}
	}

	const inside: [number, number][] = [];
	for (let i = 0; i < uniqueTs.length - 1; i++) {
		const t0 = uniqueTs[i];
		const t1 = uniqueTs[i + 1];
		if (t1 - t0 <= 1e-7) continue;
		const tm = 0.5 * (t0 + t1);
		const mid: Point2D = [a[0] + tm * dx, a[1] + tm * dy];
		if (isPointInEnuPolygon(mid, poly)) {
			inside.push([t0, t1]);
		}
	}
	return unionIntervals(inside, 1e-6);
}

/**
 * Clip segment AB against the union of multiple pavement polygons (including holes and
 * tile-split halves) by unioning inside 1D `t in [0, 1]` intervals across all polygons.
 */
export function clipSegmentToPavementUnionIntervals(
	a: Point2D,
	b: Point2D,
	polys: readonly EnuPolygon[],
	mergeGapM = 0.02,
): [number, number][] {
	if (polys.length === 0) return [[0, 1]];
	const segLen = Math.hypot(b[0] - a[0], b[1] - a[1]);
	if (segLen <= 1e-6) return [];
	const all: [number, number][] = [];
	for (const poly of polys) {
		const ivs = clipSegmentToPolygonIntervals(a, b, poly);
		for (const iv of ivs) all.push(iv);
	}
	const epsT = Math.min(1e-2, mergeGapM / segLen);
	return unionIntervals(all, epsT);
}

function clipPolylineToPavementIntervals(
	pts: readonly Point2D[],
	cumDist: readonly number[],
	polys: readonly EnuPolygon[],
): [number, number][] {
	const raw: [number, number][] = [];
	for (let i = 0; i < pts.length - 1; i++) {
		const segLen = cumDist[i + 1] - cumDist[i];
		if (segLen <= 1e-6) continue;
		const ivs = clipSegmentToPavementUnionIntervals(pts[i], pts[i + 1], polys);
		for (const [t0, t1] of ivs) {
			raw.push([cumDist[i] + t0 * segLen, cumDist[i] + t1 * segLen]);
		}
	}
	return unionIntervals(raw, 0.02);
}

function trimIntervals(
	intervals: readonly [number, number][],
	trimM: number,
	minKeepLenM: number,
): [number, number][] {
	const out: [number, number][] = [];
	for (const [s0, s1] of intervals) {
		const len = s1 - s0;
		if (len < minKeepLenM) continue;
		const trimEach = Math.min(trimM, Math.max(0, 0.5 * (len - minKeepLenM)));
		out.push([s0 + trimEach, s1 - trimEach]);
	}
	return out;
}

function intersectIntervalLists(
	a: readonly [number, number][],
	b: readonly [number, number][],
	minLen: number,
): [number, number][] {
	const out: [number, number][] = [];
	for (const [a0, a1] of a) {
		for (const [b0, b1] of b) {
			const lo = Math.max(a0, b0);
			const hi = Math.min(a1, b1);
			if (hi - lo >= minLen) {
				out.push([lo, hi]);
			}
		}
	}
	return out;
}

function computeCumDist(pts: readonly Point2D[]): number[] {
	const cumDist: number[] = [0];
	for (let i = 0; i < pts.length - 1; i++) {
		cumDist.push(
			cumDist[i] +
				Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]),
		);
	}
	return cumDist;
}

function isSegmentFullyInsidePavement(
	a: Point2D,
	b: Point2D,
	polys: readonly EnuPolygon[],
): boolean {
	const ivs = clipSegmentToPavementUnionIntervals(a, b, polys);
	return ivs.length === 1 && ivs[0][0] <= 1e-4 && ivs[0][1] >= 1 - 1e-4;
}

/**
 * Synthesize FAA AC 150/5340-1M Pattern A Holding Position Markings (4 parallel bars):
 * - 2 solid lines on the holding/taxiway side (-runwayNormal)
 * - 2 phase-aligned dashed lines on the protected runway side (+runwayNormal)
 *
 * When `pavementFeatures` (`am_taxiways` + `am_aprons` MVT polygons) are supplied, every
 * Pattern A offset line and backing casing polygon is clipped strictly to the union of
 * nearby pavement polygons using exact 1D interval union on `t in [0, 1]`.
 *
 * Matches `faa-ais-pmtiles/src/diagrams/build_surface.py`, where `facing_deg` in [0, 360)
 * is the true clockwise compass azimuth pointing FROM the hold-short bar TOWARD the protected runway.
 */
export function buildHoldShortMarkings(
	rawHoldShortFeatures: readonly RawMvtFeatureLike[],
	pavementFeatures?: readonly RawMvtFeatureLike[],
): ProceduralHoldShortsResult {
	const seen = new Set<string>();
	const lineFeatures: GeoJsonLineFeature<{
		kind: HoldShortLineKind;
		holdKind: string;
		key: string;
	}>[] = [];
	const casingFeatures: GeoJsonPolygonFeature<{
		kind: "hold_short_casing";
		key: string;
	}>[] = [];

	const pavementPolysWgs =
		pavementFeatures && pavementFeatures.length > 0
			? extractPolygonsWithHoles(pavementFeatures)
			: [];

	// Pattern A parallel offsets in meters along runway-facing unit normal (+ = runway side, - = holding side)
	const SOLID_OFFSETS_M = [-3.1, -1.05] as const;
	const DASHED_OFFSETS_M = [1.05, 3.1] as const;
	const CASING_HALF_DEPTH_M = 4.25;
	const CASING_END_PAD_M = 0.6;
	const LINE_CLIP_TRIM_M = 0.4;
	const CASING_CLIP_TRIM_M = 0.25;
	const CASING_SLICE_OFFSETS_M = [
		-3.85, -3.1, -1.05, 0, 1.05, 3.1, 3.85,
	] as const;

	for (const feat of rawHoldShortFeatures) {
		const p = feat.properties ?? {};
		const airportId = String(p.airport_id ?? "").trim();
		const holdKind = String(p.kind ?? "runway").trim() || "runway";
		const facingDeg = parseFiniteNum(p.facing_deg);

		for (const coords of extractLineCoordinateChains(feat.geometry)) {
			const key = `${airportId}:${holdKind}:${canonicalChainKey(coords, 5)}`;
			if (seen.has(key)) continue;
			seen.add(key);

			const first = coords[0];
			const last = coords[coords.length - 1];
			const midLon = 0.5 * (first[0] + last[0]);
			const midLat = 0.5 * (first[1] + last[1]);
			const proj = createEnuProjection(midLon, midLat);

			const ptsEnu = coords.map(([lon, lat]) => proj.toEnu(lon, lat));
			const pStart = ptsEnu[0];
			const pEnd = ptsEnu[ptsEnu.length - 1];
			const chordDx = pEnd[0] - pStart[0];
			const chordDy = pEnd[1] - pStart[1];
			const chordLen = Math.hypot(chordDx, chordDy);
			if (chordLen < 1.0) continue;

			const tx = chordDx / chordLen;
			const ty = chordDy / chordLen;
			// Perpendicular normal to the hold-short bar
			let nx = -ty;
			let ny = tx;

			if (facingDeg !== null) {
				const facingRad = (facingDeg * Math.PI) / 180;
				// East = sin(az), North = cos(az)
				const fx = Math.sin(facingRad);
				const fy = Math.cos(facingRad);
				if (nx * fx + ny * fy < 0) {
					nx = -nx;
					ny = -ny;
				}
			}

			const cumDist = computeCumDist(ptsEnu);
			const totalLen = cumDist[cumDist.length - 1];
			if (totalLen < 1.0) continue;

			// Find nearby pavement polygons overlapping the bar bbox padded by 6m
			let nearbyPolys: EnuPolygon[] = [];
			if (pavementPolysWgs.length > 0) {
				let minLon = Number.POSITIVE_INFINITY;
				let maxLon = Number.NEGATIVE_INFINITY;
				let minLat = Number.POSITIVE_INFINITY;
				let maxLat = Number.NEGATIVE_INFINITY;
				for (const [lon, lat] of coords) {
					if (lon < minLon) minLon = lon;
					if (lon > maxLon) maxLon = lon;
					if (lat < minLat) minLat = lat;
					if (lat > maxLat) maxLat = lat;
				}
				const padLon = 6.0 / proj.mPerDegLon;
				const padLat = 6.0 / proj.mPerDegLat;
				const qMinLon = minLon - padLon;
				const qMaxLon = maxLon + padLon;
				const qMinLat = minLat - padLat;
				const qMaxLat = maxLat + padLat;
				nearbyPolys = pavementPolysWgs
					.filter(
						(poly) =>
							poly.maxLon >= qMinLon &&
							poly.minLon <= qMaxLon &&
							poly.maxLat >= qMinLat &&
							poly.minLat <= qMaxLat,
					)
					.map((poly) => projectPolygonToEnu(poly, proj));
			}

			const offsetChain = (offsetM: number): Point2D[] =>
				ptsEnu.map(([x, y]) => [x + offsetM * nx, y + offsetM * ny]);

			const shouldClip = nearbyPolys.length > 0;

			// Contrasting backing casing polygon enveloping all 4 lines
			if (!shouldClip) {
				const topEdge = ptsEnu.map(([x, y], idx) => {
					const endShift =
						idx === 0
							? -CASING_END_PAD_M
							: idx === ptsEnu.length - 1
								? CASING_END_PAD_M
								: 0;
					return proj.toLonLat(
						x + endShift * tx + CASING_HALF_DEPTH_M * nx,
						y + endShift * ty + CASING_HALF_DEPTH_M * ny,
					);
				});
				const botEdge = [...ptsEnu].reverse().map(([x, y], revIdx) => {
					const origIdx = ptsEnu.length - 1 - revIdx;
					const endShift =
						origIdx === 0
							? -CASING_END_PAD_M
							: origIdx === ptsEnu.length - 1
								? CASING_END_PAD_M
								: 0;
					return proj.toLonLat(
						x + endShift * tx - CASING_HALF_DEPTH_M * nx,
						y + endShift * ty - CASING_HALF_DEPTH_M * ny,
					);
				});
				const casingRing = [...topEdge, ...botEdge, topEdge[0]];
				casingFeatures.push({
					type: "Feature",
					geometry: {
						type: "Polygon",
						coordinates: [casingRing],
					},
					properties: {
						kind: "hold_short_casing",
						key,
					},
				});
			} else {
				const slices = CASING_SLICE_OFFSETS_M.map((offM) => {
					const shifted = offsetChain(offM);
					const sCum = computeCumDist(shifted);
					const intervals = trimIntervals(
						clipPolylineToPavementIntervals(shifted, sCum, nearbyPolys),
						CASING_CLIP_TRIM_M,
						0.6,
					);
					return { shifted, sCum, intervals };
				});

				for (let si = 0; si < slices.length - 1; si++) {
					const lo = slices[si];
					const hi = slices[si + 1];
					for (const [a0, b0] of lo.intervals) {
						for (const [a1, b1] of hi.intervals) {
							const ovLo = Math.max(a0, a1);
							const ovHi = Math.min(b0, b1);
							if (ovHi - ovLo < 0.4) continue;

							const loTrapStart = interpolateAlongPolyline(
								lo.shifted,
								lo.sCum,
								a0,
							);
							const loTrapEnd = interpolateAlongPolyline(
								lo.shifted,
								lo.sCum,
								b0,
							);
							const hiTrapStart = interpolateAlongPolyline(
								hi.shifted,
								hi.sCum,
								a1,
							);
							const hiTrapEnd = interpolateAlongPolyline(
								hi.shifted,
								hi.sCum,
								b1,
							);
							const trapValid =
								isSegmentFullyInsidePavement(
									loTrapStart,
									hiTrapStart,
									nearbyPolys,
								) &&
								isSegmentFullyInsidePavement(loTrapEnd, hiTrapEnd, nearbyPolys);

							const useA0 = trapValid ? a0 : ovLo;
							const useB0 = trapValid ? b0 : ovHi;
							const useA1 = trapValid ? a1 : ovLo;
							const useB1 = trapValid ? b1 : ovHi;

							const loEdge = extractPolylineSlice(
								lo.shifted,
								lo.sCum,
								useA0,
								useB0,
							);
							const hiEdge = extractPolylineSlice(
								hi.shifted,
								hi.sCum,
								useA1,
								useB1,
							);
							if (loEdge.length < 2 || hiEdge.length < 2) continue;
							if (
								!trapValid &&
								(!isSegmentFullyInsidePavement(
									loEdge[0],
									hiEdge[0],
									nearbyPolys,
								) ||
									!isSegmentFullyInsidePavement(
										loEdge[loEdge.length - 1],
										hiEdge[hiEdge.length - 1],
										nearbyPolys,
									))
							) {
								continue;
							}
							const ringEnu = [...loEdge, ...[...hiEdge].reverse()];
							const ringWgs = ringEnu.map(([e, n]) => proj.toLonLat(e, n));
							ringWgs.push(ringWgs[0]);
							casingFeatures.push({
								type: "Feature",
								geometry: {
									type: "Polygon",
									coordinates: [ringWgs],
								},
								properties: {
									kind: "hold_short_casing",
									key,
								},
							});
						}
					}
				}
			}

			// 2 Solid lines on the holding/taxiway side (-nx, -ny)
			for (const offM of SOLID_OFFSETS_M) {
				const shifted = offsetChain(offM);
				if (!shouldClip) {
					lineFeatures.push({
						type: "Feature",
						geometry: {
							type: "LineString",
							coordinates: shifted.map(([e, n]) => proj.toLonLat(e, n)),
						},
						properties: {
							kind: "hold_short_solid",
							holdKind,
							key,
						},
					});
					continue;
				}
				const sCum = computeCumDist(shifted);
				const clipped = trimIntervals(
					clipPolylineToPavementIntervals(shifted, sCum, nearbyPolys),
					LINE_CLIP_TRIM_M,
					0.8,
				);
				for (const [s0, s1] of clipped) {
					const sub = extractPolylineSlice(shifted, sCum, s0, s1);
					if (sub.length >= 2) {
						lineFeatures.push({
							type: "Feature",
							geometry: {
								type: "LineString",
								coordinates: sub.map(([e, n]) => proj.toLonLat(e, n)),
							},
							properties: {
								kind: "hold_short_solid",
								holdKind,
								key,
							},
						});
					}
				}
			}

			// 2 Phase-aligned ground-space dashed lines on the protected runway side (+nx, +ny)
			const dashIntervals: [number, number][] = [];
			if (totalLen <= 4.2) {
				const gap = 0.22 * totalLen;
				const seg = 0.5 * (totalLen - gap);
				dashIntervals.push([0, seg], [seg + gap, totalLen]);
			} else {
				const dashLen = 2.4;
				const gapLen = 1.75;
				const cycle = dashLen + gapLen;
				const nDashes = Math.max(2, Math.floor((totalLen + gapLen) / cycle));
				const patternSpan = nDashes * dashLen + (nDashes - 1) * gapLen;
				const startOffset = Math.max(0, 0.5 * (totalLen - patternSpan));
				for (let i = 0; i < nDashes; i++) {
					const s0 = startOffset + i * cycle;
					const s1 = Math.min(totalLen, s0 + dashLen);
					if (s1 - s0 >= 0.7) {
						dashIntervals.push([s0, s1]);
					}
				}
			}

			for (const offM of DASHED_OFFSETS_M) {
				const shifted = offsetChain(offM);
				const sCum = shouldClip ? computeCumDist(shifted) : cumDist;
				const sTotal = sCum[sCum.length - 1];
				const mappedDashes: [number, number][] =
					shouldClip && Math.abs(sTotal - totalLen) > 1e-4 && totalLen > 1e-6
						? dashIntervals.map(([d0, d1]) => [
								(d0 / totalLen) * sTotal,
								(d1 / totalLen) * sTotal,
							])
						: dashIntervals;
				const activeDashes = shouldClip
					? intersectIntervalLists(
							mappedDashes,
							trimIntervals(
								clipPolylineToPavementIntervals(shifted, sCum, nearbyPolys),
								LINE_CLIP_TRIM_M,
								0.5,
							),
							0.5,
						)
					: mappedDashes;

				for (const [s0, s1] of activeDashes) {
					const sub = extractPolylineSlice(shifted, sCum, s0, s1);
					if (sub.length >= 2) {
						lineFeatures.push({
							type: "Feature",
							geometry: {
								type: "LineString",
								coordinates: sub.map(([e, n]) => proj.toLonLat(e, n)),
							},
							properties: {
								kind: "hold_short_dashed",
								holdKind,
								key,
							},
						});
					}
				}
			}
		}
	}

	return {
		lines: { type: "FeatureCollection", features: lineFeatures },
		casings: { type: "FeatureCollection", features: casingFeatures },
	};
}

function polygonRingToPaddedObb(
	ringEnu: readonly Point2D[],
	padM: number,
): RunwayObb | null {
	if (ringEnu.length < 3) return null;
	let bestDx = 1;
	let bestDy = 0;
	let bestLen = 0;
	for (let i = 0; i < ringEnu.length; i++) {
		const a = ringEnu[i];
		const b = ringEnu[(i + 1) % ringEnu.length];
		const dx = b[0] - a[0];
		const dy = b[1] - a[1];
		const len = Math.hypot(dx, dy);
		if (len > bestLen) {
			bestLen = len;
			bestDx = dx / len;
			bestDy = dy / len;
		}
	}
	if (bestLen < 1) return null;

	const ux = bestDx;
	const uy = bestDy;
	const px = -uy;
	const py = ux;
	const originX = ringEnu[0][0];
	const originY = ringEnu[0][1];

	let minS = Number.POSITIVE_INFINITY;
	let maxS = Number.NEGATIVE_INFINITY;
	let minQ = Number.POSITIVE_INFINITY;
	let maxQ = Number.NEGATIVE_INFINITY;
	for (const [x, y] of ringEnu) {
		const dx = x - originX;
		const dy = y - originY;
		const s = dx * ux + dy * uy;
		const q = dx * px + dy * py;
		if (s < minS) minS = s;
		if (s > maxS) maxS = s;
		if (q < minQ) minQ = q;
		if (q > maxQ) maxQ = q;
	}

	const midQ = 0.5 * (minQ + maxQ);
	const halfW = 0.5 * (maxQ - minQ) + padM;
	return {
		originX: originX + midQ * px,
		originY: originY + midQ * py,
		ux,
		uy,
		px,
		py,
		minAlong: minS - padM,
		maxAlong: maxS + padM,
		halfWidth: halfW,
	};
}

/**
 * Clip taxiway label centerlines outside padded runway & stopway/blastpad polygons so
 * taxiway sign pills (e.g. KABQ `A1` adjacent to Runway 08's blastpad, or high-speed exits)
 * never render on top of runway pavement, thresholds, or blastpads.
 */
export function buildClippedTaxiwayLabels(
	rawTaxiwayFeatures: readonly RawMvtFeatureLike[],
	dedupedRunways: readonly RunwayRecord[],
	rawStopwayFeatures: readonly RawMvtFeatureLike[] = [],
): GeoJsonFeatureCollection<GeoJsonLineFeature<ClippedTaxiwayLabelProps>> {
	const runwaysByAirport = new Map<string, RunwayRecord[]>();
	for (const r of dedupedRunways) {
		if (!r.airportId) continue;
		let list = runwaysByAirport.get(r.airportId);
		if (!list) {
			list = [];
			runwaysByAirport.set(r.airportId, list);
		}
		list.push(r);
	}

	const stopwaysByAirport = new Map<string, LonLat[][]>();
	const seenStopways = new Set<string>();
	for (const stp of rawStopwayFeatures) {
		const apt = String(stp.properties?.airport_id ?? "").trim();
		if (!apt) continue;
		for (const ring of extractPolygonExteriorRings(stp.geometry)) {
			const skey = `${apt}:${canonicalChainKey(ring, 5)}`;
			if (seenStopways.has(skey)) continue;
			seenStopways.add(skey);
			let list = stopwaysByAirport.get(apt);
			if (!list) {
				list = [];
				stopwaysByAirport.set(apt, list);
			}
			list.push(ring);
		}
	}

	const airportExclusionCache = new Map<
		string,
		{ proj: EnuProjection; obbs: RunwayObb[] }
	>();

	const getAirportExclusions = (
		airportId: string,
		fallbackLon: number,
		fallbackLat: number,
	): { proj: EnuProjection; obbs: RunwayObb[] } => {
		const cached = airportExclusionCache.get(airportId);
		if (cached) return cached;

		const rwys = runwaysByAirport.get(airportId) ?? [];
		const stps = stopwaysByAirport.get(airportId) ?? [];
		let lon0 = fallbackLon;
		let lat0 = fallbackLat;
		if (rwys.length > 0) {
			let sLon = 0;
			let sLat = 0;
			for (const r of rwys) {
				sLon += r.end1Lon + r.end2Lon;
				sLat += r.end1Lat + r.end2Lat;
			}
			lon0 = sLon / (rwys.length * 2);
			lat0 = sLat / (rwys.length * 2);
		}

		const proj = createEnuProjection(lon0, lat0);
		const obbs: RunwayObb[] = [];
		const RUNWAY_LABEL_PAD_M = 14;
		const STOPWAY_LABEL_PAD_M = 10;

		for (const r of rwys) {
			const [x1, y1] = proj.toEnu(r.end1Lon, r.end1Lat);
			const [x2, y2] = proj.toEnu(r.end2Lon, r.end2Lat);
			const dx = x2 - x1;
			const dy = y2 - y1;
			const L = Math.hypot(dx, dy);
			if (L < 10) continue;
			const ux = dx / L;
			const uy = dy / L;
			const W = Math.min(90, Math.max(15, r.widthFt * FT_TO_M));
			obbs.push({
				originX: x1,
				originY: y1,
				ux,
				uy,
				px: -uy,
				py: ux,
				minAlong: -RUNWAY_LABEL_PAD_M,
				maxAlong: L + RUNWAY_LABEL_PAD_M,
				halfWidth: 0.5 * W + RUNWAY_LABEL_PAD_M,
			});
		}

		for (const ring of stps) {
			const ringEnu = ring.map(([lon, lat]) => proj.toEnu(lon, lat));
			const obb = polygonRingToPaddedObb(ringEnu, STOPWAY_LABEL_PAD_M);
			if (obb) obbs.push(obb);
		}

		const entry = { proj, obbs };
		airportExclusionCache.set(airportId, entry);
		return entry;
	};

	const seenChains = new Set<string>();
	const features: GeoJsonLineFeature<ClippedTaxiwayLabelProps>[] = [];
	const MIN_SURVIVING_SEGMENT_M = 22;
	const SHORT_CONNECTOR_MAX_M = 220;

	for (const feat of rawTaxiwayFeatures) {
		const p = feat.properties;
		if (!p) continue;
		if (p.kind !== "taxiway") continue;
		const designator = String(p.designator ?? "").trim();
		if (!designator) continue;
		const airportId = String(p.airport_id ?? "").trim();

		for (const coords of extractLineCoordinateChains(feat.geometry)) {
			const chainKey = `${airportId}:${designator}:${canonicalChainKey(coords, 5)}`;
			if (seenChains.has(chainKey)) continue;
			seenChains.add(chainKey);

			const { proj, obbs } = getAirportExclusions(
				airportId,
				coords[0][0],
				coords[0][1],
			);
			const ptsEnu = coords.map(([lon, lat]) => proj.toEnu(lon, lat));
			const surviving = subtractPolylineByObbs(
				ptsEnu,
				obbs,
				MIN_SURVIVING_SEGMENT_M,
			);

			for (const chainEnu of surviving) {
				const lenM = polylineLength(chainEnu);
				features.push({
					type: "Feature",
					geometry: {
						type: "LineString",
						coordinates: chainEnu.map(([e, n]) => proj.toLonLat(e, n)),
					},
					properties: {
						airport_id: airportId,
						designator,
						is_short: lenM < SHORT_CONNECTOR_MAX_M,
					},
				});
			}
		}
	}

	return { type: "FeatureCollection", features };
}

/**
 * Deterministic order-invariant memoization key over visible MVT surface marking inputs.
 * Prevents redundant GeoJSON `setData()` calls and 3D terrain RTT re-rasterization churn
 * when panning, zooming, or pitching across already-loaded diagram tiles.
 */
export function computeSurfaceMarkingsMemoKey(inputs: {
	runways: readonly RawMvtFeatureLike[];
	runwayLabels?: readonly RawMvtFeatureLike[];
	holdShorts: readonly RawMvtFeatureLike[];
	taxiwayCenterlines?: readonly RawMvtFeatureLike[];
	stopways?: readonly RawMvtFeatureLike[];
	pavementFeatures?: readonly RawMvtFeatureLike[];
	includeMarkings?: boolean;
}): string {
	const rwyKeys = new Set<string>();
	for (const f of inputs.runways) {
		const p = f.properties;
		if (!p) continue;
		const apt = String(p.airport_id ?? "").trim();
		const rwy = String(p.runway_id ?? "").trim();
		if (apt || rwy) {
			rwyKeys.add(`${apt}:${rwy}`);
		} else {
			const e1Lon = parseFiniteNum(p.end1_lon);
			const e1Lat = parseFiniteNum(p.end1_lat);
			const e2Lon = parseFiniteNum(p.end2_lon);
			const e2Lat = parseFiniteNum(p.end2_lat);
			if (
				e1Lon !== null &&
				e1Lat !== null &&
				e2Lon !== null &&
				e2Lat !== null
			) {
				rwyKeys.add(
					`${e1Lon.toFixed(5)},${e1Lat.toFixed(5)}:${e2Lon.toFixed(5)},${e2Lat.toFixed(5)}`,
				);
			}
		}
	}

	const alsKeys = new Set<string>();
	if (inputs.runwayLabels) {
		for (const f of inputs.runwayLabels) {
			const p = f.properties;
			if (!p) continue;
			const apt = String(p.airport_id ?? "").trim();
			const lbl = String(p.label ?? "")
				.trim()
				.toUpperCase();
			const als = cleanUpper(p.als_type);
			if (apt && lbl && als) {
				alsKeys.add(`${apt}:${lbl}:${als}`);
			}
		}
	}

	const hsKeys = new Set<string>();
	for (const f of inputs.holdShorts) {
		const p = f.properties ?? {};
		const apt = String(p.airport_id ?? "").trim();
		const kind = String(p.kind ?? "runway").trim();
		for (const coords of extractLineCoordinateChains(f.geometry)) {
			hsKeys.add(`${apt}:${kind}:${canonicalChainKey(coords, 5)}`);
		}
	}

	const twyKeys = new Set<string>();
	if (inputs.taxiwayCenterlines) {
		for (const f of inputs.taxiwayCenterlines) {
			const p = f.properties;
			if (!p || p.kind !== "taxiway") continue;
			const desig = String(p.designator ?? "").trim();
			if (!desig) continue;
			const apt = String(p.airport_id ?? "").trim();
			for (const coords of extractLineCoordinateChains(f.geometry)) {
				twyKeys.add(`${apt}:${desig}:${canonicalChainKey(coords, 5)}`);
			}
		}
	}

	const stpKeys = new Set<string>();
	if (inputs.stopways) {
		for (const f of inputs.stopways) {
			const apt = String(f.properties?.airport_id ?? "").trim();
			for (const ring of extractPolygonExteriorRings(f.geometry)) {
				stpKeys.add(`${apt}:${canonicalChainKey(ring, 5)}`);
			}
		}
	}

	const parts = [
		`R[${Array.from(rwyKeys).sort().join("|")}]`,
		`L[${Array.from(alsKeys).sort().join("|")}]`,
		`H[${Array.from(hsKeys).sort().join("|")}]`,
		`T[${Array.from(twyKeys).sort().join("|")}]`,
		`S[${Array.from(stpKeys).sort().join("|")}]`,
	];

	if (inputs.pavementFeatures) {
		const pavKeys = new Set<string>();
		for (const f of inputs.pavementFeatures) {
			const apt = String(f.properties?.airport_id ?? "").trim();
			for (const ring of extractPolygonExteriorRings(f.geometry)) {
				let minLon = Number.POSITIVE_INFINITY;
				let maxLon = Number.NEGATIVE_INFINITY;
				let minLat = Number.POSITIVE_INFINITY;
				let maxLat = Number.NEGATIVE_INFINITY;
				for (const [lon, lat] of ring) {
					if (lon < minLon) minLon = lon;
					if (lon > maxLon) maxLon = lon;
					if (lat < minLat) minLat = lat;
					if (lat > maxLat) maxLat = lat;
				}
				pavKeys.add(
					`${apt}:${ring.length}:${minLon.toFixed(5)},${minLat.toFixed(5)},${maxLon.toFixed(5)},${maxLat.toFixed(5)}`,
				);
			}
		}
		parts.push(`P[${Array.from(pavKeys).sort().join("|")}]`);
	}

	if (inputs.includeMarkings === false) {
		parts.unshift("M0");
	}

	return parts.join("#");
}
