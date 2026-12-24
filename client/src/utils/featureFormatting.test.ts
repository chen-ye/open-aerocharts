/// <reference types="node" />

import assert from "node:assert/strict";
import test from "node:test";
import {
	formatBearingDeg,
	formatFeatureForInspector,
	formatMagVarDeg,
	normalizeBearingDeg,
} from "./featureFormatting.ts";

test("normalizeBearingDeg and formatBearingDeg enforce canonical [0.0, 360.0) wrap including due North", () => {
	assert.equal(normalizeBearingDeg(0), 0);
	assert.equal(normalizeBearingDeg(359.99), 0);
	assert.equal(normalizeBearingDeg(360), 0);
	assert.equal(normalizeBearingDeg(-90), 270);
	assert.equal(normalizeBearingDeg(""), null);
	assert.equal(normalizeBearingDeg(null), null);
	assert.equal(normalizeBearingDeg(Number.NaN), null);

	assert.equal(formatBearingDeg(0, "T"), "000°T");
	assert.equal(formatBearingDeg(359.99, "T"), "000°T");
	assert.equal(formatBearingDeg(90, "T"), "090°T");
	assert.equal(formatBearingDeg(297.8, "T"), "297.8°T");
	assert.equal(formatBearingDeg(5.25, "M"), "005.3°M");
	assert.equal(formatBearingDeg("", "T"), null);
});

test("formatMagVarDeg formats signed East-positive magnetic variation", () => {
	assert.equal(formatMagVarDeg(14), "14.0° E");
	assert.equal(formatMagVarDeg(-15.2), "15.2° W");
	assert.equal(formatMagVarDeg(0), "0.0°");
	assert.equal(formatMagVarDeg(null), null);
});

test("formatFeatureForInspector formats enriched airports including sea-level elevation and NASR beacon", () => {
	const formatted = formatFeatureForInspector({
		sourceLayer: "airports",
		properties: {
			id: "KSFO",
			icao_id: "KSFO",
			faa_id: "SFO",
			elevation: 0,
			has_tower: true,
			tower_type: "ATCT-TRACON",
			far_139: "I E",
			mag_var_deg: 13.8,
			beacon_color: "WG",
			frequencies: JSON.stringify([{ use: "TWR", freq: 120.5 }]),
		},
	});

	assert.equal(formatted.title, "Airport");
	assert.deepEqual(
		formatted.badges.map((b) => b.label),
		["ATCT-TRACON", "Beacon WG", "FAR 139 I E"],
	);
	const byKey = new Map(formatted.entries.map((e) => [e.key, e]));
	assert.equal(byKey.get("elevation")?.value, "0 ft MSL");
	assert.equal(byKey.get("mag_var_deg")?.value, "13.8° E");
	assert.equal(byKey.get("beacon_color")?.value, "WG (White / Green — Civil)");
	assert.equal(byKey.get("tower_type")?.value, "ATCT-TRACON");
	assert.equal(byKey.has("has_tower"), false);
	assert.deepEqual(byKey.get("frequencies")?.lines, ["TWR: 120.5"]);
});

test("formatFeatureForInspector formats runway_labels lighting badges, displaced threshold, LAHSO, and true bearing", () => {
	const formatted = formatFeatureForInspector({
		sourceLayer: "runway_labels",
		properties: {
			label: "28R",
			runway_id: "10L/28R",
			airport_id: "KSFO",
			bearing: 297.8,
			bearing_true: 297.84,
			bearing_mag: 284,
			tdze_ft: 13,
			displaced_thr_ft: 300,
			thr_lat: 37.61,
			thr_lon: -122.36,
			lahso_lat: 37.62,
			lahso_lon: -122.37,
			lahso_rwy: "19L",
			lahso_ald_ft: 7500,
			edge_lights: "HIRL",
			marking_type: "PIR",
			centerline_lights: true,
			tdz_lights: true,
			als_type: "ALSF2",
			has_rabbit: true,
			reil: false,
			vgsi: "P4L",
			vgsi_angle: 3.0,
			ils_type: "ILS/DME",
			type: "runway_label",
		},
	});

	assert.equal(formatted.title, "Runway End");
	assert.deepEqual(
		formatted.badges.map((b) => b.label),
		[
			"HIRL",
			"ALSF2",
			"SFL / Rabbit",
			"P4L 3.0°",
			"CL Lights",
			"TDZ Lights",
			"ILS/DME",
			"PIR",
		],
	);
	const byKey = new Map(formatted.entries.map((e) => [e.key, e]));
	assert.equal(byKey.get("bearing_true")?.value, "297.8°T");
	assert.equal(byKey.has("bearing"), false);
	assert.equal(byKey.get("bearing_mag")?.value, "284°M");
	assert.equal(byKey.get("tdze_ft")?.value, "13 ft MSL");
	assert.equal(byKey.get("displaced_thr_ft")?.value, "300 ft");
	assert.equal(byKey.get("lahso")?.value, "Rwy 19L · 7,500 ft ALD");
	assert.equal(byKey.has("thr_lat"), false);
	assert.equal(byKey.has("type"), false);
});

test("formatFeatureForInspector formats hotspots, towers, gates, hold_shorts, and aprons cleanly", () => {
	const hotspot = formatFeatureForInspector({
		sourceLayer: "hotspots",
		properties: {
			airport_id: "KBOS",
			hot_id: "HS 1",
			description: "Complex taxiway intersection near Rwy 4R/22L.",
			source: "AM",
		},
	});
	assert.equal(hotspot.title, "Hot Spot");
	assert.deepEqual(hotspot.badges, [
		{ label: "HS 1", tone: "amber", solid: true },
	]);
	const caution = hotspot.entries.find((e) => e.key === "description");
	assert.equal(caution?.multilineBlock, true);
	assert.deepEqual(caution?.lines, [
		"Complex taxiway intersection near Rwy 4R/22L.",
	]);

	const tower = formatFeatureForInspector({
		sourceLayer: "atc_towers",
		properties: {
			airport_id: "KABQ",
			tower_type: "ATCT",
			agl_ft: 207,
			amsl_ft: 5533,
			source: "DOF",
		},
	});
	assert.deepEqual(
		tower.badges.map((b) => b.label),
		["ATCT"],
	);
	assert.equal(
		tower.entries.find((e) => e.key === "agl_ft")?.value,
		"207 ft AGL",
	);
	assert.equal(
		tower.entries.find((e) => e.key === "amsl_ft")?.value,
		"5,533 ft MSL",
	);

	const gate = formatFeatureForInspector({
		sourceLayer: "gates",
		properties: {
			airport_id: "KSFO",
			ref: "A12",
			kind: "stand",
			heading: 0,
			heading_source: "taxilane",
		},
	});
	assert.deepEqual(
		gate.badges.map((b) => b.label),
		["Stand"],
	);
	assert.equal(gate.entries.find((e) => e.key === "heading")?.value, "000°T");

	const holdShort = formatFeatureForInspector({
		sourceLayer: "hold_shorts",
		properties: {
			airport_id: "KABQ",
			runway_id: "08/26",
			taxiway: "A1",
			kind: "ils_critical",
			facing_deg: 359.99,
		},
	});
	assert.deepEqual(holdShort.badges, [
		{ label: "ILS Critical", tone: "crimson", solid: true },
	]);
	assert.equal(
		holdShort.entries.find((e) => e.key === "facing_deg")?.value,
		"000°T",
	);

	const closedApron = formatFeatureForInspector({
		sourceLayer: "surface_pavement",
		properties: {
			airport_id: "KABQ",
			kind: "apron",
			name: "AIR CARGO",
			apron_oper: "7",
			source: "AM",
		},
	});
	assert.deepEqual(
		closedApron.badges.map((b) => b.label),
		["Closed"],
	);
	assert.equal(
		closedApron.entries.find((e) => e.key === "apron_oper")?.value,
		"Closed",
	);
	assert.equal(closedApron.title, "Apron");
	assert.equal(
		closedApron.entries.some((e) => e.key === "kind"),
		false,
	);
});

test("formatFeatureForInspector titles surface_pavement from kind (apron, taxiway, mixed)", () => {
	const dtppSurface = formatFeatureForInspector({
		sourceLayer: "surface_pavement",
		properties: {
			airport_id: "KOAK",
			kind: "mixed",
			source: "DTPP",
		},
	});
	assert.equal(dtppSurface.title, "Paved Surface");
	assert.equal(
		dtppSurface.entries.find((e) => e.key === "source")?.value,
		"DTPP",
	);
	assert.equal(
		dtppSurface.entries.some((e) => e.key === "kind"),
		false,
	);

	const osmApron = formatFeatureForInspector({
		sourceLayer: "surface_pavement",
		properties: {
			airport_id: "KHAF",
			kind: "apron",
			source: "OSM",
		},
	});
	assert.equal(osmApron.title, "Apron");
	assert.equal(osmApron.entries.find((e) => e.key === "source")?.value, "OSM");

	const closedTaxiway = formatFeatureForInspector({
		sourceLayer: "surface_pavement",
		properties: {
			airport_id: "KABQ",
			kind: "taxiway",
			designator: "A",
			twy_oper: "7",
			source: "AM",
		},
	});
	assert.equal(closedTaxiway.title, "Taxiway");
	assert.deepEqual(
		closedTaxiway.badges.map((b) => b.label),
		["Closed"],
	);
	assert.equal(
		closedTaxiway.entries.find((e) => e.key === "twy_oper")?.value,
		"Closed",
	);
});

test("formatFeatureForInspector summarizes runway end1/end2 ILS & displaced thresholds and omits raw endpoint coords/rank", () => {
	const runway = formatFeatureForInspector({
		sourceLayer: "runways",
		properties: {
			airport_id: "KSFO",
			runway_id: "10L/28R",
			length: 11870,
			width: 200,
			bearing_1: 117.79,
			bearing_2: 297.81,
			end1_lon: -122.3933919,
			end1_lat: 37.6287387,
			end1_label: "10L",
			end1_displaced_thr_ft: 0,
			end1_has_ils: false,
			end2_lon: -122.3571411,
			end2_lat: 37.6135336,
			end2_label: "28R",
			end2_displaced_thr_ft: 300,
			end2_has_ils: true,
			end2_ils_type: "ILS/DME",
			surface_type: "1",
			surface_code: "ASPH",
			rwy_oper: "2",
			edge_lights: "HIRL",
			marking_type: "PIR",
			centerline_lights: true,
			tdz_lights: true,
			rank: 1,
			source: "AM",
		},
	});

	assert.equal(runway.title, "Runway");
	assert.deepEqual(
		runway.badges.map((b) => b.label),
		["HIRL", "CL Lights", "TDZ Lights", "ILS/DME 28R", "PIR"],
	);
	const byKey = new Map(runway.entries.map((e) => [e.key, e]));
	assert.equal(byKey.get("end1_summary")?.label, "Rwy 10L");
	assert.equal(byKey.get("end1_summary")?.value, "117.8°T");
	assert.equal(byKey.get("end2_summary")?.label, "Rwy 28R");
	assert.equal(
		byKey.get("end2_summary")?.value,
		"297.8°T · ILS/DME · 300 ft disp. thr",
	);
	assert.equal(byKey.get("rwy_oper")?.value, "Open");
	assert.equal(byKey.has("end1_lon"), false);
	assert.equal(byKey.has("end2_lat"), false);
	assert.equal(byKey.has("rank"), false);
});
