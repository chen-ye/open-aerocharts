/// <reference types="node" />

import assert from "node:assert/strict";
import test from "node:test";
import {
	buildClippedTaxiwayLabels,
	buildHoldShortMarkings,
	buildProceduralRunwayMarkings,
	clipPolygonToObb,
	compareRunwayPrecedence,
	computeSurfaceMarkingsMemoKey,
	createEnuProjection,
	deduplicateRunways,
	extractAlsLookupFromRunwayLabels,
	type RawMvtFeatureLike,
	type RunwayObb,
	type RunwayRecord,
	subtractSegmentByObb,
} from "./runwayMarkings.ts";

test("createEnuProjection round-trips WGS84 lon/lat and matches meters-per-degree scale", () => {
	const proj = createEnuProjection(-122.3752, 37.6188);
	const [e0, n0] = proj.toEnu(-122.3752, 37.6188);
	assert.equal(e0, 0);
	assert.equal(n0, 0);

	const [lonBack, latBack] = proj.toLonLat(1250.5, -840.25);
	const [eBack, nBack] = proj.toEnu(lonBack, latBack);
	assert.ok(Math.abs(eBack - 1250.5) < 1e-6);
	assert.ok(Math.abs(nBack - -840.25) < 1e-6);
	assert.ok(proj.mPerDegLat > 110_900 && proj.mPerDegLat < 111_200);
	assert.ok(proj.mPerDegLon > 87_000 && proj.mPerDegLon < 89_000);
});

test("buildHoldShortMarkings places 2 solid lines on holding side and 2 dashed lines on runway side per build_surface.py facing_deg", () => {
	// KABQ A1 convention: hold-short bar runs East-West north of Rwy 08/26, facing_deg = 180° (due South toward runway)
	const bar: RawMvtFeatureLike = {
		properties: {
			airport_id: "KABQ",
			runway_id: "08/26",
			taxiway: "A1",
			kind: "runway",
			facing_deg: 180,
		},
		geometry: {
			type: "LineString",
			coordinates: [
				[-106.62152, 35.0447],
				[-106.6213, 35.0447],
			],
		},
	};

	// Duplicate MVT slice in adjacent tile buffer should deduplicate cleanly
	const result = buildHoldShortMarkings([bar, bar]);
	assert.equal(result.casings.features.length, 1);

	const solids = result.lines.features.filter(
		(f) => f.properties.kind === "hold_short_solid",
	);
	const dashed = result.lines.features.filter(
		(f) => f.properties.kind === "hold_short_dashed",
	);
	assert.equal(solids.length, 2, "Expected exactly 2 solid holding-side lines");
	assert.ok(
		dashed.length >= 4,
		"Expected 2 parallel rows of ground-space dashes on runway side",
	);

	// Since facing_deg = 180° (South toward runway), holding side is NORTH (lat > 35.0447)
	// and runway side is SOUTH (lat < 35.0447).
	for (const s of solids) {
		for (const [, lat] of s.geometry.coordinates) {
			assert.ok(
				lat > 35.0447,
				`Expected solid line north of bar center (holding side), got lat=${lat}`,
			);
		}
	}
	for (const d of dashed) {
		for (const [, lat] of d.geometry.coordinates) {
			assert.ok(
				lat < 35.0447,
				`Expected dashed line south of bar center (runway side), got lat=${lat}`,
			);
		}
	}

	// Opposite side of runway (KABQ E3): south of Rwy 08/26 with facing_deg = 0° (due North toward runway)
	const southBar: RawMvtFeatureLike = {
		properties: {
			airport_id: "KABQ",
			runway_id: "08/26",
			taxiway: "E3",
			kind: "runway",
			facing_deg: 0,
		},
		geometry: {
			type: "LineString",
			coordinates: [
				[-106.6185, 35.044],
				[-106.6183, 35.044],
			],
		},
	};
	const southRes = buildHoldShortMarkings([southBar]);
	const southSolids = southRes.lines.features.filter(
		(f) => f.properties.kind === "hold_short_solid",
	);
	const southDashed = southRes.lines.features.filter(
		(f) => f.properties.kind === "hold_short_dashed",
	);
	for (const s of southSolids) {
		assert.ok(s.geometry.coordinates[0][1] < 35.044);
	}
	for (const d of southDashed) {
		assert.ok(d.geometry.coordinates[0][1] > 35.044);
	}
});

test("compareRunwayPrecedence enforces FAA AC 150/5340-1M §2.1.4 ranking (PIR > NPI > BSC, ILS grade, length, width, runway_id)", () => {
	const base: RunwayRecord = {
		key: "KAAA:01/19",
		airportId: "KAAA",
		runwayId: "01/19",
		end1Lon: -100,
		end1Lat: 35,
		end2Lon: -100,
		end2Lat: 35.02,
		end1Label: "01",
		end2Label: "19",
		end1DispFt: 0,
		end2DispFt: 0,
		end1HasIls: false,
		end2HasIls: false,
		end1IlsType: "",
		end2IlsType: "",
		markingType: "BSC",
		widthFt: 150,
		lengthFt: 8000,
	};

	const bsc: RunwayRecord = { ...base, runwayId: "12/30", markingType: "BSC" };
	const npi: RunwayRecord = { ...base, runwayId: "04/22", markingType: "NPI" };
	const pirLoc: RunwayRecord = {
		...base,
		runwayId: "09/27",
		markingType: "PIR",
		end1HasIls: true,
		end1IlsType: "LOC",
	};
	const pirIls: RunwayRecord = {
		...base,
		runwayId: "08/26",
		markingType: "PIR",
		end1HasIls: true,
		end1IlsType: "ILS/DME",
		lengthFt: 8000,
	};
	const pirIlsLonger: RunwayRecord = {
		...pirIls,
		runwayId: "10L/28R",
		lengthFt: 11870,
	};
	const pirCat3: RunwayRecord = {
		...pirIls,
		runwayId: "16R/34L",
		end1IlsType: "ILS CAT III",
		lengthFt: 7500,
	};

	const ordered = [bsc, pirIls, npi, pirCat3, pirLoc, pirIlsLonger].sort(
		(a, b) => compareRunwayPrecedence(a, b),
	);
	assert.deepEqual(
		ordered.map((r) => r.runwayId),
		["16R/34L", "10L/28R", "08/26", "09/27", "04/22", "12/30"],
	);

	// Verify exact KSFO precedence order from real MVT properties
	const ksfoRunways = deduplicateRunways([
		{
			properties: {
				airport_id: "KSFO",
				runway_id: "01L/19R",
				length: 7650,
				width: 200,
				end1_lon: -122.3829285,
				end1_lat: 37.6078979,
				end2_lon: -122.3706094,
				end2_lat: 37.6264814,
				end1_label: "01L",
				end2_label: "19R",
				marking_type: "NPI",
			},
		},
		{
			properties: {
				airport_id: "KSFO",
				runway_id: "01R/19L",
				length: 8650,
				width: 200,
				end1_lon: -122.3810407,
				end1_lat: 37.6063299,
				end2_lon: -122.3671108,
				end2_lat: 37.6273422,
				end1_label: "01R",
				end2_label: "19L",
				end2_has_ils: true,
				end2_ils_type: "ILS/DME",
				marking_type: "PIR",
			},
		},
		{
			properties: {
				airport_id: "KSFO",
				runway_id: "10R/28L",
				length: 11381,
				width: 200,
				end1_lon: -122.3931054,
				end1_lat: 37.6262911,
				end2_lon: -122.3583492,
				end2_lat: 37.6117119,
				end1_label: "10R",
				end2_label: "28L",
				end2_has_ils: true,
				end2_ils_type: "ILS/DME",
				marking_type: "PIR",
			},
		},
		{
			properties: {
				airport_id: "KSFO",
				runway_id: "10L/28R",
				length: 11870,
				width: 200,
				end1_lon: -122.3933919,
				end1_lat: 37.6287387,
				end2_lon: -122.3571411,
				end2_lat: 37.6135336,
				end1_label: "10L",
				end2_label: "28R",
				end2_has_ils: true,
				end2_ils_type: "ILS/DME",
				marking_type: "PIR",
			},
		},
	]);
	const ksfoAls = extractAlsLookupFromRunwayLabels([
		{ properties: { airport_id: "KSFO", label: "28R", als_type: "ALSF2" } },
		{ properties: { airport_id: "KSFO", label: "28L", als_type: "MALSR" } },
		{ properties: { airport_id: "KSFO", label: "19L", als_type: "MALSF" } },
	]);
	ksfoRunways.sort((a, b) => compareRunwayPrecedence(a, b, ksfoAls));
	assert.deepEqual(
		ksfoRunways.map((r) => r.runwayId),
		["10L/28R", "10R/28L", "01R/19L", "01L/19R"],
	);
});

test("subtractSegmentByObb and buildProceduralRunwayMarkings clip inferior markings outside higher-precedence runways and synthesize displaced thresholds", () => {
	const obb: RunwayObb = {
		originX: 0,
		originY: 0,
		ux: 1,
		uy: 0,
		px: 0,
		py: 1,
		minAlong: 0,
		maxAlong: 100,
		halfWidth: 20,
	};

	// Crossing perpendicular segment split cleanly into two exterior pieces
	const split = subtractSegmentByObb(
		[
			[50, -60],
			[50, 60],
		],
		obb,
	);
	assert.equal(split.length, 2);
	assert.deepEqual(split[0], [
		[50, -60],
		[50, -20],
	]);
	assert.deepEqual(split[1], [
		[50, 20],
		[50, 60],
	]);

	// Segment wholly inside OBB is removed completely
	assert.deepEqual(
		subtractSegmentByObb(
			[
				[25, -10],
				[75, 10],
			],
			obb,
		),
		[],
	);

	// Grazing exterior boundary does not enter open interior
	assert.equal(
		subtractSegmentByObb(
			[
				[10, 20],
				[90, 20],
			],
			obb,
		).length,
		1,
	);

	// Build two perpendicular intersecting runways centered at (0, 0):
	// Dominant East-West PIR runway vs Inferior North-South NPI runway with displaced threshold
	const dominantEW: RawMvtFeatureLike = {
		properties: {
			airport_id: "KTEST",
			runway_id: "09/27",
			length: 9000,
			width: 200,
			end1_lon: -122.016,
			end1_lat: 37.5,
			end2_lon: -121.984,
			end2_lat: 37.5,
			end1_label: "09",
			end2_label: "27",
			end1_has_ils: true,
			end1_ils_type: "ILS/DME",
			marking_type: "PIR",
		},
	};
	const inferiorNS: RawMvtFeatureLike = {
		properties: {
			airport_id: "KTEST",
			runway_id: "18/36",
			length: 7000,
			width: 150,
			end1_lon: -122.0,
			end1_lat: 37.49,
			end2_lon: -122.0,
			end2_lat: 37.51,
			end1_label: "36",
			end2_label: "18",
			end1_displaced_thr_ft: 600,
			marking_type: "NPI",
		},
	};

	const markings = buildProceduralRunwayMarkings([
		inferiorNS,
		dominantEW,
		dominantEW, // duplicate tile slice
	]);
	assert.equal(markings.dedupedRunways.length, 2);

	// Displaced threshold on inferiorNS must emit displaced bar + lead-in arrowheads/shafts
	assert.ok(
		markings.lines.features.some(
			(f) =>
				f.properties.key === "KTEST:18/36" &&
				f.properties.kind === "thr_bar_displaced",
		),
	);
	assert.ok(
		markings.polygons.features.some(
			(f) =>
				f.properties.key === "KTEST:18/36" &&
				f.properties.kind === "displaced_arrowhead",
		),
	);
	// Intersection pavement mask must be emitted for the crossing pair
	assert.ok(
		markings.polygons.features.some(
			(f) =>
				f.properties.key === "KTEST:09/27" &&
				f.properties.kind === "intersection_mask",
		),
	);

	// Verify NO inferiorNS marking segment passes inside dominantEW's exact OBB!
	const proj = createEnuProjection(-122.0, 37.5);
	const [dx1, dy1] = proj.toEnu(-122.016, 37.5);
	const [dx2, dy2] = proj.toEnu(-121.984, 37.5);
	const domLen = Math.hypot(dx2 - dx1, dy2 - dy1);
	const domHalfW = 0.5 * (200 * 0.3048);
	const domInteriorObb: RunwayObb = {
		originX: dx1,
		originY: dy1,
		ux: (dx2 - dx1) / domLen,
		uy: (dy2 - dy1) / domLen,
		px: -(dy2 - dy1) / domLen,
		py: (dx2 - dx1) / domLen,
		minAlong: 0,
		maxAlong: domLen,
		halfWidth: domHalfW,
	};

	const inferiorLines = markings.lines.features.filter(
		(f) => f.properties.key === "KTEST:18/36",
	);
	assert.ok(inferiorLines.length > 0);
	for (const ln of inferiorLines) {
		const [c0, c1] = ln.geometry.coordinates;
		const p0 = proj.toEnu(c0[0], c0[1]);
		const p1 = proj.toEnu(c1[0], c1[1]);
		const afterReclip = subtractSegmentByObb([p0, p1], domInteriorObb);
		assert.equal(afterReclip.length, 1);
		assert.ok(
			Math.hypot(afterReclip[0][0][0] - p0[0], afterReclip[0][0][1] - p0[1]) <
				1e-4,
		);
		assert.ok(
			Math.hypot(afterReclip[0][1][0] - p1[0], afterReclip[0][1][1] - p1[1]) <
				1e-4,
		);
	}

	const inferiorArrows = markings.polygons.features.filter(
		(f) =>
			f.properties.key === "KTEST:18/36" &&
			f.properties.kind === "displaced_arrowhead",
	);
	for (const poly of inferiorArrows) {
		const ringEnu = poly.geometry.coordinates[0]
			.slice(0, -1)
			.map(([lon, lat]) => proj.toEnu(lon, lat));
		assert.equal(clipPolygonToObb(ringEnu, domInteriorObb).length, 0);
	}
});

test("buildClippedTaxiwayLabels clips KABQ A1 off Runway 08 & blastpad and flags short connector for centered placement", () => {
	const kabqRwy08 = deduplicateRunways([
		{
			properties: {
				airport_id: "KABQ",
				runway_id: "08/26",
				length: 13793,
				width: 150,
				end1_lon: -106.6215885,
				end1_lat: 35.0443527,
				end2_lon: -106.575524,
				end2_lat: 35.0440629,
			},
		},
	]);
	const kabqStopway: RawMvtFeatureLike = {
		properties: { airport_id: "KABQ", runway_end: "26" },
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					[-106.623328, 35.044056],
					[-106.621596, 35.044043],
					[-106.621596, 35.044671],
					[-106.623328, 35.044671],
					[-106.623328, 35.044056],
				],
			],
		},
	};
	const kabqA1: RawMvtFeatureLike = {
		properties: {
			airport_id: "KABQ",
			designator: "A1",
			kind: "taxiway",
		},
		geometry: {
			type: "LineString",
			coordinates: [
				[-106.621242, 35.045483],
				[-106.621306, 35.045422],
				[-106.621338, 35.045382],
				[-106.621365, 35.045334],
				[-106.621403, 35.045237],
				[-106.621408, 35.044359],
			],
		},
	};

	const clipped = buildClippedTaxiwayLabels([kabqA1, kabqA1], kabqRwy08, [
		kabqStopway,
	]);
	assert.equal(clipped.features.length, 1);
	const feat = clipped.features[0];
	assert.equal(feat.properties.designator, "A1");
	assert.equal(feat.properties.is_short, true);
	// Runway 08 north edge is ~35.04456; every clipped A1 vertex must remain cleanly north of 35.04465
	for (const [, lat] of feat.geometry.coordinates) {
		assert.ok(
			lat > 35.04465,
			`Expected clipped A1 label segment to stay off Runway 08 & blastpad, got lat=${lat}`,
		);
	}
});

test("computeSurfaceMarkingsMemoKey is invariant to feature order, duplicate tile slices, and reversed polyline direction", () => {
	const r1: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", runway_id: "10L/28R" },
	};
	const r2: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", runway_id: "01R/19L" },
	};
	const hsFwd: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", kind: "runway" },
		geometry: {
			type: "LineString",
			coordinates: [
				[-122.38, 37.61],
				[-122.3798, 37.6101],
			],
		},
	};
	const hsRev: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", kind: "runway" },
		geometry: {
			type: "LineString",
			coordinates: [
				[-122.3798, 37.6101],
				[-122.38, 37.61],
			],
		},
	};

	const k1 = computeSurfaceMarkingsMemoKey({
		runways: [r1, r2, r1],
		holdShorts: [hsFwd],
	});
	const k2 = computeSurfaceMarkingsMemoKey({
		runways: [r2, r1],
		holdShorts: [hsRev, hsFwd],
	});
	assert.equal(k1, k2);

	const k3 = computeSurfaceMarkingsMemoKey({
		runways: [r1],
		holdShorts: [hsFwd],
	});
	assert.notEqual(k1, k3);
});

test("buildHoldShortMarkings clips all 4 Pattern A offset lines and casings strictly inside a tapered taxiway polygon", () => {
	const proj = createEnuProjection(-122.375, 37.619);
	const polyEnu: [number, number][] = [
		[-12, -6],
		[12, -6],
		[6, 6],
		[-6, 6],
		[-12, -6],
	];
	const twyPoly: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO" },
		geometry: {
			type: "Polygon",
			coordinates: [polyEnu.map(([e, n]) => proj.toLonLat(e, n))],
		},
	};
	// Wide bar from x=-20 to x=+20 at y=0 facing_deg=0 (North toward runway)
	const wideBar: RawMvtFeatureLike = {
		properties: {
			airport_id: "KSFO",
			kind: "runway",
			facing_deg: 0,
		},
		geometry: {
			type: "LineString",
			coordinates: [proj.toLonLat(-20, 0), proj.toLonLat(20, 0)],
		},
	};

	const res = buildHoldShortMarkings([wideBar], [twyPoly]);
	const solids = res.lines.features.filter(
		(f) => f.properties.kind === "hold_short_solid",
	);
	const dashed = res.lines.features.filter(
		(f) => f.properties.kind === "hold_short_dashed",
	);
	assert.equal(solids.length, 2, "Expected 2 clipped solid lines");
	assert.ok(dashed.length >= 2, "Expected clipped dashed lines");
	assert.ok(res.casings.features.length >= 1, "Expected clipped casing quads");

	// Trapezoid boundary at height y in [-6, 6]: |x| <= 9 - 0.5*y
	const maxAllowedAbsX = (y: number) => 9 - 0.5 * y;

	// Solid line at y=-3.1 has half-width 10.55 (trimmed 0.4m => |x| <= 10.15)
	// Solid line at y=-1.05 has half-width 9.525 (trimmed 0.4m => |x| <= 9.125)
	// Dashed line at y=+3.1 has half-width 7.45 (trimmed 0.4m => |x| <= 7.05)
	for (const ln of res.lines.features) {
		for (const [lon, lat] of ln.geometry.coordinates) {
			const [x, y] = proj.toEnu(lon, lat);
			assert.ok(
				Math.abs(x) <= maxAllowedAbsX(y) - 0.35,
				`Pattern A vertex (${x.toFixed(2)}, ${y.toFixed(2)}) exceeds tapered edge |x|<=${maxAllowedAbsX(y).toFixed(2)}`,
			);
		}
	}
	for (const casing of res.casings.features) {
		for (const [lon, lat] of casing.geometry.coordinates[0]) {
			const [x, y] = proj.toEnu(lon, lat);
			assert.ok(
				Math.abs(x) <= maxAllowedAbsX(y) - 0.2,
				`Casing vertex (${x.toFixed(2)}, ${y.toFixed(2)}) exceeds tapered edge |x|<=${maxAllowedAbsX(y).toFixed(2)}`,
			);
		}
	}

	// Verify the lower solid line (y=-3.1) is wider than the upper dashed line (y=+3.1)
	const solidLower = solids.find((f) => {
		const [, y] = proj.toEnu(
			f.geometry.coordinates[0][0],
			f.geometry.coordinates[0][1],
		);
		return Math.abs(y - -3.1) < 0.1;
	});
	assert.ok(solidLower, "Expected lower solid line at y=-3.1");
	const [lx0] = proj.toEnu(
		solidLower.geometry.coordinates[0][0],
		solidLower.geometry.coordinates[0][1],
	);
	const [lx1] = proj.toEnu(
		solidLower.geometry.coordinates[1][0],
		solidLower.geometry.coordinates[1][1],
	);
	assert.ok(Math.abs(lx1 - lx0) > 19.5 && Math.abs(lx1 - lx0) < 20.4);
});

test("buildHoldShortMarkings unions contiguous t-intervals seamlessly across adjacent taxiway and apron polygons", () => {
	const proj = createEnuProjection(-122.375, 37.619);
	const leftHalf: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO" },
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					[-12, -8],
					[0, -8],
					[0, 8],
					[-12, 8],
					[-12, -8],
				].map(([e, n]) => proj.toLonLat(e, n)),
			],
		},
	};
	const rightHalf: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO" },
		geometry: {
			type: "Polygon",
			coordinates: [
				[
					[0, -8],
					[12, -8],
					[12, 8],
					[0, 8],
					[0, -8],
				].map(([e, n]) => proj.toLonLat(e, n)),
			],
		},
	};
	const bar: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", kind: "runway", facing_deg: 0 },
		geometry: {
			type: "LineString",
			coordinates: [proj.toLonLat(-15, 0), proj.toLonLat(15, 0)],
		},
	};

	const res = buildHoldShortMarkings([bar], [leftHalf, rightHalf]);
	const solids = res.lines.features.filter(
		(f) => f.properties.kind === "hold_short_solid",
	);
	assert.equal(
		solids.length,
		2,
		"Expected 2 continuous solid lines across shared edge with zero split gap",
	);
	for (const s of solids) {
		const [x0] = proj.toEnu(
			s.geometry.coordinates[0][0],
			s.geometry.coordinates[0][1],
		);
		const [x1] = proj.toEnu(
			s.geometry.coordinates[1][0],
			s.geometry.coordinates[1][1],
		);
		assert.ok(x0 < -11.5 && x1 > 11.5, `Expected full span, got ${x0}..${x1}`);
	}
});

test("buildHoldShortMarkings excludes segments and casings passing through a polygon hole", () => {
	const proj = createEnuProjection(-122.375, 37.619);
	const polyWithHole: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO" },
		geometry: {
			type: "Polygon",
			coordinates: [
				// Outer box x in [-16, 16], y in [-8, 8]
				[
					[-16, -8],
					[16, -8],
					[16, 8],
					[-16, 8],
					[-16, -8],
				].map(([e, n]) => proj.toLonLat(e, n)),
				// Hole x in [-3, 3], y in [-5, 5]
				[
					[-3, -5],
					[3, -5],
					[3, 5],
					[-3, 5],
					[-3, -5],
				].map(([e, n]) => proj.toLonLat(e, n)),
			],
		},
	};
	const bar: RawMvtFeatureLike = {
		properties: { airport_id: "KSFO", kind: "runway", facing_deg: 0 },
		geometry: {
			type: "LineString",
			coordinates: [proj.toLonLat(-16, 0), proj.toLonLat(16, 0)],
		},
	};

	const res = buildHoldShortMarkings([bar], [polyWithHole]);
	const solids = res.lines.features.filter(
		(f) => f.properties.kind === "hold_short_solid",
	);
	assert.equal(
		solids.length,
		4,
		"Expected each of 2 solid lines to split around the central hole",
	);
	for (const ln of res.lines.features) {
		const coords = ln.geometry.coordinates;
		const [x0, y0] = proj.toEnu(coords[0][0], coords[0][1]);
		const [x1, y1] = proj.toEnu(coords[1][0], coords[1][1]);
		const xm = 0.5 * (x0 + x1);
		const ym = 0.5 * (y0 + y1);
		for (const [x, y] of [
			[x0, y0],
			[xm, ym],
			[x1, y1],
		]) {
			const inHole = Math.abs(x) < 3.0 && Math.abs(y) < 5.0;
			assert.ok(
				!inHole,
				`Expected line to stay outside hole, found (${x.toFixed(2)}, ${y.toFixed(2)})`,
			);
		}
	}
	for (const casing of res.casings.features) {
		const ring = casing.geometry.coordinates[0]
			.slice(0, -1)
			.map(([lon, lat]) => proj.toEnu(lon, lat));
		let cx = 0;
		let cy = 0;
		for (const [x, y] of ring) {
			cx += x;
			cy += y;
			assert.ok(
				!(Math.abs(x) < 3.0 && Math.abs(y) < 5.0),
				`Casing corner (${x.toFixed(2)}, ${y.toFixed(2)}) inside hole`,
			);
		}
		cx /= ring.length;
		cy /= ring.length;
		assert.ok(
			!(Math.abs(cx) < 3.0 && Math.abs(cy) < 5.0),
			`Casing centroid (${cx.toFixed(2)}, ${cy.toFixed(2)}) inside hole`,
		);
	}
});
