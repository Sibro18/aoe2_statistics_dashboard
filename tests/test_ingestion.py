"""Shared headless ingestion contract checks."""

import unittest
from unittest.mock import Mock, patch

from aoe2_replay.application.ingestion import import_replay


class IngestionServiceTests(unittest.TestCase):
    def test_player_selection_uses_single_decode_and_analyzes_every_perspective(self):
        players = [Mock(name="P1"), Mock(name="P2")]
        players[0].name, players[0].replay_slot = "P1", 1
        players[1].name, players[1].replay_slot = "P2", 2
        perspectives = [Mock(match_uuid="g", all_players=players, target_player=p) for p in players]
        analyses = [Mock(), Mock()]
        writer = Mock()
        writer.save_participants.return_value = 41
        with (
            patch(
                "aoe2_replay.application.ingestion.load_replay", return_value=perspectives
            ) as load,
            patch("aoe2_replay.application.ingestion.analyze", side_effect=analyses) as analyze,
        ):
            result = import_replay("one.aoe2record", writer, player_name="P2")
        load.assert_called_once()
        self.assertEqual(analyze.call_count, 2)
        writer.save_participants.assert_called_once_with(
            list(zip(perspectives, analyses)), reanalyze=False
        )
        self.assertEqual(result.status, "imported")
        self.assertEqual(result.match_id, 41)

    def test_missing_selected_player_is_rejected_before_write(self):
        player = Mock(name="P1")
        replay = Mock(match_uuid="g", all_players=[player], target_player=player)
        writer = Mock()
        with patch("aoe2_replay.application.ingestion.load_replay", return_value=[replay]):
            with self.assertRaises(ValueError):
                import_replay("one.aoe2record", writer, player_name="missing")
        writer.save_participants.assert_not_called()

    def test_writer_reader_and_api_file_path_share_schema_and_duplicate_identity(self):
        import json
        import tempfile
        from pathlib import Path
        from uuid import uuid4

        from aoe2_replay.parser.models import Analysis, Apm, FarmTiming, PlayerInfo, ReplayData
        from aoe2_replay.storage.reader import Database
        from aoe2_replay.storage.writer import MatchDatabase
        from aoe2_replay.application.collection import collect_profiles

        guid = str(uuid4())
        players = [
            PlayerInfo("One", 1, 1, "Britons", 101, 1200, True),
            PlayerInfo("Two", 2, 2, "Franks", 202, 1210, False),
        ]
        perspectives = [
            ReplayData(
                guid,
                "same.aoe2record",
                "2026-01-02T03:04:05+00:00",
                900000,
                p,
                [],
                match_type="1v1",
                all_players=players,
            )
            for p in players
        ]
        results = [
            Analysis(Apm(apm_median=35), farm_timings=[FarmTiming(1, 4, 120000)]) for _ in players
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "same.aoe2record"
            path.write_bytes(b"mock")
            outputs = []
            for name in ("file.db", "api.db"):
                writer = MatchDatabase(Path(tmp) / name)
                reader = Database(Path(tmp) / name)
                try:
                    with (
                        patch(
                            "aoe2_replay.application.ingestion.load_replay",
                            return_value=perspectives,
                        ),
                        patch("aoe2_replay.application.ingestion.analyze", return_value=results[0]),
                    ):
                        if name == "file.db":
                            first = import_replay(path, writer)
                            duplicate = import_replay(path, writer)
                            self.assertEqual(duplicate.status, "duplicate")
                            self.assertEqual(duplicate.match_id, first.match_id)
                        else:
                            match = {
                                "id": 9001,
                                "match_uuid": guid,
                                "matchhistoryreportresults": [
                                    {"profile_id": player.aoe_user_id} for player in players
                                ],
                                "matchurls": [{"profile_id": 101, "url": "https://example.test/replay"}],
                            }
                            with patch(
                                "aoe2_replay.integrations.http.request_bytes",
                                side_effect=lambda url, **kwargs: (
                                    json.dumps({"matchHistoryStats": [match]}).encode()
                                    if "profile_ids" in url else b"mock recording"
                                ),
                            ):
                                imported = collect_profiles(
                                    [101], writer.db_path, mode="any", delay=0, sleeper=lambda _: None
                                )
                            self.assertEqual(imported.imported, 1)
                    # Reader opened before commit uses a fresh query on the committed database.
                    self.assertEqual(len(reader.players()), 2)
                    outputs.append(writer.match_summary(1))
                finally:
                    reader.close()
            self.assertEqual(outputs[0], outputs[1])

    def test_invalid_later_participant_rolls_back_first_and_allows_clean_retry(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from uuid import uuid4

        from aoe2_replay.parser.models import Analysis, Apm, FarmTiming, PlayerInfo, ReplayData
        from aoe2_replay.storage.reader import Database
        from aoe2_replay.storage.writer import MatchDatabase

        guid = str(uuid4())
        players = [
            PlayerInfo("One", 1, 1, "Britons", 101, 1200, True),
            PlayerInfo("Two", 2, 2, "Franks", 202, 1210, False),
        ]
        perspectives = [
            ReplayData(guid, "same.aoe2record", "2026-01-02T03:04:05+00:00",
                       900000, player, [], all_players=players)
            for player in players
        ]
        analyses = [
            (perspectives[0], Analysis(Apm(apm_median=35))),
            (
                perspectives[1],
                Analysis(
                    Apm(apm_median=35),
                    farm_timings=[FarmTiming(1, 4, 120000), FarmTiming(1, 5, 130000)],
                ),
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            writer = MatchDatabase(path)
            reader = Database(path)
            try:
                # The second participant's duplicate farm number violates the
                # real schema after the first participant has already been saved.
                with self.assertRaises(sqlite3.IntegrityError):
                    writer.save_participants(analyses)
                self.assertEqual(reader.players(), [])
                with reader.conn:
                    self.assertEqual(reader.conn.execute("SELECT count(*) FROM matches").fetchone()[0], 0)
                    self.assertEqual(reader.conn.execute("SELECT count(*) FROM match_players").fetchone()[0], 0)

                clean = [(replay, Analysis(Apm(apm_median=35))) for replay in perspectives]
                match_id = writer.save_participants(clean)
                self.assertIsNotNone(match_id)
                self.assertEqual(len(reader.players()), 2)
                self.assertIsNone(writer.save_participants(clean))
                self.assertEqual(len(reader.players()), 2)
                with reader.conn:
                    self.assertEqual(reader.conn.execute("SELECT count(*) FROM matches").fetchone()[0], 1)
                    self.assertEqual(reader.conn.execute("SELECT count(*) FROM match_players").fetchone()[0], 2)
            finally:
                reader.close()
