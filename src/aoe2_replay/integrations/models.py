"""Provider-neutral data returned by external match history integrations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RemoteMatch:
    """A provider match identity and its observed player and replay metadata."""

    provider: str
    external_match_id: int
    external_profile_ids: tuple[int, ...]
    expected_replay_guid: str | None
    mode: str | None
    match_type_id: int | None
    available_replay_profile_ids: tuple[int, ...]
    sort_time: int | float | None = None
