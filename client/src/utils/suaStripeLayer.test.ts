/// <reference types="node" />

import assert from "node:assert/strict";
import test from "node:test";
import {
	buildShiftedMercatorMatrix,
	buildSuaPolygonBatch,
	computeSuaBandWidthCssPx,
	computeSuaBandWidthMercator,
	lngLatToMercator,
	type SuaFeatureLike,
} from "./suaStripeLayer.ts";

test("lngLatToMercator maps cardinal coordinates accurately", () => {
	const [x0, y0] = lngLatToMercator(0, 0);
	assert.ok(Math.abs(x0 - 0.5) < 1e-12);
	assert.ok(Math.abs(y0 - 0.5) < 1e-12);

	const [xw, yn] = lngLatToMercator(-180, 85.051129);
	assert.ok(Math.abs(xw - 0) < 1e-12);
	assert.ok(Math.abs(yn - 0) < 1e-6);

	const [xe, ys] = lngLatToMercator(180, -85.051129);
	assert.ok(Math.abs(xe - 1) < 1e-12);
	assert.ok(Math.abs(ys - 1) < 1e-6);
});

test("computeSuaBandWidthCssPx interpolates linearly from 5px at z4 to 8px at z10", () => {
	assert.equal(computeSuaBandWidthCssPx(2), 5);
	assert.equal(computeSuaBandWidthCssPx(4), 5);
	assert.equal(computeSuaBandWidthCssPx(7), 6.5);
	assert.equal(computeSuaBandWidthCssPx(10), 8);
	assert.equal(computeSuaBandWidthCssPx(14), 8);

	const mercZ10 = computeSuaBandWidthMercator(10);
	assert.ok(Math.abs(mercZ10 - 8 / (512 * 1024)) < 1e-15);
});

test("buildShiftedMercatorMatrix applies Float64 origin translation cleanly", () => {
	// Identity matrix scaled by 2
	const m = [2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 1, 0, 10, 20, 0, 1];
	const shifted = buildShiftedMercatorMatrix(m, 0.25, 0.5);
	assert.ok(Math.abs(shifted[12] - 10.5) < 1e-6);
	assert.ok(Math.abs(shifted[13] - 21.5) < 1e-6);
	assert.equal(shifted[14], 0);
	assert.equal(shifted[15], 1);
});

test("buildSuaPolygonBatch filters, splits MOA vs PRW, deduplicates, and preserves holes", () => {
	const prwSquare: SuaFeatureLike = {
		properties: { is_sua: true, type: "R", name: "R-2505" },
		geometry: {
			type: "Polygon",
			coordinates: [
				// Outer ring
				[
					[-118.0, 35.5],
					[-117.5, 35.5],
					[-117.5, 36.0],
					[-118.0, 36.0],
					[-118.0, 35.5],
				],
				// Circular/square cutout hole (like L72 / KIYK)
				[
					[-117.8, 35.7],
					[-117.8, 35.8],
					[-117.7, 35.8],
					[-117.7, 35.7],
					[-117.8, 35.7],
				],
			],
		},
	};

	const moaTri: SuaFeatureLike = {
		properties: { is_sua: true, type: "MOA", name: "ISABELLA MOA" },
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					[-118.5, 35.5],
					[-118.1, 35.5],
					[-118.3, 35.9],
					[-118.5, 35.5],
				],
			],
		},
	};

	const classB: SuaFeatureLike = {
		properties: { is_sua: false, type: "CLASS_B", airspace_class: "B" },
		geometry: prwSquare.geometry,
	};

	const classE: SuaFeatureLike = {
		properties: { is_sua: true, type: "E" },
		geometry: prwSquare.geometry,
	};

	// Pass duplicate of prwSquare (simulating cross-tile unclipped MVT repeat)
	const batch = buildSuaPolygonBatch([
		prwSquare,
		prwSquare,
		moaTri,
		classB,
		classE,
	]);

	assert.equal(batch.polygons.length, 2);
	const prw = batch.polygons[0];
	const moa = batch.polygons[1];

	assert.equal(prw.isMoa, false);
	assert.equal(moa.isMoa, true);

	// PRW has 4 outer edges + 4 hole edges = 8 edges -> 24 fan verts, 48 capsule verts
	assert.equal(prw.fanCount, 8 * 3);
	assert.equal(prw.capCount, 8 * 6);

	// MOA has 3 edges -> 9 fan verts, 18 capsule verts
	assert.equal(moa.fanCount, 3 * 3);
	assert.equal(moa.capCount, 3 * 6);
});

test("buildSuaPolygonBatch skips overzoomed interior tile-buffer clip rectangles", () => {
	// Simulate MapLibre overzoom slicer clipping R-2508 to [-128, 4224] around tile 10/178/403
	const tile = { z: 10, x: 178, y: 403 };
	const tileSize = 1 / 2 ** tile.z;
	const toLngLat = (tx: number, ty: number): [number, number] => {
		const mx = (tile.x + tx / 4096) * tileSize;
		const my = (tile.y + ty / 4096) * tileSize;
		const lng = mx * 360 - 180;
		const lat = (Math.atan(Math.sinh(Math.PI * (1 - 2 * my))) * 180) / Math.PI;
		return [lng, lat];
	};

	const clippedInteriorTile: SuaFeatureLike = {
		properties: { is_sua: true, type: "R", name: "R-2508" },
		tile,
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					toLngLat(-128, -128),
					toLngLat(4224, -128),
					toLngLat(4224, 4224),
					toLngLat(-128, 4224),
					toLngLat(-128, -128),
				],
			],
		},
	};

	const partialTile: SuaFeatureLike = {
		properties: { is_sua: true, type: "R", name: "R-2505" },
		tile,
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					toLngLat(-128, 1200),
					toLngLat(2048, 1200), // real edge inside tile
					toLngLat(2048, 4224), // real edge inside tile
					toLngLat(-128, 4224), // artificial clip wall outside tile
					toLngLat(-128, 1200), // artificial clip wall outside tile
				],
			],
		},
	};

	const batch = buildSuaPolygonBatch([clippedInteriorTile, partialTile]);
	// Clipped interior tile has zero real boundary edges -> completely skipped!
	assert.equal(batch.polygons.length, 1);
	// Partial tile keeps all 4 edges for closed XOR interior fan (12 verts),
	// but only the 2 real interior edges for capsules (12 verts), dropping the 2 buffer walls!
	assert.equal(batch.polygons[0].fanCount, 4 * 3);
	assert.equal(batch.polygons[0].capCount, 2 * 6);
});

test("buildSuaPolygonBatch subdivides long segments for Globe curvature", () => {
	const wideWarning: SuaFeatureLike = {
		properties: { is_sua: true, type: "W", name: "W-291" },
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					[-122.0, 32.0],
					[-116.0, 32.0], // 6 degrees wide -> > 0.008 Mercator -> subdivided
					[-116.0, 33.0],
					[-122.0, 33.0],
					[-122.0, 32.0],
				],
			],
		},
	};

	const batch = buildSuaPolygonBatch([wideWarning]);
	assert.equal(batch.polygons.length, 1);
	// 6 degrees = 6/360 = 0.01667 Mercator -> ceil(0.01667 / 0.008) = 3 segments per top/bottom edge
	// Total edges = 3 + 1 + 3 + 1 = 8
	assert.equal(batch.polygons[0].fanCount, 8 * 3);
	assert.equal(batch.polygons[0].capCount, 8 * 6);
});
