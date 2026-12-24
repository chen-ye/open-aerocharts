import {
	amber,
	blueDark,
	brown,
	crimson,
	gray,
	grayDark,
	indigo,
	plum,
	purple,
	teal,
} from "@radix-ui/colors";
import {
	Box,
	Flex,
	SegmentedControl,
	Separator,
	Slider,
	Switch,
	Text,
} from "@radix-ui/themes";
import type React from "react";
import { grayColor } from "../../App.tsx";
import type {
	AeronauticalLayerState,
	WaypointUsage,
} from "../../types/AeronauticalLayerState";

interface AeronauticalSettingsProps {
	layers: AeronauticalLayerState;
	setLayers: React.Dispatch<React.SetStateAction<AeronauticalLayerState>>;
	diagramOpacity: number;
	setDiagramOpacity: (val: number) => void;
}

const LegendBadge = ({
	label,
	color,
	textColor = gray.gray1,
	striped = false,
}: {
	label: string;
	color: string;
	textColor?: string;
	striped?: boolean;
}) => (
	<Flex
		width="1em"
		height="1em"
		align="center"
		justify="center"
		style={{
			backgroundColor: color,
			backgroundImage: striped
				? "repeating-linear-gradient(-45deg, transparent 0px, transparent 2px, rgba(0, 0, 0, 0.16) 2px, rgba(0, 0, 0, 0.16) 3.5px)"
				: undefined,
			borderRadius: "var(--radius-1)",
			flexShrink: 0,
		}}
	>
		<Text size="1" weight="bold" style={{ color: textColor }} trim="both">
			{label}
		</Text>
	</Flex>
);

const IconBadge = ({ icon, color }: { icon: string; color: string }) => (
	<Box
		width="1em"
		height="1em"
		style={{
			backgroundColor: color,
			WebkitMask: `url("${icon}") no-repeat center / contain`,
			mask: `url("${icon}") no-repeat center / contain`,
			display: "block",
			flexShrink: 0,
		}}
	/>
);

const CircleSwatch = ({
	color,
	dashArray,
	dashOffset,
	innerBand = false,
}: {
	color: string;
	dashArray?: string;
	dashOffset?: string | number;
	innerBand?: boolean;
}) => (
	<svg
		width="1em"
		height="1em"
		viewBox="0 0 16 16"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0, overflow: "visible" }}
	>
		{innerBand && (
			<circle
				cx="8"
				cy="8"
				r="5.5"
				fill="none"
				stroke={color}
				strokeOpacity={0.3}
				strokeWidth="2.5"
			/>
		)}
		<circle
			cx="8"
			cy="8"
			r="7.25"
			fill="none"
			stroke={color}
			strokeWidth="1.5"
			strokeDasharray={dashArray}
			strokeDashoffset={dashOffset}
		/>
	</svg>
);

const LineSwatch = ({
	color,
	dashArray,
	strokeWidth = 2,
	innerBand = false,
}: {
	color: string;
	dashArray?: string;
	strokeWidth?: number;
	innerBand?: boolean;
}) => (
	<svg
		width="22"
		height="14"
		viewBox="0 0 22 14"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		{innerBand && (
			<line
				x1="1"
				y1="9.2"
				x2="21"
				y2="9.2"
				stroke={color}
				strokeOpacity={0.28}
				strokeWidth={3.2}
			/>
		)}
		<line
			x1="1"
			y1={innerBand ? "6.2" : "7"}
			x2="21"
			y2={innerBand ? "6.2" : "7"}
			stroke={color}
			strokeWidth={strokeWidth}
			strokeDasharray={dashArray}
		/>
	</svg>
);

const PowerlineSwatch = ({ color }: { color: string }) => (
	<svg
		width="22"
		height="14"
		viewBox="0 0 22 14"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<line x1="1" y1="7" x2="21" y2="7" stroke={color} strokeWidth={1.5} />
		<path
			d="M5 3.5V10.5 M11 3.5V10.5 M17 3.5V10.5"
			stroke={color}
			strokeWidth={1.4}
			strokeLinecap="round"
		/>
	</svg>
);

const ArtccSwatch = ({ color }: { color: string }) => (
	<svg
		width="22"
		height="14"
		viewBox="0 0 22 14"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<path
			d="M1 2.8 H5 V6.4 H11 V2.8 H17 V6.4 H21"
			fill="none"
			stroke={color}
			strokeWidth={1.3}
			strokeLinejoin="miter"
		/>
		<line
			x1="1"
			y1="11.2"
			x2="21"
			y2="11.2"
			stroke={color}
			strokeWidth={1.15}
			strokeDasharray="5.5 3"
			strokeOpacity={0.75}
		/>
	</svg>
);

const SpecialRulesSwatch = ({ color }: { color: string }) => (
	<svg
		width="22"
		height="14"
		viewBox="0 0 22 14"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<line x1="1" y1="4.4" x2="21" y2="4.4" stroke={color} strokeWidth={1.5} />
		{[3, 8, 13, 18].map((cx) => (
			<circle
				key={`r1-${cx}`}
				cx={cx}
				cy={7.8}
				r={0.95}
				fill={color}
				fillOpacity={0.82}
			/>
		))}
		{[5.5, 10.5, 15.5, 20].map((cx) => (
			<circle
				key={`r2-${cx}`}
				cx={cx}
				cy={10.8}
				r={0.95}
				fill={color}
				fillOpacity={0.82}
			/>
		))}
	</svg>
);

const WindFarmSwatch = ({ color }: { color: string }) => (
	<svg
		width="1em"
		height="1em"
		viewBox="0 0 16 16"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<rect
			x="1"
			y="1"
			width="14"
			height="14"
			rx="2.5"
			fill={color}
			fillOpacity={0.18}
			stroke={color}
			strokeWidth="1.4"
		/>
		<line
			x1="3"
			y1="13"
			x2="13"
			y2="3"
			stroke={color}
			strokeWidth="1"
			strokeOpacity={0.65}
		/>
		<circle cx="5.2" cy="5.2" r="1.2" fill={color} />
		<circle cx="10.8" cy="10.8" r="1.2" fill={color} />
	</svg>
);

const AirportDiagramSwatch = () => (
	<svg
		width="1em"
		height="1em"
		viewBox="0 0 16 16"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<rect
			x="1"
			y="1"
			width="14"
			height="14"
			rx="2.5"
			fill={gray.gray9}
			fillOpacity={0.2}
			stroke={gray.gray9}
			strokeWidth="1.2"
		/>
		<line
			x1="4.5"
			y1="13"
			x2="11.5"
			y2="3"
			stroke={gray.gray11}
			strokeWidth="3.2"
			strokeLinecap="butt"
		/>
		<line
			x1="4.5"
			y1="13"
			x2="11.5"
			y2="3"
			stroke="#ffffff"
			strokeWidth="0.9"
			strokeDasharray="1.8 1.4"
		/>
		<path
			d="M8.5 7.5 L12.5 10.5 L11 12.5"
			fill="none"
			stroke="#8e98a8"
			strokeWidth="1.2"
			strokeLinecap="round"
			strokeLinejoin="round"
		/>
	</svg>
);

const SurfaceMarkingsSwatch = () => (
	<svg
		width="1em"
		height="1em"
		viewBox="0 0 16 16"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<rect
			x="1"
			y="1"
			width="14"
			height="14"
			rx="2.5"
			fill="#646e80"
			fillOpacity={0.16}
			stroke="#7c8698"
			strokeWidth="1.1"
		/>
		{/* FAA Pattern A hold-short morphology: 2 dashed (runway side) + 2 solid (holding side) */}
		<line
			x1="3"
			y1="4.5"
			x2="13"
			y2="4.5"
			stroke="#8e98a8"
			strokeWidth="1.2"
			strokeDasharray="2.2 1.6"
		/>
		<line
			x1="3"
			y1="6.9"
			x2="13"
			y2="6.9"
			stroke="#8e98a8"
			strokeWidth="1.2"
			strokeDasharray="2.2 1.6"
		/>
		<line x1="3" y1="9.5" x2="13" y2="9.5" stroke="#8e98a8" strokeWidth="1.2" />
		<line
			x1="3"
			y1="11.8"
			x2="13"
			y2="11.8"
			stroke="#8e98a8"
			strokeWidth="1.2"
		/>
	</svg>
);

const HotspotSwatch = () => (
	<svg
		width="1em"
		height="1em"
		viewBox="0 0 16 16"
		aria-hidden="true"
		style={{ display: "block", flexShrink: 0 }}
	>
		<circle
			cx="8"
			cy="8"
			r="6.5"
			fill={amber.amber9}
			fillOpacity={0.14}
			stroke={amber.amber9}
			strokeWidth="1.5"
			strokeDasharray="2.6 1.8"
		/>
	</svg>
);

import heliportIcon from "../../assets/icons/carbon/apt-helipad.svg?url";
import aptCivilIcon from "../../assets/icons/carbon/apt-ifr-civil.svg?url";
import privateIcon from "../../assets/icons/carbon/apt-private.svg?url";
import ultralightIcon from "../../assets/icons/carbon/apt-ultralight.svg?url";
import waypointIcon from "../../assets/icons/carbon/fix-non-compulsory.svg?url";
import navaidIcon from "../../assets/icons/carbon/nav-vor.svg?url";
import obstacleIcon from "../../assets/icons/carbon/obs-major.svg?url";
import mountainPassIcon from "../../assets/icons/carbon/pass-mountain.svg?url";
import vfrWaypointIcon from "../../assets/icons/carbon/wpt-rnav-solid.svg?url";

export const AeronauticalSettings: React.FC<AeronauticalSettingsProps> = ({
	layers,
	setLayers,
	diagramOpacity,
	setDiagramOpacity,
}) => {
	const updateLayer = <K extends keyof AeronauticalLayerState>(
		key: K,
		value: AeronauticalLayerState[K],
	) => {
		setLayers((prev: AeronauticalLayerState) => ({ ...prev, [key]: value }));
	};

	const updateMasterGroup = (
		masterKey: keyof AeronauticalLayerState,
		value: boolean,
	) => {
		setLayers((prev: AeronauticalLayerState) => {
			if (
				masterKey === "showAirportsMaster" &&
				value &&
				!prev.publicAirports &&
				!prev.privateAirports &&
				!prev.heliports &&
				!prev.otherAirports
			) {
				return {
					...prev,
					showAirportsMaster: true,
					publicAirports: true,
				};
			}
			if (
				masterKey === "showAirspaceMaster" &&
				value &&
				!prev.controlledAirspace &&
				!prev.suaMoa &&
				!prev.trsa &&
				!prev.classE &&
				!prev.parachuteArea &&
				!prev.modeC
			) {
				return {
					...prev,
					showAirspaceMaster: true,
					controlledAirspace: true,
				};
			}
			if (
				masterKey === "showAirwaysMaster" &&
				value &&
				!prev.enrouteLow &&
				!prev.enrouteHigh
			) {
				return {
					...prev,
					showAirwaysMaster: true,
					enrouteLow: true,
				};
			}
			if (
				masterKey === "showWaypointsMaster" &&
				value &&
				!prev.navaids &&
				!prev.waypoints &&
				!prev.vfrWaypoints
			) {
				return {
					...prev,
					showWaypointsMaster: true,
					navaids: true,
					waypoints: true,
					vfrWaypoints: true,
				};
			}
			if (
				masterKey === "showVfrMaster" &&
				value &&
				!prev.mtrs &&
				!prev.mountainPasses &&
				!prev.windFarms &&
				!prev.powerlines
			) {
				return {
					...prev,
					showVfrMaster: true,
					mtrs: true,
					mountainPasses: true,
					windFarms: true,
				};
			}
			if (
				masterKey === "showArtccMaster" &&
				value &&
				!prev.artccFirs &&
				!prev.ctaAcc &&
				!prev.specialRules
			) {
				return {
					...prev,
					showArtccMaster: true,
					artccFirs: true,
				};
			}
			return {
				...prev,
				[masterKey]: value,
			};
		});
	};

	return (
		<Flex direction="column" gap="4">
			{/* Master Toggle */}
			<label className="settings-toggle-row" htmlFor="layer-show-all">
				<Text
					size="2"
					weight="bold"
					color={grayColor}
					style={{ textTransform: "uppercase" }}
				>
					Aeronautical Data
				</Text>
				<Switch
					id="layer-show-all"
					checked={layers.showAll}
					onCheckedChange={(c: boolean) => updateLayer("showAll", c)}
				/>
			</label>

			{layers.showAll && (
				<Flex direction="column" gap="4">
					{/* Map Density */}
					<Flex direction="column" gap="2">
						<Flex align="baseline" justify="between">
							<Text size="2">Map Density</Text>
							<Text size="1" color={grayColor}>
								{layers.declutterLevel === -2
									? "Low"
									: layers.declutterLevel === 0
										? "Standard"
										: layers.declutterLevel === 2
											? "High"
											: "Max"}
							</Text>
						</Flex>
						<Slider
							aria-label="Map Density"
							min={1}
							max={4}
							step={1}
							// Map slider [1, 2, 3, 4] -> offset [-2, 0, 2, 10]
							value={[
								layers.declutterLevel === -2
									? 1
									: layers.declutterLevel === 0
										? 2
										: layers.declutterLevel === 2
											? 3
											: 4,
							]}
							onValueChange={([val]) => {
								const offset =
									val === 1 ? -2 : val === 2 ? 0 : val === 3 ? 2 : 10;
								updateLayer("declutterLevel", offset);
							}}
						/>
					</Flex>
					<Separator size="4" />

					{/* Airports */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-airports-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								Airports
							</Text>
							<Switch
								id="layer-airports-master"
								size="1"
								checked={layers.showAirportsMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showAirportsMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-public-airports"
								label="Public Airports"
								legend={
									<IconBadge icon={aptCivilIcon} color={crimson.crimson9} />
								}
								checked={layers.publicAirports}
								disabled={!layers.showAirportsMaster}
								onChange={(c: boolean) => updateLayer("publicAirports", c)}
							/>
							<ToggleRow
								id="layer-heliports"
								label="Heliports"
								legend={
									<IconBadge icon={heliportIcon} color={crimson.crimson9} />
								}
								checked={layers.heliports}
								disabled={!layers.showAirportsMaster}
								onChange={(c: boolean) => updateLayer("heliports", c)}
							/>
							<ToggleRow
								id="layer-private-airports"
								label="Private Airports"
								legend={
									<IconBadge icon={privateIcon} color={crimson.crimson9} />
								}
								checked={layers.privateAirports}
								disabled={!layers.showAirportsMaster}
								onChange={(c: boolean) => updateLayer("privateAirports", c)}
							/>
							<ToggleRow
								id="layer-other-airports"
								label="Other Fields"
								legend={
									<IconBadge icon={ultralightIcon} color={crimson.crimson9} />
								}
								checked={layers.otherAirports}
								disabled={!layers.showAirportsMaster}
								onChange={(c: boolean) => updateLayer("otherAirports", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Airport Diagrams */}
					<Box>
						<Flex align="center" justify="between" mb="2">
							<Text size="2" weight="bold">
								Airport Diagrams
							</Text>
						</Flex>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-airport-diagrams"
								label="Surface & Runways"
								legend={<AirportDiagramSwatch />}
								checked={layers.airportDiagrams}
								onChange={(c: boolean) => updateLayer("airportDiagrams", c)}
							/>
							<ToggleRow
								id="layer-surface-markings"
								label="Surface Markings"
								legend={<SurfaceMarkingsSwatch />}
								checked={layers.surfaceMarkings}
								onChange={(c: boolean) => updateLayer("surfaceMarkings", c)}
							/>
							<ToggleRow
								id="layer-airport-hotspots"
								label="Hotspots"
								legend={<HotspotSwatch />}
								checked={layers.airportHotspots}
								onChange={(c: boolean) => updateLayer("airportHotspots", c)}
							/>
							<Flex direction="column" gap="2" pt="1">
								<Flex align="baseline" justify="between">
									<Text size="2">Diagram Opacity</Text>
									<Text
										size="1"
										color={grayColor}
										style={{ fontVariantNumeric: "tabular-nums" }}
									>
										{diagramOpacity}%
									</Text>
								</Flex>
								<Slider
									aria-label="Diagram Opacity"
									value={[diagramOpacity]}
									onValueChange={([val]) => setDiagramOpacity(val)}
									min={0}
									max={100}
									step={1}
								/>
							</Flex>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Airspace */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-airspace-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								Airspace
							</Text>
							<Switch
								id="layer-airspace-master"
								size="1"
								checked={layers.showAirspaceMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showAirspaceMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-controlled-airspace"
								label="Controlled"
								legend={
									<Flex gap="1">
										<LegendBadge label="B" color="var(--airspace-b-color)" />
										<LegendBadge label="C" color="var(--airspace-c-color)" />
										<LegendBadge label="D" color="var(--airspace-d-color)" />
									</Flex>
								}
								checked={layers.controlledAirspace}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("controlledAirspace", c)}
							/>
							<ToggleRow
								id="layer-sua-moa"
								label="SUA / MOA"
								legend={
									<Flex gap="1">
										<LegendBadge
											label="R"
											color="var(--airspace-sua-prw-color)"
											textColor={grayDark.gray1}
											striped={true}
										/>
										<LegendBadge
											label="M"
											color="var(--airspace-sua-moa-color)"
											textColor={grayDark.gray1}
											striped={true}
										/>
									</Flex>
								}
								checked={layers.suaMoa}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("suaMoa", c)}
							/>
							<ToggleRow
								id="layer-trsa"
								label="TRSA"
								legend={
									<LegendBadge
										label="T"
										color="var(--airspace-trsa-color)"
										textColor={grayDark.gray1}
									/>
								}
								checked={layers.trsa}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("trsa", c)}
							/>
							<ToggleRow
								id="layer-class-e"
								label="Class E"
								legend={
									<LegendBadge
										label="E"
										color="var(--airspace-e-color)"
										textColor={grayDark.gray1}
									/>
								}
								checked={layers.classE}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("classE", c)}
							/>
							<ToggleRow
								id="layer-parachute-area"
								label="Parachute Area"
								legend={
									<CircleSwatch
										color="var(--airspace-parachute-color)"
										innerBand={true}
										dashArray="3.2 2.5"
										dashOffset={1.6}
									/>
								}
								checked={layers.parachuteArea}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("parachuteArea", c)}
							/>
							<ToggleRow
								id="layer-mode-c"
								label="Mode C"
								legend={<CircleSwatch color="var(--airspace-mode-c-color)" />}
								checked={layers.modeC}
								disabled={!layers.showAirspaceMaster}
								onChange={(c: boolean) => updateLayer("modeC", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Airways */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-airways-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								Airways
							</Text>
							<Switch
								id="layer-airways-master"
								size="1"
								checked={layers.showAirwaysMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showAirwaysMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-enroute-high"
								label="Enroute High"
								legend={
									<Flex gap="1">
										<LegendBadge
											label="Q"
											color={blueDark.blue8}
											textColor={gray.gray1}
										/>
										<LegendBadge
											label="J"
											color={gray.gray9}
											textColor={grayDark.gray1}
										/>
									</Flex>
								}
								checked={layers.enrouteHigh}
								disabled={!layers.showAirwaysMaster}
								onChange={(c: boolean) => updateLayer("enrouteHigh", c)}
							/>
							<ToggleRow
								id="layer-enroute-low"
								label="Enroute Low"
								legend={
									<Flex gap="1">
										<LegendBadge
											label="T"
											color={blueDark.blue8}
											textColor={gray.gray1}
										/>
										<LegendBadge
											label="V"
											color={gray.gray9}
											textColor={grayDark.gray1}
										/>
									</Flex>
								}
								checked={layers.enrouteLow}
								disabled={!layers.showAirwaysMaster}
								onChange={(c: boolean) => updateLayer("enrouteLow", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Waypoints */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-waypoints-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								Waypoints
							</Text>
							<Switch
								id="layer-waypoints-master"
								size="1"
								checked={layers.showWaypointsMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showWaypointsMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-navaids"
								label="Navaids"
								legend={<IconBadge icon={navaidIcon} color={indigo.indigo9} />}
								checked={layers.navaids}
								disabled={!layers.showWaypointsMaster}
								onChange={(c: boolean) => updateLayer("navaids", c)}
							/>
							<ToggleRow
								id="layer-waypoints"
								label="IFR Waypoints"
								legend={
									<IconBadge icon={waypointIcon} color={indigo.indigo9} />
								}
								checked={layers.waypoints}
								disabled={!layers.showWaypointsMaster}
								onChange={(c: boolean) => updateLayer("waypoints", c)}
							/>
							<Flex align="center" justify="between" gap="2">
								<Text
									size="1"
									color={grayColor}
									style={{
										opacity:
											!layers.showWaypointsMaster || !layers.waypoints
												? 0.5
												: 1,
									}}
								>
									IFR Usage
								</Text>
								<SegmentedControl.Root
									size="1"
									aria-label="IFR Waypoint Usage"
									disabled={!layers.showWaypointsMaster || !layers.waypoints}
									value={layers.waypointUsage}
									onValueChange={(val: string) => {
										if (val === "all" || val === "low" || val === "high") {
											updateLayer("waypointUsage", val as WaypointUsage);
										}
									}}
								>
									<SegmentedControl.Item value="all">All</SegmentedControl.Item>
									<SegmentedControl.Item value="low">Low</SegmentedControl.Item>
									<SegmentedControl.Item value="high">
										High
									</SegmentedControl.Item>
								</SegmentedControl.Root>
							</Flex>
							<ToggleRow
								id="layer-vfr-waypoints"
								label="VFR Waypoints"
								legend={
									<IconBadge icon={vfrWaypointIcon} color={crimson.crimson9} />
								}
								checked={layers.vfrWaypoints}
								disabled={!layers.showWaypointsMaster}
								onChange={(c: boolean) => updateLayer("vfrWaypoints", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* VFR Elements */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-vfr-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								VFR Elements
							</Text>
							<Switch
								id="layer-vfr-master"
								size="1"
								checked={layers.showVfrMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showVfrMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-mtrs"
								label="Military Training Routes"
								legend={<LineSwatch color={gray.gray9} innerBand={true} />}
								checked={layers.mtrs}
								disabled={!layers.showVfrMaster}
								onChange={(c: boolean) => updateLayer("mtrs", c)}
							/>
							<ToggleRow
								id="layer-mountain-passes"
								label="Mountain Passes"
								legend={
									<IconBadge icon={mountainPassIcon} color={brown.brown9} />
								}
								checked={layers.mountainPasses}
								disabled={!layers.showVfrMaster}
								onChange={(c: boolean) => updateLayer("mountainPasses", c)}
							/>
							<ToggleRow
								id="layer-wind-farms"
								label="Wind Farms"
								legend={<WindFarmSwatch color={purple.purple9} />}
								checked={layers.windFarms}
								disabled={!layers.showVfrMaster}
								onChange={(c: boolean) => updateLayer("windFarms", c)}
							/>
							<ToggleRow
								id="layer-powerlines"
								label="Power Transmission Lines"
								legend={<PowerlineSwatch color={brown.brown9} />}
								checked={layers.powerlines}
								disabled={!layers.showVfrMaster}
								onChange={(c: boolean) => updateLayer("powerlines", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Boundaries (ARTCC/FIR/CTA/Special Rules) */}
					<Box>
						<label
							className="settings-toggle-row"
							htmlFor="layer-artcc-master"
							style={{ marginBottom: "var(--space-2)" }}
						>
							<Text size="2" weight="bold">
								Boundaries
							</Text>
							<Switch
								id="layer-artcc-master"
								size="1"
								checked={layers.showArtccMaster}
								onCheckedChange={(c: boolean) =>
									updateMasterGroup("showArtccMaster", c)
								}
							/>
						</label>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-artcc-firs"
								label="ARTCC / FIRs"
								legend={<ArtccSwatch color="var(--airspace-artcc-color)" />}
								checked={layers.artccFirs}
								disabled={!layers.showArtccMaster}
								onChange={(c: boolean) => updateLayer("artccFirs", c)}
							/>
							<ToggleRow
								id="layer-cta-acc"
								label="CTA / ACC"
								legend={
									<LineSwatch
										color="var(--airspace-cta-color)"
										dashArray="4 4"
									/>
								}
								checked={layers.ctaAcc}
								disabled={!layers.showArtccMaster}
								onChange={(c: boolean) => updateLayer("ctaAcc", c)}
							/>
							<ToggleRow
								id="layer-special-rules"
								label="Special Rules / ADIZ"
								legend={
									<SpecialRulesSwatch color="var(--airspace-special-rules-color)" />
								}
								checked={layers.specialRules}
								disabled={!layers.showArtccMaster}
								onChange={(c: boolean) => updateLayer("specialRules", c)}
							/>
						</Flex>
					</Box>
					<Separator size="4" />

					{/* Standalone */}
					<Box>
						<Flex direction="column" gap="2">
							<ToggleRow
								id="layer-obstacles"
								label="Obstacles (DOF)"
								legend={<IconBadge icon={obstacleIcon} color={plum.plum9} />}
								checked={layers.obstacles}
								onChange={(c: boolean) => updateLayer("obstacles", c)}
							/>
							<ToggleRow
								id="layer-grid-mora"
								label="Grid MORA"
								legend={<LegendBadge label="23" color={teal.teal9} />}
								checked={layers.gridMora}
								onChange={(c: boolean) => updateLayer("gridMora", c)}
							/>
						</Flex>
					</Box>
				</Flex>
			)}
		</Flex>
	);
};

const ToggleRow = ({
	id,
	label,
	checked,
	disabled,
	onChange,
	legend,
}: {
	id: string;
	label: string;
	checked: boolean;
	disabled?: boolean;
	onChange: (c: boolean) => void;
	legend?: React.ReactNode;
}) => (
	<label
		className="settings-toggle-row"
		htmlFor={id}
		data-disabled={disabled ? "true" : undefined}
	>
		<Flex align="center" gap="2" style={{ minWidth: 0, flexShrink: 1 }}>
			<Text
				size="2"
				color={disabled ? grayColor : undefined}
				style={{
					opacity: disabled ? 0.5 : 1,
					overflow: "hidden",
					textOverflow: "ellipsis",
					whiteSpace: "nowrap",
				}}
			>
				{label}
			</Text>
		</Flex>
		<Flex align="center" gap="2">
			{legend}
			<Switch
				id={id}
				size="1"
				checked={checked}
				disabled={disabled}
				onCheckedChange={onChange}
			/>
		</Flex>
	</label>
);
