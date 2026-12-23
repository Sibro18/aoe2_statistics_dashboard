from dataclasses import dataclass, field


@dataclass
class PlayerInfo:
	name: str
	replay_slot: int
	civilization: int
	civ_name: str
	aoe_user_id: int | None = None
	elo: int | None = None
	winner: bool | None = None
	color_number: int | None = None
	team_id: int | None = None


@dataclass
class GameEvent:
	time_ms: int
	cmd_type: str
	payload: dict
	seq: int
	source: str = "action"

	@property
	def minute(self) -> int:
		return self.time_ms // 60000


@dataclass
class ReplayData:
	match_uuid: str
	file_name: str
	played_at: str
	duration_ms: int
	target_player: PlayerInfo
	events: list[GameEvent]
	initial_age: str | None = "dark"
	game_map_id: int | None = None
	map_name: str = "Unknown"
	map_openness: str = "unknown"
	map_water_type: str = "unknown"
	match_type: str = "undefined"
	is_rated: bool = False
	all_players: list[PlayerInfo] = field(default_factory=list)
	game_build: int | None = None
	standard_rules: bool = True

	@property
	def duration_sec(self) -> int:
		return self.duration_ms // 1000


@dataclass
class Apm:
	apm_min: int | None = None
	apm_max: int | None = None
	apm_median: float | None = None
	eapm_min: int | None = None
	eapm_max: int | None = None
	eapm_median: float | None = None

	@property
	def apm_efficiency(self) -> float | None:
		"""Read-only report value. SQLite generates the stored ratio from the medians."""
		if not self.apm_median or self.eapm_median is None:
			return None
		return self.eapm_median / self.apm_median


@dataclass
class Research:
	event_seq: int | None
	tech_id: int
	tech_name: str
	category: str
	building_id: int | None = None
	clicked_at_ms: int | None = None
	building_type: str | None = None
	started_at_ms: int | None = None
	finished_at_ms: int | None = None
	status: str = "unknown"
	timing_source: str | None = None


@dataclass
class FarmTiming:
	farm_no: int
	event_seq: int
	issued_at_ms: int


@dataclass
class Epoch:
	epoch_name: str
	start_ms: int
	end_ms: int
	start_source: str


@dataclass
class RankedUnit:
	epoch_name: str
	rank: int
	unit_id: int
	unit_name: str


@dataclass
class Analysis:
	apm: Apm
	farm_timings: list[FarmTiming] = field(default_factory=list)
	researches: list[Research] = field(default_factory=list)
	epochs: list[Epoch] = field(default_factory=list)
	units: list[RankedUnit] = field(default_factory=list)
	farm_incomplete: bool = False
