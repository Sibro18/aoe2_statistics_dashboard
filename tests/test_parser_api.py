"""Public parser contract checks for external replay tools."""

import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from aoe2_replay.parser import (
    Analysis,
    GameEvent,
    PlayerInfo,
    ReplayData,
    iter_events,
    load_replay,
)


class ParserApiTests(unittest.TestCase):
    def perspective(self, slot, events, all_players):
        player = next(item for item in all_players if item.replay_slot == slot)
        return ReplayData(
            "match-id",
            "example.aoe2record",
            "2026-01-01T00:00:00+00:00",
            900000,
            player,
            events,
            all_players=all_players,
        )

    def test_public_api_exports_models_and_chronological_tied_events(self):
        players = [
            PlayerInfo("One", 2, 1, "Britons"),
            PlayerInfo("Two", 5, 2, "Franks"),
            PlayerInfo("Empty", 9, 3, "Malians"),
        ]
        first = self.perspective(
            2,
            [GameEvent(100, "Build", {"building_id": None}, 4), GameEvent(200, "Research", {}, 7)],
            players,
        )
        second = self.perspective(
            5,
            [
                GameEvent(100, "DeQueue", {"amount": 2}, 4),
                GameEvent(150, "SystemAge", {"age": "feudal"}, 5),
            ],
            players,
        )
        self.assertIsInstance(Analysis, type)
        merged = list(iter_events([first, second, self.perspective(9, [], players)]))
        self.assertEqual(
            [
                (player.replay_slot, event.time_ms, event.seq, event.cmd_type)
                for player, event in merged
            ],
            [
                (2, 100, 4, "Build"),
                (5, 100, 4, "DeQueue"),
                (5, 150, 5, "SystemAge"),
                (2, 200, 7, "Research"),
            ],
        )

    def test_api_import_is_headless(self):
        code = """
import sys
import aoe2_replay.parser
forbidden = (
    "PySide6", "sqlite3", "urllib.request", "aoe2_replay.application",
    "aoe2_replay.storage", "aoe2_replay.integrations",
    "aoe2_replay.ui", "aoe2_replay.cli",
)
loaded = [name for name in sys.modules
          if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden)]
assert not loaded, loaded
"""
        env = dict(os.environ)
        subprocess.run([sys.executable, "-c", code], check=True, env=env)

    def test_example_loads_once_and_prints_safe_ordered_events(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "replay_events.py"
        with tempfile.TemporaryDirectory() as tmp:
            recording = Path(tmp) / "mock.aoe2record"
            recording.write_bytes(b"mock")
            output = StringIO()
            chapter = {
                "zheader": {
                    "replay": {"world_time": 0},
                    "game_settings": {
                        "players": [
                            {
                                "player_type": 2,
                                "civ_id": 1,
                                "player_number": 2,
                                "profile_id": 8,
                                "name": "A",
                                "resolved_team_id": 2,
                            },
                            {
                                "player_type": 2,
                                "civ_id": 2,
                                "player_number": 5,
                                "profile_id": 9,
                                "name": "B",
                                "resolved_team_id": 3,
                            },
                        ],
                        "starting_age_id": 2,
                        "timestamp": 0,
                        "guid": [1] * 16,
                    },
                },
                "operations": [
                    {
                        "Action": {
                            "world_time": 100,
                            "action_data": {
                                "Build": {"player_id": 2, "data": [11], "secret": "hidden"}
                            },
                        }
                    },
                    {
                        "Action": {
                            "world_time": 100,
                            "action_data": {
                                "Research": {
                                    "player_id": 5,
                                    "technology_type": 202,
                                    "building_id": 9,
                                }
                            },
                        }
                    },
                    {"Sync": {"time_increment": 900000}},
                    {"PostGame": {"blocks": []}},
                ],
            }
            with (
                patch(
                    "aoe2_replay.parser.loader.aoe2rec_py.parse_rec",
                    return_value={"chapters": [chapter]},
                ) as decode,
                patch.object(sys, "argv", [str(example), str(recording)]),
                redirect_stdout(output),
            ):
                import runpy

                runpy.run_path(str(example), run_name="__main__")
            decode.assert_called_once_with(b"mock")
            text = output.getvalue()
            self.assertLess(text.index("slot=2 Build"), text.index("slot=5 Research"))
            self.assertIn("building=unknown", text)
            self.assertNotIn("hidden", text)
            with patch(
                "aoe2_replay.parser.loader.aoe2rec_py.parse_rec",
                return_value={"chapters": [chapter]},
            ) as decode:
                perspectives = load_replay(recording)
                decode.assert_called_once_with(b"mock")
            result = next(view for view in perspectives if view.target_player.replay_slot == 2)
            from aoe2_replay.parser import analyze

            analysis = analyze(result)
            self.assertTrue(analysis.farm_incomplete)
            estimated = next(
                row
                for row in analyze(
                    next(view for view in perspectives if view.target_player.replay_slot == 5)
                ).researches
                if row.tech_id == 202
            )
            self.assertEqual(estimated.timing_source, "estimated")


if __name__ == "__main__":
    unittest.main()
