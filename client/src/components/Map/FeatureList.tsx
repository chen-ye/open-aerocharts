import { Box, Flex, Separator, Text } from "@radix-ui/themes";
import React from "react";
import { grayColor } from "../../App.tsx";

interface FeatureListProps {
	// eslint-disable-next-line @typescript-eslint/no-explicit-any
	features: any[];
	limit?: number;
	separatorMargin?: string;
	titleBottomMargin?: string;
}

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
			if (
				(typeof item.altitude_ft === "number" ||
					typeof item.altitude_ft === "string") &&
				String(item.altitude_ft).trim() !== "" &&
				Number(item.altitude_ft) > 0
			) {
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

export const FeatureList: React.FC<FeatureListProps> = ({
	features,
	limit,
	separatorMargin,
	titleBottomMargin = "2",
}) => {
	const displayFeatures = limit ? features.slice(0, limit) : features;
	return (
		<>
			{displayFeatures.map((f, i) => (
				<React.Fragment key={i}>
					<Box>
						<Text
							as="div"
							weight="bold"
							size="1"
							color={grayColor}
							mb={titleBottomMargin}
							style={{ textTransform: "uppercase" }}
						>
							{f.sourceLayer || f.layer?.id}
						</Text>
						{Object.entries(f.properties || {}).map(([key, value]) => {
							if (
								key === "source_id" ||
								key === "geometry" ||
								value === "" ||
								value === null ||
								value === undefined ||
								(key === "mca" && Number(value) === 0)
							) {
								return null;
							}

							const structuredLines = formatStructuredProperty(key, value);
							if (structuredLines !== null) {
								if (structuredLines.length === 0) return null;
								return (
									<Box
										key={key}
										style={{ lineHeight: "1.3", paddingBottom: "4px" }}
									>
										<Text size="1" color={grayColor} as="div">
											{key}:
										</Text>
										<Flex direction="column" gap="1" pl="2" pt="1">
											{structuredLines.map((line, idx) => (
												<Text
													key={idx}
													size="1"
													weight="medium"
													as="div"
													style={{ wordBreak: "break-word" }}
												>
													{line}
												</Text>
											))}
										</Flex>
									</Box>
								);
							}

							return (
								<Flex
									key={key}
									justify="between"
									gap="3"
									style={{ lineHeight: "1.2", paddingBottom: "2px" }}
								>
									<Text size="1" color={grayColor}>
										{key}:
									</Text>
									<Text
										size="1"
										weight="medium"
										style={{ textAlign: "right", wordBreak: "break-word" }}
									>
										{String(value)}
									</Text>
								</Flex>
							);
						})}
					</Box>
					{i < displayFeatures.length - 1 && (
						<Separator size="4" my={separatorMargin} />
					)}
				</React.Fragment>
			))}
		</>
	);
};
