import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from aoe2_replay.ui.features.dashboard.games_view import GamesView, TypedItem
from aoe2_replay.storage.reader import Database, Filters
from aoe2_replay.storage.writer import MatchDatabase


class GamesViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_typed_sort_and_open_keeps_match_identity(self):
        view = GamesView()
        view.set_rows([
            {'match_id': 9, 'played_at': '2026-02-01', 'player': 'A', 'player_elo': 900, 'duration_ms': 1000000, 'map': 'Arabia', 'result': 1, 'eapm_median': 8.5, 'opponent_elo': 1000, 'team_elo': 900, 'opponent_team_elo': 1000, 'is_team': False},
            {'match_id': 4, 'played_at': '2026-01-01', 'player': 'A', 'player_elo': 1500, 'duration_ms': 900000, 'map': 'Arena', 'result': 0, 'eapm_median': 80, 'opponent_elo': 1400, 'team_elo': 1500, 'opponent_team_elo': 1400, 'is_team': False},
        ])
        self.assertEqual(view.selected_match_id(), None)
        self.assertEqual(view.table.item(0, 0).text(), '2026-02-01')
        self.assertFalse(view.table.isSortingEnabled())
        view.table.horizontalHeader().sectionClicked.emit(2)
        self.assertEqual(view.table.item(0, 2).text(), '900')
        view.table.selectRow(0)
        self.assertEqual(view.selected_match_id(), 9)
        seen = []
        view.open_summary.connect(seen.append)
        view.open_selected()
        self.assertEqual(seen, [9])
        self.assertTrue(view.table.horizontalScrollBarPolicy())

    def test_reader_averages_only_known_members_of_distinct_teams(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = MatchDatabase(Path(tmp) / 'games.db')
            with db.connect() as c:
                c.execute("insert into civs(civ_id,civ_name) values(1,'Britons')")
                c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(1,'00000000-0000-0000-0000-000000000001','x','2026-01-01',900000,'team',1)")
                for number, (pid, team, elo) in enumerate(((1,1,1000),(2,1,1200),(3,2,1300),(4,2,1500)), 1):
                    c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(?,?,?)", (pid, f'P{pid}', 'x'))
                    player_id = c.execute('select id from players where aoe_user_id=?', (pid,)).fetchone()[0]
                    c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,team_id,analysis_version) values(?,1,?,?,1,?,? ,?,'test')", (pid, player_id, number, elo, 1 if team == 1 else 0, team))
                c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(2,'00000000-0000-0000-0000-000000000002','y','2026-02-01',950000,'1v1',1)")
                c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(5,2,1,1,1,1000,1,'test')")
                c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(6,2,3,2,1,1300,0,'test')")
                c.execute('insert into apm(match_player_id,eapm_median) values(1,55.5)')
            reader = Database(db.db_path)
            try:
                rows = reader.game_list_rows(Filters(1))
                self.assertEqual(len(rows), 2)
                team_row = next(row for row in rows if row['match_id'] == 1)
                one_v_one_row = next(row for row in rows if row['match_id'] == 2)
                self.assertEqual(team_row['team_elo'], 1100)
                self.assertEqual(team_row['opponent_team_elo'], 1400)
                self.assertEqual(team_row['eapm_median'], 55.5)
                self.assertEqual(one_v_one_row['player_elo'], 1000)
                self.assertEqual(one_v_one_row['opponent_elo'], 1300)
                newest = reader.game_list_rows(Filters(1, descending=True))
                oldest = reader.game_list_rows(Filters(1, descending=False))
                self.assertEqual(newest[0]['played_at'], '2026-02-01')
                self.assertEqual(oldest[0]['played_at'], '2026-01-01')
                with db.connect() as c:
                    c.execute('update match_players set elo_start=NULL where id=2')
                # Reader connection is read-only and sees later committed changes.
                rows = reader.game_list_rows(Filters(1))
                team_row = next(row for row in rows if row['match_id'] == 1)
                self.assertIsNone(team_row['team_elo'])
                with db.connect() as c:
                    c.execute('update match_players set elo_start=1200, team_id=NULL where id=2')
                rows = reader.game_list_rows(Filters(1))
                team_row = next(row for row in rows if row['match_id'] == 1)
                self.assertIsNone(team_row['team_elo'])
                self.assertIsNone(team_row['opponent_team_elo'])
                with db.connect() as c:
                    c.execute('update match_players set team_id=1 where id=2')
                    c.execute('update match_players set team_id=3 where id=4')
                rows = reader.game_list_rows(Filters(1))
                team_row = next(row for row in rows if row['match_id'] == 1)
                self.assertIsNone(team_row['team_elo'])
                self.assertIsNone(team_row['opponent_team_elo'])
            finally:
                reader.close()


if __name__ == '__main__':
    unittest.main()
