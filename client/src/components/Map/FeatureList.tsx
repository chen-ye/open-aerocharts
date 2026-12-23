import { Badge, Box, Flex, Separator, Text } from "@radix-ui/themes";
import React from "react";
import { grayColor } from "../../App.tsx";
import { formatFeatureForInspector } from "../../utils/featureFormatting.ts";

interface FeatureListProps {
	// eslint-disable-next-line @typescript-eslint/no-explicit-any
	features: any[];
	limit?: number;
	separatorMargin?: string;
	titleBottomMargin?: string;
	interactive?: boolean;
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
			{displayFeatures.map((f, i) => {
				const formatted = formatFeatureForInspector(f);
				return (
					<React.Fragment key={i}>
						<Box>
							<Text
								as="div"
								weight="bold"
								size="1"
								color={grayColor}
								mb={formatted.badges.length > 0 ? "1" : titleBottomMargin}
								style={{ textTransform: "uppercase" }}
							>
								{formatted.title}
							</Text>
							{formatted.badges.length > 0 && (
								<Flex wrap="wrap" gap="1" mb={titleBottomMargin}>
									{formatted.badges.map((badge, idx) => (
										<Badge
											key={`${badge.label}-${idx}`}
											size="1"
											variant={badge.solid ? "solid" : "soft"}
											color={badge.tone}
										>
											{badge.label}
										</Badge>
									))}
								</Flex>
							)}
							{formatted.entries.map((entry) => {
								if (entry.lines && entry.lines.length > 0) {
									return (
										<Box
											key={entry.key}
											style={{ lineHeight: "1.3", paddingBottom: "4px" }}
										>
											<Text size="1" color={grayColor} as="div">
												{entry.label}:
											</Text>
											<Flex
												direction="column"
												gap="1"
												pl={entry.multilineBlock ? "0" : "2"}
												pt="1"
											>
												{entry.lines.map((line, idx) => (
													<Text
														key={idx}
														size="1"
														weight={entry.multilineBlock ? "regular" : "medium"}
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
										key={entry.key}
										justify="between"
										gap="3"
										style={{ lineHeight: "1.2", paddingBottom: "2px" }}
									>
										<Text size="1" color={grayColor}>
											{entry.label}:
										</Text>
										<Text
											size="1"
											weight="medium"
											style={{ textAlign: "right", wordBreak: "break-word" }}
										>
											{entry.value}
										</Text>
									</Flex>
								);
							})}
						</Box>
						{i < displayFeatures.length - 1 && (
							<Separator size="4" my={separatorMargin} />
						)}
					</React.Fragment>
				);
			})}
		</>
	);
};
