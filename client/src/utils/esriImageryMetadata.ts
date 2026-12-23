export interface EsriImageryFeatureAttributes {
	SRC_DATE?: number | string | null;
	SRC_RES?: number | null;
	SRC_ACC?: number | null;
	NICE_DESC?: string | null;
	MinMapLevel?: number | null;
	MaxMapLevel?: number | null;
	DrawOrder?: number | null;
}

export interface EsriImageryFeature {
	attributes?: EsriImageryFeatureAttributes | null;
}

interface EsriImageryQueryResponse {
	features?: EsriImageryFeature[];
}

export function buildEsriImageryQueryUrl(lon: number, lat: number): string {
	return `https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/0/query?geometry=${lon},${lat}&geometryType=esriGeometryPoint&inSR=4326&spatialRel=esriSpatialRelIntersects&outFields=SRC_DATE,SRC_RES,SRC_ACC,NICE_DESC,MinMapLevel,MaxMapLevel,DrawOrder&returnGeometry=false&f=json`;
}

export function selectBestEsriFeature(
	features: readonly EsriImageryFeature[],
	zoom: number,
): EsriImageryFeatureAttributes | null {
	const attrsList = features
		.map((f) => f.attributes)
		.filter((a): a is EsriImageryFeatureAttributes => Boolean(a));
	if (attrsList.length === 0) return null;

	const zRound = Math.round(zoom);
	const matchingLevel = attrsList.filter((attrs) => {
		const minLevel =
			typeof attrs.MinMapLevel === "number" ? attrs.MinMapLevel : -Infinity;
		const maxLevel =
			typeof attrs.MaxMapLevel === "number" ? attrs.MaxMapLevel : Infinity;
		return minLevel <= zRound && maxLevel >= zRound;
	});

	const candidates = matchingLevel.length > 0 ? matchingLevel : attrsList;
	let best = candidates[0];
	for (let i = 1; i < candidates.length; i++) {
		const current = candidates[i];
		const bestOrder =
			typeof best.DrawOrder === "number" ? best.DrawOrder : -Infinity;
		const currentOrder =
			typeof current.DrawOrder === "number" ? current.DrawOrder : -Infinity;
		if (currentOrder > bestOrder) {
			best = current;
			continue;
		}
		if (currentOrder === bestOrder) {
			const bestRes =
				typeof best.SRC_RES === "number" && Number.isFinite(best.SRC_RES)
					? best.SRC_RES
					: Infinity;
			const currentRes =
				typeof current.SRC_RES === "number" && Number.isFinite(current.SRC_RES)
					? current.SRC_RES
					: Infinity;
			if (currentRes < bestRes) {
				best = current;
			}
		}
	}

	return best;
}

export function formatEsriImageryDate(
	rawDate: number | string | null | undefined,
): string | null {
	if (rawDate === null || rawDate === undefined) return null;
	const str = String(rawDate).trim();
	const match = /^(\d{4})(\d{2})(\d{2})$/.exec(str);
	if (!match) return null;
	return `${match[1]}-${match[2]}-${match[3]}`;
}

export function formatEsriImageryReadout(
	attrs: EsriImageryFeatureAttributes | null,
): string | null {
	if (!attrs) return null;

	const parts: string[] = [];
	const date = formatEsriImageryDate(attrs.SRC_DATE);
	if (date) parts.push(date);

	if (
		typeof attrs.SRC_RES === "number" &&
		Number.isFinite(attrs.SRC_RES) &&
		attrs.SRC_RES > 0
	) {
		const resText =
			attrs.SRC_RES < 1
				? attrs.SRC_RES.toFixed(2)
				: attrs.SRC_RES < 10
					? attrs.SRC_RES.toFixed(1)
					: String(Math.round(attrs.SRC_RES));
		parts.push(`${resText} m/px`);
	}

	if (
		typeof attrs.SRC_ACC === "number" &&
		Number.isFinite(attrs.SRC_ACC) &&
		attrs.SRC_ACC > 0
	) {
		parts.push(`±${attrs.SRC_ACC.toFixed(1)} m acc`);
	}

	const desc =
		typeof attrs.NICE_DESC === "string" ? attrs.NICE_DESC.trim() : "";
	if (desc) parts.push(desc);

	if (parts.length === 0) return null;
	return `Imagery: ${parts.join(" · ")}`;
}

export async function fetchEsriImageryMetadata(
	lon: number,
	lat: number,
	zoom: number,
	signal?: AbortSignal,
): Promise<string | null> {
	try {
		const res = await fetch(buildEsriImageryQueryUrl(lon, lat), { signal });
		if (!res.ok) return null;
		const data = (await res.json()) as EsriImageryQueryResponse;
		if (!Array.isArray(data?.features)) return null;
		const best = selectBestEsriFeature(data.features, zoom);
		return formatEsriImageryReadout(best);
	} catch {
		return null;
	}
}
