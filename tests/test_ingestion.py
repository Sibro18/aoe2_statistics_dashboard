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
        with patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives) as load, \
             patch("aoe2_replay.application.ingestion.analyze", side_effect=analyses) as analyze:
            result = import_replay("one.aoe2record", writer, player_name="P2")
        load.assert_called_once()
        self.assertEqual(analyze.call_count, 2)
        writer.save_participants.assert_called_once_with(list(zip(perspectives, analyses)), reanalyze=False)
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
