import sqlite3
import tempfile
import unittest
from pathlib import Path
from aoe2_replay.storage.reader import Database, Filters

SCHEMA='''
PRAGMA user_version=7;
CREATE TABLE players(id INTEGER PRIMARY KEY, current_name TEXT);
CREATE TABLE maps(id INTEGER PRIMARY KEY,map_name TEXT);
CREATE TABLE civs(id INTEGER PRIMARY KEY,civ_name TEXT);
CREATE TABLE matches(id INTEGER PRIMARY KEY,played_at TEXT,duration_ms INTEGER,duration_sec INTEGER,map_id INTEGER,match_type TEXT);
CREATE TABLE match_players(id INTEGER PRIMARY KEY,match_id INTEGER,player_id INTEGER,team_id INTEGER,civ_id INTEGER,elo_start INTEGER,winner INTEGER,player_number INTEGER);
CREATE TABLE farm_timings(match_player_id INTEGER,farm_no INTEGER,issued_at_ms INTEGER);
CREATE TABLE apm(match_player_id INTEGER,apm_median REAL,apm_efficiency REAL);
CREATE TABLE researches(id INTEGER PRIMARY KEY,match_player_id INTEGER,tech_id INTEGER,tech_name TEXT,category TEXT,clicked_at_ms INTEGER,started_at_ms INTEGER,finished_at_ms INTEGER);
CREATE TABLE epoch_top_units(match_player_id INTEGER,epoch_name TEXT,rank INTEGER,unit_id INTEGER,unit_name TEXT);
CREATE INDEX research_by_tech ON researches(match_player_id,tech_id,clicked_at_ms);
INSERT INTO players VALUES(1,'Sibro'),(2,'Opponent'),(3,'Ally'),(4,'Opponent 2');
INSERT INTO maps VALUES(1,'Arabia'),(2,'Arena');
INSERT INTO civs VALUES(1,'Franks'),(2,'Japanese'),(3,'Britons');
INSERT INTO matches VALUES(1,'2026-01-01',100000,100,1,'1v1'),(2,'2026-01-02',200000,200,2,'team');
INSERT INTO matches VALUES(3,'2026-01-03',1200000,1200,1,'1v1'),(4,'2026-01-04',2100000,2100,1,'1v1'),(5,'2026-01-05',2101000,2101,1,'1v1');
INSERT INTO match_players VALUES(1,1,1,1,1,NULL,NULL,1),(2,1,2,2,2,1000,1,2),
 (3,2,1,1,1,1200,1,1),(4,2,2,2,2,1100,0,2),(5,2,3,1,1,1200,1,3),(6,2,4,2,3,1100,0,4),
 (7,3,1,1,1,1200,1,1),(8,4,1,1,1,1200,0,1),(9,5,1,1,1,1200,1,1);
INSERT INTO farm_timings VALUES(1,1,250000),(3,1,220000);
INSERT INTO apm VALUES(1,50,0.5);
INSERT INTO researches VALUES(1,1,7,'Feudal Age','age',NULL,NULL,600000);
INSERT INTO epoch_top_units VALUES(1,'feudal',1,4,'Archer'),(1,'castle',2,5,'Knight'),(2,'feudal',3,4,'Archer');
INSERT INTO epoch_top_units VALUES(3,'feudal',3,4,'Archer');
'''
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.path=Path(self.temp.name)/'test.db'
        conn=sqlite3.connect(self.path); conn.executescript(SCHEMA); conn.close(); self.db=Database(self.path)
    def tearDown(self): self.db.close(); self.temp.cleanup()
    def test_read_only_and_missing_database(self):
        with self.assertRaises(sqlite3.OperationalError): self.db.conn.execute("DELETE FROM players")
        with self.assertRaises(sqlite3.OperationalError): Database(self.path.parent/'missing.db')
        self.assertFalse((self.path.parent/'missing.db').exists())
    def test_filters_order_and_team_opponents(self):
        matches=self.db.matches(Filters(1)); self.assertEqual([m.match_id for m in matches],[5,4,3,2,1])
        self.assertEqual([o.name for o in matches[3].opponents],['Opponent','Opponent 2'])
        self.assertEqual(matches[3].opponent_civ,'Multiple / Team')
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,opponent_civ='Japanese',descending=False))],[1])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,map_name='Arena',player_civ='Franks'))],[2])
        self.assertEqual(self.db.matches(Filters(1,map_name="Arena' OR 1=1 --")),[])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,match_type='team'))],[2])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,winner=1))],[5,3,2])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,duration='short'))],[2,1])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,duration='medium'))],[4,3])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,duration='long'))],[5])
        self.assertIsNone(matches[4].player.elo); self.assertIsNone(matches[4].researches[0]['clicked_at_ms'])
        self.assertEqual(matches[4].farms[1],250000)
    def test_selected_research_index_and_streamed_over_thousand_join_rows(self):
        self.db.close(); conn=sqlite3.connect(self.path)
        rows=[(i,f'2026-02-{(i%28)+1:02d}',60000,100,1,'1v1') for i in range(10,1110)]
        conn.executemany('INSERT INTO matches VALUES(?,?,?,?,?,?)',rows)
        participants=[(i, i, 1,1,1,1200,1,1) for i in range(10,1110)]
        conn.executemany('INSERT INTO match_players VALUES(?,?,?,?,?,?,?,?)',participants); conn.commit(); conn.close()
        conn=sqlite3.connect(self.path)
        conn.executemany('INSERT INTO farm_timings VALUES(?,?,?)',[(i,1,50000+i) for i in range(10,1110)])
        conn.executemany('INSERT INTO apm VALUES(?,?,?)',[(i,60,0.6) for i in range(10,1110)])
        conn.executemany('INSERT INTO researches VALUES(?,?,?,?,?,?,?,?)',[(i,i,7,'Feudal Age','age',1000,2000,3000) for i in range(10,1110)])
        conn.commit(); conn.close()
        self.db=Database(self.path)
        self.db.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,8)
        matches=self.db.matches(Filters(1),include_research=False)
        self.assertEqual(len(matches),1105)
        self.assertEqual(sum(bool(m.farms) for m in matches),1102); self.assertEqual(sum(bool(m.apm) for m in matches),1101)
        selected=list(self.db.selected_research(1,7)); self.assertEqual(len(selected),1101)
        plan=self.db.conn.execute('EXPLAIN QUERY PLAN SELECT r.* FROM researches r INDEXED BY research_by_tech JOIN match_players mp ON mp.id=r.match_player_id WHERE mp.player_id=? AND r.tech_id=?',(1,7)).fetchall()
        self.assertIn('research_by_tech',' '.join(str(tuple(row)) for row in plan))
        self.assertEqual(self.db.conn.execute('PRAGMA temp_store').fetchone()[0],2)
        self.assertEqual(self.db.conn.execute('PRAGMA cache_size').fetchone()[0],-32000)
    def test_epoch_unit_and_rank_filters_are_correlated_to_perspective(self):
        # Match 1: target has Archer #1 in Feudal; match 2 has target's Archer only #3.
        top_one=self.db.matches(Filters(1,unit_epoch='feudal',unit_name='Archer',unit_rank=1))
        top_three=self.db.matches(Filters(1,unit_epoch='feudal',unit_name='Archer',unit_rank=3))
        self.assertEqual([m.match_id for m in top_one],[1])
        self.assertEqual([m.match_id for m in top_three],[2,1])
        self.assertEqual([m.match_id for m in self.db.matches(Filters(2,unit_epoch='feudal',unit_name='Archer',unit_rank=3))],[1])

    def test_population_is_per_player_perspective_and_elo_filter_inclusive(self):
        rows=self.db.matches(Filters(None,min_elo=1100,max_elo=1200))
        # Five perspectives have ratings in this range, including same-game players separately.
        self.assertEqual(len(rows),7)
        self.assertTrue(all(1100 <= m.player.elo <= 1200 for m in rows))
        two=[m for m in rows if m.match_id==2]
        self.assertEqual({m.player.name for m in two},{'Sibro','Opponent','Ally','Opponent 2'})
        sibro=next(m for m in two if m.player.name=='Sibro')
        self.assertEqual({p.name for p in sibro.opponents},{'Opponent','Opponent 2'})
        ally=next(m for m in two if m.player.name=='Ally')
        self.assertEqual({p.name for p in ally.opponents},{'Opponent','Opponent 2'})
        self.assertEqual([m.match_id for m in self.db.matches(Filters(1,min_elo=1200,max_elo=1200))],[5,4,3,2])

    def test_population_unit_scope_and_research_options_use_same_perspective(self):
        # Add a second technology occurrence to the target's rank-3 unit cohort.
        self.db.close(); conn=sqlite3.connect(self.path)
        conn.execute("INSERT INTO researches VALUES(2,7,8,'Bodkin Arrow','military',700000,710000,720000)")
        conn.commit(); conn.close(); self.db=Database(self.path)
        top_one=self.db.matches(Filters(1,unit_epoch='feudal',unit_name='Archer',unit_rank=1))
        top_three=self.db.matches(Filters(1,unit_epoch='feudal',unit_name='Archer',unit_rank=3))
        self.assertEqual([m.match_id for m in top_one],[1])
        self.assertEqual([m.match_id for m in top_three],[2,1])
        self.assertEqual([(m.match_id,m.player.name) for m in self.db.matches(Filters(None,unit_epoch='feudal',unit_name='Archer',unit_rank=1))],[(1,'Sibro')])
        self.assertEqual([(m.match_id,m.player.name) for m in self.db.matches(Filters(None,unit_epoch='feudal',unit_name='Archer',unit_rank=3))],[(2,'Sibro'),(1,'Opponent'),(1,'Sibro')])
        rows=list(self.db.selected_research(1,8)); self.assertEqual([r['match_player_id'] for r in rows],[7])
