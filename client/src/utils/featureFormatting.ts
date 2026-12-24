export type FeatureBadgeTone =
	| "amber"
	| "blue"
	| "crimson"
	| "cyan"
	| "gray"
	| "green"
	| "indigo";

export interface FeatureBadge {
	label: string;
	tone: FeatureBadgeTone;
	solid?: boolean;
}

export interface FeatureEntry {
	key: string;
	label: string;
	value?: string;
	lines?: string[];
	multilineBlock?: boolean;
}

export interface FormattedFeature {
	title: string;
	badges: FeatureBadge[];
	entries: FeatureEntry[];
}

export interface InspectableFeature {
	sourceLayer?: string;
	layer?: { id?: string };
	properties?: Record<string, unknown> | null;
}

const LAYER_TITLES: Record<string, string> = {
	airports: "Airport",
	runways: "Runway",
	runway_labels: "Runway End",
	surface_pavement: "Paved Surface",
	taxiway_centerlines: "Taxiway Centerline",
	stopways: "Stopway",
	hold_shorts: "Hold Short",
	gates: "Gate / Stand",
	jetbridges: "Jetbridge",
	helipads: "Helipad",
	windsocks: "Windsock",
	atc_towers: "ATC Tower",
	hotspots: "Hot Spot",
};

const BEACON_DESCRIPTIONS: Record<string, string> = {
	WG: "WG (White / Green — Civil)",
	WY: "WY (White / Yellow — Water)",
	WGY: "WGY (White / Green / Yellow — Heliport)",
	SWG: "SWG (Split White / Green — Military)",
	W: "W (White)",
	Y: "Y (Yellow)",
	G: "G (Green)",
};

const OPER_STATUS_LABELS: Record<string, string> = {
	"2": "Open",
	"5": "Unknown / Other",
	"7": "Closed",
};

const RWY_OPER_STATUS_LABELS: Record<string, string> = {
	"1": "Closed",
	"2": "Open",
	"4": "Restricted",
	"5": "Unknown / Other",
	"7": "Closed",
};

const STOPWAY_TYPE_LABELS: Record<string, string> = {
	"01": "Blastpad / Stopway",
	"02": "EMAS / Chevron",
};

const FIELD_LABELS: Record<string, string> = {
	airport_id: "Airport",
	runway_id: "Runway",
	runway_end: "Runway End",
	label: "End",
	icao_id: "ICAO",
	faa_id: "FAA LID",
	elevation: "Elevation",
	longest_runway: "Longest Runway",
	mag_var_deg: "Mag Var",
	beacon_color: "Beacon",
	tower_type: "Tower",
	has_tower: "Tower",
	far_139: "FAR 139",
	length: "Length",
	width: "Width",
	width_m: "Width",
	surface_code: "Surface",
	surface: "Surface",
	rwy_oper: "Status",
	apron_oper: "Status",
	twy_oper: "Status",
	stp_type: "Type",
	bearing: "True Bearing",
	bearing_true: "True Bearing",
	bearing_mag: "Mag Bearing",
	bearing_1: "Bearing 1",
	bearing_2: "Bearing 2",
	tdze_ft: "TDZE",
	displaced_thr_ft: "Displaced Threshold",
	agl_ft: "Height (AGL)",
	amsl_ft: "Elevation (AMSL)",
	oas_number: "DOF OAS",
	heading: "Heading",
	heading_source: "Heading Source",
	facing_deg: "Facing",
	taxiway: "Taxiway",
	designator: "Designator",
	gate_ref: "Gate",
	ref: "Ref",
	hot_id: "Hot Spot",
	description: "Caution",
	source: "Source",
};

const DIAGRAM_LAYERS = new Set([
	"runways",
	"runway_labels",
	"surface_pavement",
	"taxiway_centerlines",
	"stopways",
	"hold_shorts",
	"gates",
	"jetbridges",
	"helipads",
	"windsocks",
	"atc_towers",
	"hotspots",
]);

function isRecord(val: unknown): val is Record<string, unknown> {
	return typeof val === "object" && val !== null && !Array.isArray(val);
}

function parseJsonArray(value: unknown): unknown[] | null {
	if (Array.isArray(value)) return value;
	if (typeof value !== "string") return null;
	const trimmed = value.trim();
	if (!trimmed.startsWith("[")) return null;
	const parsed: unknown = JSON.parse(trimmed);
	return Array.isArray(parsed) ? parsed : null;
}

export function parseFiniteNumber(value: unknown): number | null {
	if (typeof value === "number") {
		return Number.isFinite(value) ? value : null;
	}
	if (typeof value === "string") {
		const trimmed = value.trim();
		if (trimmed === "") return null;
		const num = Number(trimmed);
		return Number.isFinite(num) ? num : null;
	}
	return null;
}

function parseBoolean(value: unknown): boolean | null {
	if (typeof value === "boolean") return value;
	if (typeof value === "string") {
		const lower = value.trim().toLowerCase();
		if (lower === "true") return true;
		if (lower === "false") return false;
	}
	return null;
}

function nonEmptyString(value: unknown): string | null {
	if (typeof value !== "string") return null;
	const trimmed = value.trim();
	return trimmed.length > 0 ? trimmed : null;
}

function isNoneCode(value: string): boolean {
	return value.toUpperCase() === "NONE";
}

export function normalizeBearingDeg(
	value: unknown,
	decimals = 1,
): number | null {
	const num = parseFiniteNumber(value);
	if (num === null) return null;
	const factor = 10 ** decimals;
	const wrapped = ((num % 360) + 360) % 360;
	const rounded = Math.round(wrapped * factor) / factor;
	return rounded >= 360 ? 0 : rounded;
}

export function formatBearingDeg(
	value: unknown,
	suffix: "T" | "M" | "" = "T",
	decimals = 1,
): string | null {
	const deg = normalizeBearingDeg(value, decimals);
	if (deg === null) return null;
	const fixed = deg.toFixed(decimals);
	const [intPart, decPart] = fixed.split(".");
	const paddedInt = intPart.padStart(3, "0");
	const showDec = decPart !== undefined && Number(decPart) !== 0;
	const degText = showDec ? `${paddedInt}.${decPart}` : paddedInt;
	return `${degText}°${suffix}`;
}

export function formatMagVarDeg(value: unknown): string | null {
	const num = parseFiniteNumber(value);
	if (num === null) return null;
	const rounded = Math.round(num * 10) / 10;
	if (rounded === 0) return "0.0°";
	const hemi = rounded > 0 ? "E" : "W";
	return `${Math.abs(rounded).toFixed(1)}° ${hemi}`;
}

function formatFeet(value: unknown, suffix = "ft"): string | null {
	const num = parseFiniteNumber(value);
	if (num === null) return null;
	const rounded = Math.round(num * 10) / 10;
	const formatted = Number.isInteger(rounded)
		? rounded.toLocaleString("en-US")
		: rounded.toLocaleString("en-US", {
				minimumFractionDigits: 1,
				maximumFractionDigits: 1,
			});
	return `${formatted} ${suffix}`;
}

function formatFrequencyLines(value: unknown): string[] | null {
	try {
		const parsed = parseJsonArray(value);
		if (!parsed) return null;
		const lines: string[] = [];
		for (const item of parsed) {
			if (!isRecord(item)) return null;
			const use = typeof item.use === "string" ? item.use.trim() : "";
			const freq =
				typeof item.freq === "number"
					? Number.isInteger(item.freq)
						? item.freq.toFixed(1)
						: String(item.freq)
					: typeof item.freq === "string"
						? item.freq.trim()
						: "";
			if (!use && !freq) return null;

			const base = use && freq ? `${use}: ${freq}` : use || freq;
			const flags: string[] = [];
			if (item.receive_only === true) flags.push("R");
			if (item.on_request === true) flags.push("on request");
			const flagText = flags.length > 0 ? ` (${flags.join(", ")})` : "";

			const sector = typeof item.sector === "string" ? item.sector.trim() : "";
			const remark = typeof item.remark === "string" ? item.remark.trim() : "";
			const extra = [sector, remark].filter(Boolean);
			const extraText = extra.length > 0 ? ` — ${extra.join(" · ")}` : "";

			lines.push(`${base}${flagText}${extraText}`);
		}
		return lines;
	} catch {
		return null;
	}
}

function formatRemarkLines(value: unknown): string[] | null {
	try {
		const parsed = parseJsonArray(value);
		if (!parsed) return null;
		const lines: string[] = [];
		for (const item of parsed) {
			if (typeof item !== "string") return null;
			const trimmed = item.trim();
			if (trimmed) lines.push(trimmed);
		}
		return lines;
	} catch {
		return null;
	}
}

function formatCheckpointLines(value: unknown): string[] | null {
	try {
		const parsed = parseJsonArray(value);
		if (!parsed) return null;
		const lines: string[] = [];
		for (const item of parsed) {
			if (!isRecord(item)) return null;
			const cpType = typeof item.type === "string" ? item.type.trim() : "";
			const bearing =
				typeof item.bearing === "number" || typeof item.bearing === "string"
					? String(item.bearing).trim()
					: "";
			const desc =
				typeof item.description === "string" ? item.description.trim() : "";
			if (!cpType && !bearing && !desc) return null;

			const prefixParts: string[] = [];
			if (bearing) prefixParts.push(`${bearing}°`);
			if (cpType) prefixParts.push(cpType);

			const metaParts: string[] = [];
			const airportId =
				typeof item.airport_id === "string" ? item.airport_id.trim() : "";
			if (airportId) metaParts.push(airportId);
			const altNum = parseFiniteNumber(item.altitude_ft);
			if (altNum !== null && altNum > 0) {
				metaParts.push(`${item.altitude_ft} ft`);
			}

			const prefix =
				prefixParts.join(" ") +
				(metaParts.length > 0 ? ` (${metaParts.join(", ")})` : "");
			const line = prefix && desc ? `${prefix}: ${desc}` : prefix || desc;
			if (line) lines.push(line);
		}
		return lines;
	} catch {
		return null;
	}
}

function formatStructuredProperty(
	key: string,
	value: unknown,
): string[] | null {
	if (key === "frequencies") return formatFrequencyLines(value);
	if (key === "remarks") return formatRemarkLines(value);
	if (key === "checkpoints") return formatCheckpointLines(value);
	return null;
}

function extractFeatureBadges(
	sourceLayer: string,
	props: Record<string, unknown>,
): FeatureBadge[] {
	const badges: FeatureBadge[] = [];

	if (sourceLayer === "airports") {
		const hasTower = parseBoolean(props.has_tower);
		const towerType = nonEmptyString(props.tower_type);
		if (hasTower === true) {
			badges.push({ label: towerType ?? "ATCT", tone: "cyan" });
		} else if (hasTower === false) {
			badges.push({ label: "Non-Towered", tone: "gray" });
		}

		const beacon = nonEmptyString(props.beacon_color);
		if (beacon) {
			badges.push({ label: `Beacon ${beacon.toUpperCase()}`, tone: "amber" });
		}

		const far139 = nonEmptyString(props.far_139);
		if (far139) {
			badges.push({ label: `FAR 139 ${far139}`, tone: "indigo" });
		}
	}

	if (sourceLayer === "runways" || sourceLayer === "runway_labels") {
		const edgeLights = nonEmptyString(props.edge_lights);
		if (edgeLights && !isNoneCode(edgeLights)) {
			badges.push({ label: edgeLights.toUpperCase(), tone: "amber" });
		}

		const alsType = nonEmptyString(props.als_type);
		if (alsType && !isNoneCode(alsType)) {
			badges.push({ label: alsType.toUpperCase(), tone: "cyan" });
		}

		if (parseBoolean(props.has_rabbit) === true) {
			badges.push({ label: "SFL / Rabbit", tone: "amber" });
		}

		const vgsi = nonEmptyString(props.vgsi);
		if (vgsi && !isNoneCode(vgsi)) {
			const vgsiAngle = parseFiniteNumber(props.vgsi_angle);
			const label =
				vgsiAngle !== null && vgsiAngle > 0
					? `${vgsi.toUpperCase()} ${vgsiAngle.toFixed(1)}°`
					: vgsi.toUpperCase();
			badges.push({ label, tone: "green" });
		}

		if (parseBoolean(props.reil) === true) {
			badges.push({ label: "REIL", tone: "amber" });
		}

		if (parseBoolean(props.centerline_lights) === true) {
			badges.push({ label: "CL Lights", tone: "cyan" });
		}

		if (parseBoolean(props.tdz_lights) === true) {
			badges.push({ label: "TDZ Lights", tone: "cyan" });
		}

		const ilsType = nonEmptyString(props.ils_type);
		if (ilsType && !isNoneCode(ilsType)) {
			badges.push({ label: ilsType.toUpperCase(), tone: "indigo" });
		} else if (sourceLayer === "runways") {
			for (const prefix of ["end1", "end2"] as const) {
				const endHasIls = parseBoolean(props[`${prefix}_has_ils`]) === true;
				const endIlsType = nonEmptyString(props[`${prefix}_ils_type`]);
				const endLabel = nonEmptyString(props[`${prefix}_label`]);
				if (endHasIls || (endIlsType && !isNoneCode(endIlsType))) {
					const typeText =
						endIlsType && !isNoneCode(endIlsType)
							? endIlsType.toUpperCase()
							: "ILS";
					badges.push({
						label: endLabel ? `${typeText} ${endLabel}` : typeText,
						tone: "indigo",
					});
				}
			}
		}

		const marking = nonEmptyString(props.marking_type);
		if (marking && !isNoneCode(marking)) {
			badges.push({ label: marking.toUpperCase(), tone: "gray" });
		}
	}

	if (sourceLayer === "hotspots") {
		const hotId = nonEmptyString(props.hot_id);
		if (hotId) {
			badges.push({ label: hotId, tone: "amber", solid: true });
		}
	}

	if (sourceLayer === "atc_towers") {
		const towerType = nonEmptyString(props.tower_type);
		if (towerType) {
			badges.push({ label: towerType, tone: "cyan" });
		}
	}

	if (sourceLayer === "gates") {
		const kind = nonEmptyString(props.kind);
		if (kind === "stand") {
			badges.push({ label: "Stand", tone: "blue" });
		} else if (kind === "terminal_gate") {
			badges.push({ label: "Terminal Gate", tone: "blue" });
		}
	}

	if (sourceLayer === "hold_shorts") {
		const kind = nonEmptyString(props.kind);
		if (kind === "ils_critical") {
			badges.push({ label: "ILS Critical", tone: "crimson", solid: true });
		} else if (kind === "runway") {
			badges.push({ label: "Runway Hold Short", tone: "amber" });
		}
	}

	if (sourceLayer === "windsocks") {
		const lit = parseBoolean(props.lit);
		if (lit === true) {
			badges.push({ label: "Lit", tone: "amber" });
		} else if (lit === false) {
			badges.push({ label: "Unlit", tone: "gray" });
		}
	}

	if (sourceLayer === "helipads") {
		if (parseBoolean(props.lit) === true) {
			badges.push({ label: "Lit", tone: "amber" });
		}
	}

	if (
		sourceLayer === "surface_pavement" &&
		(String(props.apron_oper ?? "") === "7" ||
			String(props.twy_oper ?? "") === "7")
	) {
		badges.push({ label: "Closed", tone: "crimson" });
	}

	return badges;
}

function formatRunwayEndSummary(
	props: Record<string, unknown>,
	prefix: "end1" | "end2",
): FeatureEntry | null {
	const endLabel = nonEmptyString(props[`${prefix}_label`]);
	const bearingKey = prefix === "end1" ? "bearing_1" : "bearing_2";
	const bearingText = formatBearingDeg(props[bearingKey], "T");
	const hasIls = parseBoolean(props[`${prefix}_has_ils`]) === true;
	const ilsType = nonEmptyString(props[`${prefix}_ils_type`]);
	const dispFt = parseFiniteNumber(props[`${prefix}_displaced_thr_ft`]);

	if (
		!endLabel &&
		!bearingText &&
		!hasIls &&
		!ilsType &&
		(dispFt === null || dispFt <= 0)
	) {
		return null;
	}

	const parts: string[] = [];
	if (bearingText) parts.push(bearingText);
	if (ilsType && !isNoneCode(ilsType)) {
		parts.push(ilsType.toUpperCase());
	} else if (hasIls) {
		parts.push("ILS");
	}
	if (dispFt !== null && dispFt > 0) {
		parts.push(`${formatFeet(dispFt, "ft")} disp. thr`);
	}
	if (parts.length === 0) return null;

	return {
		key: `${prefix}_summary`,
		label: endLabel ? `Rwy ${endLabel}` : prefix === "end1" ? "End 1" : "End 2",
		value: parts.join(" · "),
	};
}

export function formatFeatureForInspector(
	feature: InspectableFeature,
): FormattedFeature {
	const rawLayer = feature.sourceLayer || feature.layer?.id || "";
	const props = feature.properties ?? {};
	let title = LAYER_TITLES[rawLayer] ?? (rawLayer || "Feature");
	if (rawLayer === "surface_pavement") {
		const kind = nonEmptyString(props.kind);
		if (kind === "apron") {
			title = "Apron";
		} else if (kind === "taxiway") {
			title = "Taxiway";
		} else {
			title = "Paved Surface";
		}
	}
	const badges = extractFeatureBadges(rawLayer, props);
	const isAirportOrDiagram =
		rawLayer === "airports" || DIAGRAM_LAYERS.has(rawLayer);

	const entries: FeatureEntry[] = [];
	const hasBearingTrue =
		rawLayer === "runway_labels" &&
		parseFiniteNumber(props.bearing_true) !== null;
	const hasTowerType = nonEmptyString(props.tower_type) !== null;
	const hasSurfaceCode =
		rawLayer === "runways" && nonEmptyString(props.surface_code) !== null;
	const hasRunwayEndDetails =
		rawLayer === "runways" &&
		(nonEmptyString(props.end1_label) !== null ||
			nonEmptyString(props.end2_label) !== null);
	let runwayEndsEmitted = false;
	const lahsoRwy = nonEmptyString(props.lahso_rwy);
	const lahsoAld = parseFiniteNumber(props.lahso_ald_ft);
	let lahsoEmitted = false;

	for (const [key, value] of Object.entries(props)) {
		if (
			key === "source_id" ||
			key === "geometry" ||
			(isAirportOrDiagram && key === "rank") ||
			value === "" ||
			value === null ||
			value === undefined ||
			(key === "mca" && Number(value) === 0)
		) {
			continue;
		}

		// Suppress properties already summarized in badges or redundant coordinates
		if (rawLayer === "runways" || rawLayer === "runway_labels") {
			if (
				key === "edge_lights" ||
				key === "als_type" ||
				key === "has_rabbit" ||
				key === "vgsi" ||
				key === "vgsi_angle" ||
				key === "reil" ||
				key === "centerline_lights" ||
				key === "tdz_lights" ||
				key === "ils_type" ||
				key === "marking_type"
			) {
				continue;
			}
		}

		if (rawLayer === "runway_labels") {
			if (
				key === "type" ||
				key === "thr_lat" ||
				key === "thr_lon" ||
				key === "lahso_lat" ||
				key === "lahso_lon" ||
				(key === "bearing" && hasBearingTrue)
			) {
				continue;
			}
			if (key === "displaced_thr_ft") {
				const dthr = parseFiniteNumber(value);
				if (dthr === null || dthr <= 0) continue;
			}
			if (key === "lahso_rwy" || key === "lahso_ald_ft") {
				if (
					!lahsoEmitted &&
					(lahsoRwy || (lahsoAld !== null && lahsoAld > 0))
				) {
					lahsoEmitted = true;
					const parts: string[] = [];
					if (lahsoRwy) parts.push(`Rwy ${lahsoRwy}`);
					if (lahsoAld !== null && lahsoAld > 0) {
						parts.push(`${formatFeet(lahsoAld, "ft ALD")}`);
					}
					entries.push({
						key: "lahso",
						label: "LAHSO",
						value: parts.join(" · "),
					});
				}
				continue;
			}
		}

		if (rawLayer === "runways") {
			if (key === "surface_type" && hasSurfaceCode) {
				continue;
			}
			if (
				hasRunwayEndDetails &&
				(key === "bearing_1" ||
					key === "bearing_2" ||
					key.startsWith("end1_") ||
					key.startsWith("end2_"))
			) {
				if (!runwayEndsEmitted) {
					runwayEndsEmitted = true;
					const end1Entry = formatRunwayEndSummary(props, "end1");
					const end2Entry = formatRunwayEndSummary(props, "end2");
					if (end1Entry) entries.push(end1Entry);
					if (end2Entry) entries.push(end2Entry);
				}
				continue;
			}
		}

		if (rawLayer === "airports") {
			if (key === "has_tower" && hasTowerType) continue;
			if (key === "far_139") continue;
		}

		if (rawLayer === "hotspots" && key === "hot_id") {
			continue;
		}

		if (
			(rawLayer === "atc_towers" && key === "tower_type") ||
			(rawLayer === "surface_pavement" && key === "kind") ||
			(rawLayer === "gates" && key === "kind") ||
			(rawLayer === "hold_shorts" && key === "kind") ||
			(rawLayer === "windsocks" && key === "lit") ||
			(rawLayer === "helipads" && key === "lit")
		) {
			continue;
		}

		const structuredLines = formatStructuredProperty(key, value);
		if (structuredLines !== null) {
			if (structuredLines.length === 0) continue;
			entries.push({
				key,
				label: key,
				lines: structuredLines,
			});
			continue;
		}

		const label = isAirportOrDiagram ? (FIELD_LABELS[key] ?? key) : key;

		if (rawLayer === "hotspots" && key === "description") {
			const text = nonEmptyString(value);
			if (text) {
				entries.push({
					key,
					label,
					lines: [text],
					multilineBlock: true,
				});
			}
			continue;
		}

		let formattedValue: string | null = null;

		if (key === "elevation" || key === "tdze_ft") {
			formattedValue = formatFeet(value, "ft MSL");
		} else if (
			key === "length" ||
			key === "width" ||
			key === "longest_runway" ||
			key === "displaced_thr_ft"
		) {
			formattedValue = formatFeet(value, "ft");
		} else if (key === "agl_ft") {
			formattedValue = formatFeet(value, "ft AGL");
		} else if (key === "amsl_ft") {
			formattedValue = formatFeet(value, "ft MSL");
		} else if (key === "width_m") {
			const m = parseFiniteNumber(value);
			formattedValue = m !== null ? `${m} m` : null;
		} else if (
			key === "bearing" ||
			key === "bearing_true" ||
			key === "bearing_1" ||
			key === "bearing_2" ||
			key === "heading" ||
			key === "facing_deg"
		) {
			formattedValue = formatBearingDeg(value, "T");
		} else if (key === "bearing_mag") {
			formattedValue = formatBearingDeg(value, "M");
		} else if (key === "mag_var_deg") {
			formattedValue = formatMagVarDeg(value);
		} else if (key === "beacon_color") {
			const code = nonEmptyString(value)?.toUpperCase();
			formattedValue = code ? (BEACON_DESCRIPTIONS[code] ?? code) : null;
		} else if (key === "has_tower") {
			const boolVal = parseBoolean(value);
			formattedValue = boolVal === null ? null : boolVal ? "Yes" : "No";
		} else if (key === "rwy_oper") {
			const code = String(value).trim();
			formattedValue = RWY_OPER_STATUS_LABELS[code] ?? code;
		} else if (key === "apron_oper" || key === "twy_oper") {
			const code = String(value).trim();
			formattedValue = OPER_STATUS_LABELS[code] ?? code;
		} else if (key === "stp_type") {
			const code = String(value).trim();
			formattedValue = STOPWAY_TYPE_LABELS[code] ?? code;
		}

		entries.push({
			key,
			label,
			value: formattedValue ?? String(value),
		});
	}

	return { title, badges, entries };
}
