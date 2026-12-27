import unittest
from dataclasses import dataclass
from aoe2_replay.ui.shared.formatting import format_time, format_delta
from aoe2_replay.analytics.analytics import batches, apm_buckets, farm_win_loss, farm_value, farm_batch_winrates, farm_win_loss_values, research_quartiles, elo_bracket_groups
from aoe2_replay.storage.reader import Match, Person

@dataclass
class Game:
    match_id: int
    played_at: str
    value: int | None

class AnalyticsTests(unittest.TestCase):
    def test_chronological_batches_and_missing_samples(self):
        games=[Game(4,'2026-01-04',None), Game(2,'2026-01-02',20), Game(1,'2026-01-01',10), Game(3,'2026-01-03',30)]
        result=batches(games,3,lambda g:g.value)
        self.assertEqual([(b.games,b.n,b.value) for b in result],[(3,3,20)])
        self.assertEqual(batches(games,100,lambda g:g.value)[0].n,3)
    def test_time_formats(self):
        self.assertEqual(format_time(61000),'01:01')
        self.assertEqual(format_time(3661000),'1:01:01')
        self.assertEqual(format_time(None),'—')
        self.assertEqual(format_delta(-84000),'-1m 24s')
    def test_invalid_batch_size(self):
        with self.assertRaises(ValueError): batches([],0,lambda x:x)
    def test_batch_date_range_and_correlation_missing_values(self):
        games=[Game(1,'2026-03-01',100),Game(2,'2026-03-11',None)]
        batch=batches(games,2,lambda g:g.value)[0]
        self.assertEqual((batch.start_date,batch.end_date,batch.n),('2026-03-01','2026-03-01',1))
        def match(mid,apm,winner):
            return Match(mid,mid,'2026-01-01',1000,'Arabia',Person('p','c',None,winner),apm=apm)
        ms=[match(1,{'eapm_median':54,'apm_median':60},1),match(2,{'eapm_median':55,'apm_median':65},0),match(3,{'eapm_median':65},None),match(4,{'eapm_median':75},1)]
        self.assertEqual(apm_buckets(ms,'eapm'),[('< 55',1,100.0),('55–<65',1,0.0),('65–<75',0,None),('≥ 75',1,100.0)])
        self.assertEqual(farm_win_loss(ms,1),(None,0,None,0))
    def test_apm_bucket_boundaries_and_farm_average_winloss(self):
        def game(mid,date,farm,winner,eapm):
            return Match(mid,mid,date,1000,'Arabia',Person('p','c',None,winner),farms=farm,apm={'eapm_median':eapm})
        games=[game(1,'2026-01-03',{1:12000,2:18000},1,55),game(2,'2026-01-01',{1:14000},0,65),game(3,'2026-01-02',{2:16000},1,75)]
        self.assertEqual(farm_value(games[0],None),15000)
        self.assertEqual(farm_win_loss_values(games,None),(15500,2,14000,1))
        self.assertEqual([(b.start_date,b.end_date,b.n,b.value) for b in farm_batch_winrates(games,2,None)], [('2026-01-01','2026-01-02',2,50.0),('2026-01-03','2026-01-03',1,100.0)])
        self.assertEqual(apm_buckets(games,'eapm'),[('< 55',0,None),('55–<65',1,100.0),('65–<75',1,0.0),('≥ 75',1,100.0)])
    def test_interleaved_missing_metrics_form_independent_full_and_partial_cohorts(self):
        games=[]
        apm_values=[10,None,30,40,None,60,70,None,90,100]
        research_values=[None,2,3,None,5,6,None,8,9,10]
        farm_values=[1000,None,3000,4000,None,6000,7000,None,9000,10000]
        outcomes=[1,1,None,0,1,None,1,0,None,1]
        for i in range(10):
            games.append(Match(i+1,i+1,f'2026-04-{i+1:02d}',1000,'Arabia',Person('p','c',None,outcomes[i]),farms=({1:farm_values[i]} if farm_values[i] is not None else {}),apm={'apm_median':apm_values[i],'eapm_median':apm_values[8-i]},researches=([{'tech_name':'Wheelbarrow','clicked_at_ms':research_values[i]}] if research_values[i] is not None else [])))
        apm=batches(games,3,lambda g:g.apm['apm_median'])
        research=batches(games,3,lambda g:next((r['clicked_at_ms'] for r in g.researches),None))
        self.assertEqual([(b.start_date,b.end_date,b.games,b.n) for b in apm],[('2026-04-01','2026-04-04',3,3),('2026-04-06','2026-04-09',3,3),('2026-04-10','2026-04-10',1,1)])
        self.assertEqual([(b.start_date,b.end_date,b.games,b.n) for b in research],[('2026-04-02','2026-04-05',3,3),('2026-04-06','2026-04-09',3,3),('2026-04-10','2026-04-10',1,1)])
        farm=farm_batch_winrates(games,3,1)
        self.assertEqual([(b.start_date,b.end_date,b.games,b.n,b.value) for b in farm],[('2026-04-01','2026-04-04',3,2,50.0),('2026-04-06','2026-04-09',3,1,100.0),('2026-04-10','2026-04-10',1,1,100.0)])
    def test_research_quartiles_ties_null_repeats_and_negative_difference(self):
        games=[]
        values=[(100,1),(100,0),(200,1),(300,0),(400,1),(500,0),(None,1)]
        for i,(timing,winner) in enumerate(values):
            rows=[]
            if timing is not None:
                rows=[{'tech_id':9,'tech_name':'Wheelbarrow','category':'eco','clicked_at_ms':timing,'finished_at_ms':timing+1000},
                      {'tech_id':9,'tech_name':'Wheelbarrow','category':'eco','clicked_at_ms':timing+20,'finished_at_ms':timing+1020},
                      {'tech_id':9,'tech_name':'Wheelbarrow','category':'age','clicked_at_ms':999,'finished_at_ms':999}]
                if i==0: rows.append({'tech_id':9,'tech_name':'Wheelbarrow Alt','category':'eco','clicked_at_ms':40,'finished_at_ms':1040})
            games.append(Match(i+1,i+1,f'2026-05-{i+1:02d}',1000,'Arabia',Person('p','c',None,winner),researches=rows))
        buckets,stats=research_quartiles(games,9,'eco','clicked_at_ms','Wheelbarrow')
        self.assertEqual([(b.low_ms,b.high_ms,b.n) for b in buckets],[(110,110,2),(210,210,1),(310,410,2),(510,510,1)])
        self.assertEqual(stats,(210,3,310,3))
        alt,alt_stats=research_quartiles(games,9,'eco','clicked_at_ms','Wheelbarrow Alt'); self.assertEqual([(b.low_ms,b.n) for b in alt],[(40,1)]); self.assertEqual(alt_stats,(40,1,None,0))
        finished,_=research_quartiles(games,9,'eco','finished_at_ms','Wheelbarrow')
        self.assertTrue(all(b.low_ms>=1100 for b in finished))
        empty,_=research_quartiles(games,404,'eco','clicked_at_ms'); self.assertEqual(empty,[])
        tied=[Match(i+1,i+1,f'2026-06-{i+1:02d}',1000,'Arabia',Person('p','c',None,1),researches=[{'tech_id':1,'tech_name':'X','category':'eco','clicked_at_ms':10 if i<8 else i*10}]) for i in range(10)]
        tie_buckets,_=research_quartiles(tied,1,'eco','clicked_at_ms')
        self.assertEqual([b.label.split()[0] for b in tie_buckets],['Q1','Q4'])

    def test_elo_brackets_boundaries_and_unrated_omitted(self):
        games=[Match(i,i,'2026-01-01',1000,'Arabia',Person('p','c',elo,1),apm={'apm_median':i}) for i,elo in enumerate((999,1000,1199,1200,1400,1600,1800,2000,None),1)]
        groups=elo_bracket_groups(games,lambda g:g.apm['apm_median'])
        self.assertEqual([(g['label'],g['n']) for g in groups],[('< 1000',1),('1000–1200',2),('1200–1400',1),('1400–1600',1),('1600–1800',1),('1800–2000',1),('2000+',1)])
        self.assertNotIn(9,[g['value'] for g in groups if g['value'] is not None])

    def test_tied_match_perspectives_have_stable_chronology_for_batches_and_winrate(self):
        games=[Match(8,30,'2026-07-02',1000,'Arabia',Person('p3','c',None,1),farms={1:3000}),
               Match(7,22,'2026-07-01',1000,'Arabia',Person('p2','c',None,0),farms={1:2000}),
               Match(7,21,'2026-07-01',1000,'Arabia',Person('p1','c',None,1),farms={1:1000})]
        newest=list(reversed(games))
        def compact(source):
            bs=batches(source,2,lambda m:m.farms.get(1))
            wr=farm_batch_winrates(source,2,1)
            return [(b.games,b.n,b.value,b.start_date,b.end_date) for b in bs],[(b.games,b.n,b.value) for b in wr]
        self.assertEqual(compact(games),compact(newest))
        self.assertEqual(compact(games)[0][0][2],1500)
