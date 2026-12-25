"""Spawn-safe child-process database and analysis jobs."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from dataclasses import asdict
from pathlib import Path
from statistics import median
from PySide6.QtCore import QObject, Signal
from aoe2_replay.storage.reader import Database, Filters, Match, Person
from aoe2_replay.analytics.analytics import batches, farm_batch_winrates, farm_value, farm_win_loss_values, apm_buckets, win_loss_metric, format_time, research_quartiles, elo_bracket_groups
from aoe2_replay.analytics.match_summary import game_summary


def _match_dict(match):
    return asdict(match)


def _match_columns(m):
    result={1:'WIN',0:'LOSS',None:'UNKNOWN'}.get(m.player.winner,'UNKNOWN')
    opponent_elos=tuple(sorted(o.elo for o in m.opponents if o.elo is not None))
    return [
        {'text':m.played_at,'sort':m.played_at},m.player.name,
        {'text':m.player.elo if m.player.elo is not None else 'Unrated','sort':m.player.elo},
        {'text':format_time(m.duration_ms),'sort':m.duration_ms},m.map_name,
        f"{m.player.civ} vs "+(', '.join(o.civ for o in m.opponents) or 'Unknown'),
        {'text':', '.join(str(o.elo) if o.elo is not None else 'Unrated' for o in m.opponents) or 'Unknown','sort':opponent_elos if opponent_elos else None},
        {'text':result,'sort':m.player.winner},
    ]


def match_from_dict(data):
    data=dict(data); data['player']=Person(**data['player']); data['opponents']=[Person(**p) for p in data['opponents']]
    return Match(**data)


def child_job(db_path, operation, payload):
    """Top-level spawn target. Opens any database read-only and closes it here."""
    if operation == 'players':
        db=Database(db_path)
        try: return [dict(row) for row in db.players()]
        finally: db.close()
    if operation == 'game_summary':
        db=Database(db_path)
        try: return game_summary(db.game_summary_rows(payload['match_id']))
        finally: db.close()
    if operation == 'matches':
        db=Database(db_path)
        try:
            fs=payload['filters']; matches=db.matches(Filters(**fs))
            return [_match_dict(m) for m in matches]
        finally: db.close()
    if operation == 'games':
        db=Database(db_path)
        try: return db.game_list_rows(Filters(**payload['filters']))
        finally: db.close()
    if operation == 'options':
        db=Database(db_path)
        try:
            matches=db.matches(Filters(payload['player_id']))
            return {'maps':sorted({m.map_name for m in matches},key=str.casefold),
                    'civs':sorted({m.player.civ for m in matches},key=str.casefold),
                    'opponents':sorted({m.opponent_civ for m in matches},key=str.casefold)}
        finally: db.close()
    if operation == 'research_options':
        db=Database(db_path)
        try:
            base=Filters(**payload['filters'])
            unit_scope=Filters(**{**base.__dict__,'unit_name':None,'unit_rank':payload.get('suggestion_rank')})
            unit_matches=db.matches(unit_scope,include_research=False)
            scoped=Filters(**{**base.__dict__,'unit_name':payload.get('unit_name')})
            tech_matches=db.matches(scoped,include_research=True)
            units=sorted({u['unit_name'] for m in unit_matches for u in m.units
                          if base.unit_epoch is None or u.get('epoch_name')==base.unit_epoch
                          if base.unit_rank is None or u.get('rank')==1 or base.unit_rank==3 and u.get('rank') in (1,2,3)},key=str.casefold)
            techs=sorted({(r['tech_id'],r['tech_name'],r['category']) for m in tech_matches for r in m.researches},key=lambda x:(x[1].casefold(),x[2],x[0]))
            return {'units':units,'techs':techs}
        finally: db.close()
    if operation == 'analytics':
        db=Database(db_path)
        try:
            filters=Filters(**payload['filters']); matches=db.matches(filters,include_research=False)
            if payload['kind']=='research':
                by_id={m.match_player_id:m for m in matches}
                for row in db.selected_research(filters.player_id,payload['tech_id']):
                    match=by_id.get(row['match_player_id'])
                    if match is not None: match.researches.append(dict(row))
        finally: db.close()
        kind=payload['kind']; size=payload['size']
        if kind == 'farm':
            number=payload['farm_no']; metric=lambda m:farm_value(m,number)
            stats={n:(median([m.farms[n] for m in matches if n in m.farms]) if any(n in m.farms for m in matches) else None,sum(n in m.farms for m in matches)) for n in range(1,16)}
            return {'trend':[asdict(b) for b in batches(matches,size,metric)],'brackets':elo_bracket_groups(matches,metric),'winrate':[asdict(b) for b in farm_batch_winrates(matches,size,number)],'winloss':farm_win_loss_values(matches,number),'farm_stats':stats}
        if kind == 'apm':
            keys=payload['metrics']
            series={k:[asdict(b) for b in batches([m for m in matches if m.apm.get(k) is not None],size,lambda m:m.apm[k]*(100 if k=='apm_efficiency' else 1))] for k in keys}
            table_rows=[]
            for m in matches:
                metric=[m.apm.get(k) for k in ('apm_min','apm_median','apm_max','eapm_min','eapm_median','eapm_max')]
                eff=m.apm.get('apm_efficiency'); table_rows.append(_match_columns(m)+[v if v is not None else '—' for v in metric]+[round(eff*100,1) if eff is not None else '—'])
            bracket_series={k:elo_bracket_groups(matches,lambda m,key=k:None if m.apm.get(key) is None else m.apm[key]*(100 if key=='apm_efficiency' else 1)) for k in keys}
            return {'series':series,'brackets':bracket_series,'buckets':apm_buckets(matches,payload['bucket']),'winloss':{k:win_loss_metric(matches,k) for k in ('apm_median','eapm_median')},'table_rows':table_rows}
        if kind == 'research':
            tech=payload['tech']; tech_id=payload['tech_id']; category=payload.get('category'); key=payload['timing']
            def value(m):
                values=[r[key] for r in m.researches if r.get('tech_name')==tech and (category is None or r.get('category')==category) and r.get(key) is not None]
                return median(values) if values else None
            groups=[asdict(b) for b in batches(matches,size,value)]
            quartiles,winloss=research_quartiles(matches,tech_id,category,key,tech)
            rows=[_match_columns(m)+[{'text':format_time(r.get(k)),'sort':r.get(k)} for k in ('clicked_at_ms','started_at_ms','finished_at_ms')] for m in matches for r in m.researches if r.get('tech_name')==tech and (category is None or r.get('category')==category)]
            return {'trend':groups,'brackets':elo_bracket_groups(matches,value),'table_rows':rows,'quartiles':[asdict(q) for q in quartiles],'winloss':winloss}
        return {'empty':True}
    raise ValueError(f'Unknown child job: {operation}')


class JobSignals(QObject):
    complete=Signal(str,int,object,object)


class JobRunner:
    def __init__(self, parent=None, max_workers=1, executor=None):
        self.signals=JobSignals(parent)
        self.executor=executor or ProcessPoolExecutor(max_workers=max_workers,mp_context=multiprocessing.get_context('spawn'))
        self.generations={}; self.closed=False; self.pending={}
    def submit(self, db_path, operation, payload, channel='main'):
        if self.closed: return None
        generation=self.generations.get(channel,0)+1; self.generations[channel]=generation
        previous=self.pending.get(channel)
        if previous is not None: previous.cancel()
        future=self.executor.submit(child_job,str(Path(db_path).resolve()),operation,payload); self.pending[channel]=future
        def done(f):
            if self.pending.get(channel) is f: self.pending.pop(channel,None)
            try: result=f.result(); error=None
            except BaseException as exc: result=None; error=f'{type(exc).__name__}: {exc}'
            if not self.closed and self.generations.get(channel)==generation: self.signals.complete.emit(channel,generation,result,error)
        future.add_done_callback(done)
        return generation
    def invalidate(self, channels):
        for channel in channels:
            self.generations[channel]=self.generations.get(channel,0)+1
            future=self.pending.pop(channel,None)
            if future is not None: future.cancel()
    def close(self):
        self.closed=True
        for f in tuple(self.pending.values()): f.cancel()
        self.executor.shutdown(wait=False,cancel_futures=True)
