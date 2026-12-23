/// <reference types="node" />

import assert from "node:assert/strict";
import test from "node:test";
import {
	formatEsriImageryDate,
	formatEsriImageryReadout,
	selectBestEsriFeature,
} from "./esriImageryMetadata.ts";

test("selectBestEsriFeature filters by zoom level and prefers highest DrawOrder then finest SRC_RES", () => {
	const features = [
		{
			attributes: {
				SRC_DATE: 20240101,
				SRC_RES: 1.0,
				DrawOrder: 100,
				MinMapLevel: 0,
				MaxMapLevel: 11,
			},
		},
		{
			attributes: {
				SRC_DATE: 20250510,
				SRC_RES: 0.5,
				DrawOrder: 80,
				MinMapLevel: 12,
				MaxMapLevel: 19,
			},
		},
		{
			attributes: {
				SRC_DATE: 20260319,
				SRC_RES: 0.34,
				DrawOrder: 80,
				MinMapLevel: 12,
				MaxMapLevel: 19,
			},
		},
	];

	const z15 = selectBestEsriFeature(features, 15.2);
	assert.equal(z15?.SRC_DATE, 20260319);
	assert.equal(z15?.SRC_RES, 0.34);

	// Fallback when no feature spans the requested zoom level
	const z22 = selectBestEsriFeature(features, 22);
	assert.equal(z22?.DrawOrder, 100);
});

test("formatEsriImageryDate formats YYYYMMDD integers cleanly", () => {
	assert.equal(formatEsriImageryDate(20260319), "2026-03-19");
	assert.equal(formatEsriImageryDate("20251201"), "2025-12-01");
	assert.equal(formatEsriImageryDate(null), null);
	assert.equal(formatEsriImageryDate(2026), null);
});

test("formatEsriImageryReadout renders KSFO metadata string", () => {
	assert.equal(
		formatEsriImageryReadout({
			SRC_DATE: 20260319,
			SRC_RES: 0.34,
			SRC_ACC: 8.47,
			NICE_DESC: "Vantor",
			MinMapLevel: 12,
			MaxMapLevel: 19,
			DrawOrder: 80,
		}),
		"Imagery: 2026-03-19 · 0.34 m/px · ±8.5 m acc · Vantor",
	);
	assert.equal(formatEsriImageryReadout({}), null);
});
