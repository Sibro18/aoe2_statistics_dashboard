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
	warnings: list[str] = field(default_factory=list)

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
	apm_efficiency: float | None = None


@dataclass
class Research:
	event_seq: int
	tech_id: int
	tech_name: str
	category: str
	building_id: int | None = None
	clicked_at_ms: int | None = None
	finished_at_ms: int | None = None
	outcome: str = "unresolved"


@dataclass
class FarmTiming:
	farm_no: int
	event_seq: int
	issued_at_ms: int


@dataclass
class Movement:
	method: str = "orders_v1"
	tracked_villagers: int = 0
	segment_count: int = 0
	used_base_speed: bool = False
	estimated_walk_sec: float | None = None
	measured_walk_sec: float | None = None


@dataclass
class Epoch:
	epoch_name: str
	start_ms: int
	end_ms: int
	start_source: str
	military_actions: int | None = None
	eco_actions: int | None = None
	other_actions: int | None = None
	is_intensive: bool | None = None


@dataclass
class RankedUnit:
	epoch_name: str
	rank: int
	unit_id: int
	unit_name: str


@dataclass
class Activity:
	military: int = 0
	eco: int = 0
	other: int = 0

	def summary(self, duration_ms: int):
		classified = self.military + self.eco
		total = classified + self.other
		return {
			"military_apm": self.military * 60000 / duration_ms if duration_ms else None,
			"eco_apm": self.eco * 60000 / duration_ms if duration_ms else None,
			"military_share": self.military / classified if classified else None,
			"eco_share": self.eco / classified if classified else None,
			"coverage": classified / total if total else None,
		}

	def candidate_label(self, age: str) -> bool | None:
		threshold = {"feudal": 60, "castle": 70}.get(age)
		n = self.military + self.eco
		if not n or threshold is None:
			return None
		return 100 * self.military >= threshold * n


@dataclass
class Analysis:
	apm: Apm
	activity: Activity = field(default_factory=Activity)
	farm_timings: list[FarmTiming] = field(default_factory=list)
	researches: list[Research] = field(default_factory=list)
	epochs: list[Epoch] = field(default_factory=list)
	movement: Movement = field(default_factory=Movement)
	units: list[RankedUnit] = field(default_factory=list)
	warnings: list[str] = field(default_factory=list)
