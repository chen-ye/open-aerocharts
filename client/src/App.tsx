import { Theme } from "@radix-ui/themes";
import { useCallback, useEffect, useRef, useState } from "react";
import { FlightPlanPanel } from "./components/FlightPlanPanel/FlightPlanPanel";
import { AeroMap } from "./components/Map/AeroMap";
import { MobileBottomSheet } from "./components/MobileBottomSheet/MobileBottomSheet";
import { SettingsPanel } from "./components/SettingsPanel/SettingsPanel";
import { DEFAULT_BASEMAP_URL, ESRI_WORLD_IMAGERY_ID } from "./mapStyles";
import type {
	AeronauticalLayerState,
	WaypointUsage,
} from "./types/AeronauticalLayerState";
import { defaultAeronauticalState } from "./types/AeronauticalLayerState";
import type { FlightPlan, SearchIndex } from "./types/FlightPlan";

export const accentColor = "iris" as const;
export const grayColor = "gray" as const;

type AeronauticalBooleanKey = {
	[K in keyof AeronauticalLayerState]: AeronauticalLayerState[K] extends boolean
		? K
		: never;
}[keyof AeronauticalLayerState];

const parseWaypointUsage = (val: string | null): WaypointUsage => {
	if (val === "high" || val === "low") return val;
	return "all";
};

const parsePercentParam = (val: string | null, fallback = 100): number => {
	if (val === null) return fallback;
	const parsed = Number.parseInt(val, 10);
	if (Number.isNaN(parsed)) return fallback;
	return Math.min(100, Math.max(0, parsed));
};

function App() {
	const [basemapUrlOrId, setBasemapUrlOrId] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		return params.get("basemap") || DEFAULT_BASEMAP_URL;
	});

	const [showTerrain, setShowTerrain] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		return params.get("terrain") === "true";
	});

	const [basemapBrightness, setBasemapBrightness] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		const brightness = params.get("brightness");
		return brightness ? parseInt(brightness, 10) : 100;
	});

	const [diagramOpacity, setDiagramOpacity] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		return parsePercentParam(params.get("diagramOpacity"), 100);
	});

	const handleSetBasemap = useCallback((nextBasemap: string) => {
		setBasemapUrlOrId(nextBasemap);
		if (nextBasemap === ESRI_WORLD_IMAGERY_ID) {
			setDiagramOpacity((prev) => (prev === 100 ? 55 : prev));
		}
	}, []);

	const [routeString, setRouteString] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		return params.get("route") || "";
	});

	const [showTooltip, setShowTooltip] = useState(() => {
		const params = new URLSearchParams(window.location.search);
		return params.get("tooltip") !== "false";
	});

	const [flightPlan, setFlightPlan] = useState<FlightPlan | null>(null);
	// eslint-disable-next-line @typescript-eslint/no-explicit-any
	const [selectedFeatures, setSelectedFeatures] = useState<{
		lngLat: [number, number];
		features: any[];
	} | null>(null);
	const [index, setIndex] = useState<SearchIndex | null>(null);
	const [indexLoading, setIndexLoading] = useState(false);
	const [cycle, setCycle] = useState<string | null>(null);
	const indexLoadedRef = useRef(false);
	const indexPromiseRef = useRef<Promise<void> | null>(null);
	const hasInitialRouteRef = useRef(Boolean(routeString.trim()));

	useEffect(() => {
		fetch("metadata.json")
			.then((res) => res.json())
			.then((data) => setCycle(data.cycle))
			.catch((err) => console.error("Failed to load metadata", err));
	}, []);

	const ensureIndex = useCallback(() => {
		if (indexLoadedRef.current || indexPromiseRef.current) return;

		setIndexLoading(true);
		const promise = fetch("search_index.json.gz")
			.then(async (res) => {
				if (!res.ok) {
					throw new Error(`Failed to load search index: ${res.status}`);
				}
				const buffer = await res.arrayBuffer();
				const bytes = new Uint8Array(buffer);
				const isGzip =
					bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
				if (!isGzip) {
					return JSON.parse(new TextDecoder().decode(bytes)) as SearchIndex;
				}
				const body = new Response(buffer).body;
				if (!body) {
					throw new Error("Search index response body is empty");
				}
				const decompressedStream = body.pipeThrough(
					new DecompressionStream("gzip"),
				);
				return (await new Response(decompressedStream).json()) as SearchIndex;
			})
			.then((data: SearchIndex) => {
				indexLoadedRef.current = true;
				setIndex(data);
			})
			.catch((err) => {
				console.error("Failed to load search index", err);
			})
			.finally(() => {
				indexPromiseRef.current = null;
				setIndexLoading(false);
			});

		indexPromiseRef.current = promise;
	}, []);

	useEffect(() => {
		if (hasInitialRouteRef.current) {
			ensureIndex();
		}
	}, [ensureIndex]);

	const [aeronauticalLayers, setAeronauticalLayers] =
		useState<AeronauticalLayerState>(() => {
			const params = new URLSearchParams(window.location.search);
			const layersParam = params.get("layers");
			const densityParam = params.get("density");
			const wptUsageParam = params.get("wptUsage");

			const initialState: AeronauticalLayerState = {
				...defaultAeronauticalState,
			};

			if (densityParam) {
				const density = parseInt(densityParam, 10);
				if (!Number.isNaN(density)) {
					initialState.declutterLevel = density;
				}
			}

			initialState.waypointUsage = parseWaypointUsage(wptUsageParam);

			if (!layersParam) return initialState;

			const booleanKeys = (
				Object.keys(initialState) as Array<keyof AeronauticalLayerState>
			).filter(
				(k): k is AeronauticalBooleanKey =>
					typeof initialState[k] === "boolean",
			);

			if (layersParam === "none") {
				const nextState = { ...initialState };
				for (const key of booleanKeys) {
					nextState[key] = false;
				}
				return nextState;
			}

			const enabledLayers = new Set(layersParam.split(","));
			const nextState = { ...initialState };
			for (const key of booleanKeys) {
				nextState[key] = enabledLayers.has(key);
			}
			return nextState;
		});

	useEffect(() => {
		const params = new URLSearchParams(window.location.search);
		let changed = false;

		if (basemapUrlOrId !== DEFAULT_BASEMAP_URL) {
			if (params.get("basemap") !== basemapUrlOrId) {
				params.set("basemap", basemapUrlOrId);
				changed = true;
			}
		} else if (params.has("basemap")) {
			params.delete("basemap");
			changed = true;
		}

		if (showTerrain) {
			if (params.get("terrain") !== "true") {
				params.set("terrain", "true");
				changed = true;
			}
		} else if (params.has("terrain")) {
			params.delete("terrain");
			changed = true;
		}

		if (basemapBrightness !== 100) {
			if (params.get("brightness") !== basemapBrightness.toString()) {
				params.set("brightness", basemapBrightness.toString());
				changed = true;
			}
		} else if (params.has("brightness")) {
			params.delete("brightness");
			changed = true;
		}

		if (diagramOpacity !== 100) {
			if (params.get("diagramOpacity") !== diagramOpacity.toString()) {
				params.set("diagramOpacity", diagramOpacity.toString());
				changed = true;
			}
		} else if (params.has("diagramOpacity")) {
			params.delete("diagramOpacity");
			changed = true;
		}

		if (routeString) {
			if (params.get("route") !== routeString) {
				params.set("route", routeString);
				changed = true;
			}
		} else if (params.has("route")) {
			params.delete("route");
			changed = true;
		}

		const isLayersDefault = Object.entries(aeronauticalLayers).every(
			([key, val]) => {
				if (key === "declutterLevel" || key === "waypointUsage") return true; // Handled separately
				return (
					defaultAeronauticalState[key as keyof AeronauticalLayerState] === val
				);
			},
		);

		if (!isLayersDefault) {
			const enabledLayers = Object.entries(aeronauticalLayers)
				.filter(([, value]) => typeof value === "boolean" && value === true)
				.map(([key]) => key);

			const layersString =
				enabledLayers.length === 0 ? "none" : enabledLayers.join(",");
			if (params.get("layers") !== layersString) {
				params.set("layers", layersString);
				changed = true;
			}
		} else if (params.has("layers")) {
			params.delete("layers");
			changed = true;
		}

		if (aeronauticalLayers.declutterLevel !== 0) {
			if (
				params.get("density") !== aeronauticalLayers.declutterLevel.toString()
			) {
				params.set("density", aeronauticalLayers.declutterLevel.toString());
				changed = true;
			}
		} else if (params.has("density")) {
			params.delete("density");
			changed = true;
		}

		if (aeronauticalLayers.waypointUsage !== "all") {
			if (params.get("wptUsage") !== aeronauticalLayers.waypointUsage) {
				params.set("wptUsage", aeronauticalLayers.waypointUsage);
				changed = true;
			}
		} else if (params.has("wptUsage")) {
			params.delete("wptUsage");
			changed = true;
		}

		if (routeString) {
			if (params.get("route") !== routeString) {
				params.set("route", routeString);
				changed = true;
			}
		} else if (params.has("route")) {
			params.delete("route");
			changed = true;
		}

		if (!showTooltip) {
			if (params.get("tooltip") !== "false") {
				params.set("tooltip", "false");
				changed = true;
			}
		} else if (params.has("tooltip")) {
			params.delete("tooltip");
			changed = true;
		}

		if (changed) {
			const newSearch = params.toString();
			const newUrl = newSearch
				? `?${newSearch}${window.location.hash}`
				: window.location.pathname + window.location.hash;
			window.history.replaceState(null, "", newUrl);
		}
	}, [
		basemapUrlOrId,
		showTerrain,
		aeronauticalLayers,
		basemapBrightness,
		diagramOpacity,
		routeString,
		showTooltip,
	]);

	return (
		<Theme accentColor={accentColor} grayColor={grayColor} radius="medium">
			<div className="app-container">
				<SettingsPanel
					basemap={basemapUrlOrId}
					setBasemap={handleSetBasemap}
					showTerrain={showTerrain}
					setShowTerrain={setShowTerrain}
					aeronauticalLayers={aeronauticalLayers}
					setAeronauticalLayers={setAeronauticalLayers}
					basemapBrightness={basemapBrightness}
					setBasemapBrightness={setBasemapBrightness}
					diagramOpacity={diagramOpacity}
					setDiagramOpacity={setDiagramOpacity}
					onClearSelection={() => setSelectedFeatures(null)}
				/>
				<AeroMap
					basemapUrlOrId={basemapUrlOrId}
					showTerrain={showTerrain}
					aeronauticalLayers={aeronauticalLayers}
					basemapBrightness={basemapBrightness}
					diagramOpacity={diagramOpacity}
					flightPlan={flightPlan}
					selectedFeatures={selectedFeatures}
					onSelectFeatures={setSelectedFeatures}
					showTooltip={showTooltip}
					cycle={cycle}
				/>
				<FlightPlanPanel
					onFlightPlanChange={setFlightPlan}
					routeString={routeString}
					onRouteStringChange={setRouteString}
					index={index}
					loading={indexLoading}
					onRequestIndex={ensureIndex}
					showTooltip={showTooltip}
					setShowTooltip={setShowTooltip}
				/>
				<MobileBottomSheet
					selectedFeatures={
						aeronauticalLayers.showAll ? selectedFeatures : null
					}
					onCloseFeatures={() => setSelectedFeatures(null)}
					onFlightPlanChange={setFlightPlan}
					routeString={routeString}
					onRouteStringChange={setRouteString}
					index={index}
					loading={indexLoading}
					onRequestIndex={ensureIndex}
				/>
			</div>
		</Theme>
	);
}

export default App;
