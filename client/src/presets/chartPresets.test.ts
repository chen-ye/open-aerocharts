/// <reference types="node" />

import assert from "node:assert/strict";
import test from "node:test";
import { PROTOMAPS_BLACK_URL, PROTOMAPS_DARK_URL } from "../mapStyles.ts";
import { defaultAeronauticalState } from "../types/AeronauticalLayerState.ts";
import { CHART_PRESETS, getActivePresetId } from "./chartPresets.ts";

function getFixedPreset(id: string) {
	const preset = CHART_PRESETS.find((p) => p.id === id);
	assert.ok(preset && preset.id !== "clean", `Expected fixed preset ${id}`);
	return preset;
}

test("defaultAeronauticalState enables airportDiagrams & surfaceMarkings and disables airportHotspots by default", () => {
	assert.equal(defaultAeronauticalState.airportDiagrams, true);
	assert.equal(defaultAeronauticalState.surfaceMarkings, true);
	assert.equal(defaultAeronauticalState.airportHotspots, false);
});

test("chart presets configure airportDiagrams, surfaceMarkings, and airportHotspots per chart type", () => {
	for (const id of [
		"vfr-sectional",
		"vfr-terminal",
		"ifr-low",
		"helicopter",
	] as const) {
		const preset = getFixedPreset(id);
		assert.equal(preset.layers.airportDiagrams, true);
		assert.equal(preset.layers.surfaceMarkings, true);
		assert.equal(preset.layers.airportHotspots, false);
	}

	const ifrHigh = getFixedPreset("ifr-high");
	assert.equal(ifrHigh.layers.airportDiagrams, false);
	assert.equal(ifrHigh.layers.surfaceMarkings, false);
	assert.equal(ifrHigh.layers.airportHotspots, false);
});

test("getActivePresetId detects airportDiagrams, surfaceMarkings, and airportHotspots divergence under showAirportsMaster", () => {
	const ifrLow = getFixedPreset("ifr-low");
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrLow.layers },
		}),
		"ifr-low",
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrLow.layers, airportDiagrams: false },
		}),
		null,
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrLow.layers, surfaceMarkings: false },
		}),
		null,
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrLow.layers, airportHotspots: true },
		}),
		null,
	);

	const ifrHigh = getFixedPreset("ifr-high");
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrHigh.layers },
		}),
		"ifr-high",
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrHigh.layers, airportDiagrams: true },
		}),
		null,
	);
	// Airport diagram toggles are independent peers: enabling any one breaks preset identity
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: {
				...ifrHigh.layers,
				surfaceMarkings: true,
			},
		}),
		null,
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: {
				...ifrHigh.layers,
				airportHotspots: true,
			},
		}),
		null,
	);

	const vfrSectional = getFixedPreset("vfr-sectional");
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_DARK_URL,
			showTerrain: true,
			layers: { ...vfrSectional.layers, airportDiagrams: false },
		}),
		null,
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_DARK_URL,
			showTerrain: true,
			layers: { ...vfrSectional.layers, surfaceMarkings: false },
		}),
		null,
	);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_DARK_URL,
			showTerrain: true,
			layers: { ...vfrSectional.layers, airportHotspots: true },
		}),
		null,
	);
});

test("boundary presets unify CTA/ACC under artccFirs and detect divergence under showArtccMaster", () => {
	assert.equal("ctaAcc" in defaultAeronauticalState, false);
	assert.equal(defaultAeronauticalState.artccFirs, true);

	const ifrLow = getFixedPreset("ifr-low");
	assert.equal(ifrLow.layers.showArtccMaster, true);
	assert.equal(ifrLow.layers.artccFirs, true);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_BLACK_URL,
			showTerrain: false,
			layers: { ...ifrLow.layers, artccFirs: false },
		}),
		null,
	);

	const vfrSectional = getFixedPreset("vfr-sectional");
	assert.equal(vfrSectional.layers.showArtccMaster, true);
	assert.equal(vfrSectional.layers.artccFirs, false);
	assert.equal(
		getActivePresetId({
			basemap: PROTOMAPS_DARK_URL,
			showTerrain: true,
			layers: { ...vfrSectional.layers, artccFirs: true },
		}),
		null,
	);
});
