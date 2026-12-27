import tempfile
import unittest
from pathlib import Path
from PySide6.QtWidgets import QApplication
from aoe2_replay.analytics.match_summary import game_summary
from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.storage.reader import Database
from aoe2_replay.ui.features.dashboard.match_summary_view import MatchSummaryView

class MatchSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def test_bracket_inclusive_counts_repeated_research_once_per_game(self):
        target={'player_number':1,'current_name':'A','elo_start':1500,'researches':[{'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':100},{'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':300}], 'farms':[{'farm_no':1,'issued_at_ms':1000}], 'units':[], 'apm':{'apm_median':50}}
        inside={'player_number':2,'current_name':'B','elo_start':1200,'researches':[{'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':200}], 'farms':[{'farm_no':1,'issued_at_ms':2000}], 'units':[], 'apm':{'apm_median':60}}
        outside={'player_number':3,'current_name':'C','elo_start':1801,'researches':[{'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':900}], 'farms':[], 'units':[], 'apm':{'apm_median':90}}
        target['benchmarks']={'researches':[{'match_player_id':1,'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':100},{'match_player_id':1,'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':300},{'match_player_id':2,'tech_id':1,'tech_name':'Feudal','category':'age','clicked_at_ms':200}],'farms':[{'farm_no':1,'issued_at_ms':1000},{'farm_no':1,'issued_at_ms':2000}],'apm':[{'apm_median':50},{'apm_median':60}]}
        raw={'roster':[target,inside,outside]}
        result=game_summary(raw)
        a=result['research'][0]['players'][0]['clicked']
        self.assertEqual((a['median'],a['n'],a['diff']),(200,2,0))
        self.assertEqual(result['farms'][0]['players'][0]['timing']['median'],1500)
        self.assertEqual(result['apm'][1]['players'][0]['value']['median'],55)

    def test_real_schema_reader_returns_roster_in_player_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=MatchDatabase(Path(tmp)/'summary.db')
            with db.connect() as c:
                c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(1,'A','x')")
                c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(2,'B','x')")
                c.execute("insert into civs(civ_id,civ_name) values(1,'Britons')")
                c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(1,'00000000-0000-0000-0000-000000000001','x','2026',1000000,'1v1',1)")
                c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(11,1,1,2,1,1500,1,'test')")
                c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(12,1,2,1,1,1490,0,'test')")
            reader=Database(db.db_path)
            try: self.assertEqual([x['player_number'] for x in reader.game_summary_rows(1)['roster']],[1,2])
            finally: reader.close()

    def test_library_cohort_includes_elo_edges_and_excludes_unrated_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=MatchDatabase(Path(tmp)/'cohort.db')
            elos=[1500,1199,1200,1800,1801,None]
            with db.connect() as c:
                c.execute("insert into civs(civ_id,civ_name) values(1,'Britons')")
                for i,elo in enumerate(elos,1):
                    c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(?,?,?)",(i,f'P{i}','x'))
                    c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(?,?,?,?,1000000,'1v1',1)",(i,f'00000000-0000-0000-0000-{i:012d}',f'{i}','2026'))
                    c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(?,?,?,1,1,?,1,'test')",(i,i,i,elo))
                    c.execute("insert into apm(match_player_id,apm_median) values(?,?)",(i,float(40+i)))
                    c.execute("insert into researches(id,match_player_id,tech_id,tech_name,category,clicked_at_ms) values(?,?,101,'Feudal Age','age',?)",(i,i,i*100))
                c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(99,'Unrated Elo','x')")
                c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(99,'00000000-0000-0000-0000-000000000099','99','2026',1000000,'1v1',0)")
                c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,analysis_version) values(99,99,7,1,1,1500,1,'test')")
                c.execute("insert into apm(match_player_id,apm_median) values(99,99)")
                c.execute("insert into researches(id,match_player_id,tech_id,tech_name,category,clicked_at_ms) values(99,99,101,'Feudal Age','age',999)")
            reader=Database(db.db_path)
            try: result=game_summary(reader.game_summary_rows(1))
            finally: reader.close()
            research=result['research'][0]['players'][0]['clicked']
            self.assertEqual(research['n'],3) # Elo 1500, 1200 and 1800, selected game included.
            self.assertEqual(research['median'],300)
            apm=result['apm'][1]['players'][0]['value']
            self.assertEqual(apm['n'],3)
            self.assertEqual(apm['median'],43)
            reader=Database(db.db_path)
            try: unrated=game_summary(reader.game_summary_rows(99))
            finally: reader.close()
            self.assertIsNone(unrated['research'][0]['players'][0]['clicked']['diff'])
            self.assertIsNone(unrated['research'][0]['players'][0]['clicked']['median'])
            self.assertIsNone(unrated['apm'][1]['players'][0]['value']['diff'])

    def test_eight_player_roster_keeps_player_number_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=MatchDatabase(Path(tmp)/'team.db')
            with db.connect() as c:
                c.execute("insert into civs(civ_id,civ_name) values(1,'Britons')")
                c.execute("insert into matches(id,match_uuid,file_name,played_at,duration_ms,match_type,is_rated) values(1,'00000000-0000-0000-0000-000000000001','x','2026',1000000,'team',1)")
                for n in range(8,0,-1):
                    c.execute("insert into players(aoe_user_id,current_name,last_seen_at) values(?,?,?)",(n,f'P{n}','x'))
                    pid=c.execute('select id from players where aoe_user_id=?',(n,)).fetchone()[0]
                    c.execute("insert into match_players(id,match_id,player_id,player_number,civ_id,elo_start,winner,team_id,analysis_version) values(?,1,?,?,1,1500,1,?,'test')",(n,pid,n,1 if n<=4 else 2))
            reader=Database(db.db_path)
            try: summary=game_summary(reader.game_summary_rows(1))
            finally: reader.close()
            self.assertEqual([p['player_number'] for p in summary['roster']],list(range(1,9)))

    def test_tables_have_participant_columns_and_tooltip_explains_diff(self):
        view=MatchSummaryView()
        view.set_summary({'played_at':'2026-01-01','map_name':'Arabia','duration_ms':900000,'match_type':'1v1','is_rated':1,
            'roster':[{'player_number':1,'current_name':'A','civ_name':'Britons','elo_start':1500},{'player_number':2,'current_name':'B','civ_name':'Franks','elo_start':1550}],
            'research':[{'name':'Feudal Age','players':[{'clicked':{'value':60000,'median':70000,'diff':-10000,'elo_band':(1200,1800),'n':5},'finished':{'value':None,'median':None,'diff':None,'elo_band':None,'n':0}},{'clicked':{'value':None,'median':None,'diff':None,'elo_band':None,'n':0},'finished':{'value':None,'median':None,'diff':None,'elo_band':None,'n':0}}]}],
            'farms':[],'units':[{'number':1,'name':'A','entries':[{'epoch_name':'Castle Age','rank':1,'unit_name':'Knight'}]},{'number':2,'name':'B','entries':[]}],
            'apm':[{'metric':'apm_median','players':[{'value':{'value':50,'median':55,'diff':-5,'elo_band':(1200,1800),'n':4}},{'value':{'value':None,'median':None,'diff':None,'elo_band':None,'n':0}}]},
                  {'metric':'apm_efficiency','players':[{'value':{'value':0.723,'median':0.711,'diff':0.012,'elo_band':(1200,1800),'n':4}},{'value':{'value':0.5,'median':None,'diff':None,'elo_band':(1250,1850),'n':0}}]}]})
        self.assertEqual(view.tables['research'].columnCount(),5)
        self.assertIn('P2 B',view.tables['research'].horizontalHeaderItem(2).text())
        tooltip=view.tables['research'].item(0,1).toolTip()
        self.assertIn('Actual minus rated player-game median',tooltip)
        self.assertIn('inclusive replay-derived starting Elo 1200–1800',tooltip)
        self.assertIn('n=5',tooltip)
        self.assertEqual(view.tables['units'].columnCount(),4)
        self.assertEqual(view.tables['units'].item(0,3).text(),'—')
        efficiency=view.tables['apm'].item(1,1)
        self.assertEqual(efficiency.text(),'72.3% (+1.2 pp)')
        self.assertIn('median 71.1%',efficiency.toolTip())
        self.assertIn('percentage points',efficiency.toolTip())

    def test_summary_sorts_timings_and_numeric_farm_and_rank_values(self):
        view=MatchSummaryView()
        metric=lambda value: {'value':value,'median':value+100,'diff':-100,'elo_band':(1200,1800),'n':2}
        view.set_summary({'played_at':'2026','map_name':'Arabia','duration_ms':1000,'match_type':'team','is_rated':1,
            'roster':[{'player_number':1,'current_name':'A','civ_name':'Britons','elo_start':1500}],
            'research':[{'name':'Later','players':[{'clicked':metric(2000),'finished':metric(3000)}]}, {'name':'Earlier','players':[{'clicked':metric(1000),'finished':metric(1500)}]}],
            'farms':[{'number':10,'players':[{'timing':metric(2000)}]}, {'number':2,'players':[{'timing':metric(1000)}]}],
            'units':[{'number':1,'name':'A','entries':[{'epoch_name':'Castle Age','rank':10,'unit_name':'Knight'},{'epoch_name':'Castle Age','rank':2,'unit_name':'Monk'}]}],
            'apm':[]})
        research=view.tables['research']; research.sortItems(1)
        self.assertEqual(research.item(0,0).text(),'Earlier')
        farms=view.tables['farms']; farms.sortItems(0)
        self.assertEqual(farms.item(0,0).text(),'Farm 2')
        units=view.tables['units']; units.sortItems(1)
        self.assertEqual(units.item(0,1).text(),'2')

if __name__=='__main__': unittest.main()
