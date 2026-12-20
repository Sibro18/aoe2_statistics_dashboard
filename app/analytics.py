"""Pure calculations for replay histories."""
from dataclasses import dataclass
from statistics import median
from typing import Callable, Iterable, TypeVar

T = TypeVar('T')

@dataclass(frozen=True)
class Batch:
    index: int
    games: int
    n: int
    value: float | None
    start_date: str = ''
    end_date: str = ''


@dataclass(frozen=True)
class ResearchQuartile:
    label: str
    low_ms: int
    high_ms: int
    n: int
    wins: int
    winrate: float | None


def batches(matches: Iterable[T], size: int, value: Callable[[T], float | None]) -> list[Batch]:
    if size < 1:
        raise ValueError('Batch size must be positive')
    # Each metric owns its cohort: missing values must not consume a batch slot.
    ordered = sorted((m for m in matches if value(m) is not None), key=_chronology_key)
    result = []
    for i in range(0, len(ordered), size):
        chunk = ordered[i:i + size]
        values = [value(m) for m in chunk]
        dates = [m.played_at[:10] for m in chunk if m.played_at]
        result.append(Batch(len(result) + 1, len(chunk), len(values), median(values) if values else None,
                            min(dates) if dates else '', max(dates) if dates else ''))
    return result


def _chronology_key(match):
    # Keep participant perspectives from the same replay stable, even if the
    # UI's display order was reversed. Older fixtures may not expose mp.id.
    return (match.played_at or '', match.match_id, getattr(match, 'match_player_id', 0) or 0)


def format_time(ms: float | None) -> str:
    if ms is None:
        return '—'
    seconds = int(ms // 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


def format_delta(ms: float | None) -> str:
    if ms is None:
        return '—'
    seconds = round(abs(ms) / 1000)
    sign = '+' if ms > 0 else '-' if ms < 0 else ''
    minutes, seconds = divmod(seconds, 60)
    return f'{sign}{minutes}m {seconds:02d}s' if minutes else f'{sign}{seconds}s'


def farm_win_loss(matches, farm_no):
    wins = [m.farms[farm_no] for m in matches if m.player.winner == 1 and farm_no in m.farms]
    losses = [m.farms[farm_no] for m in matches if m.player.winner == 0 and farm_no in m.farms]
    return median(wins) if wins else None, len(wins), median(losses) if losses else None, len(losses)


def apm_buckets(matches, metric):
    """Return fixed eAPM/APM bins (low-inclusive, upper-exclusive)."""
    keys = {'eapm': 'eapm_median', 'apm': 'apm_median'}
    edges = [0, 55, 65, 75, float('inf')]
    labels = ['< 55', '55–<65', '65–<75', '≥ 75']
    result=[]
    for i,label in enumerate(labels):
        sample=[m for m in matches if m.apm.get(keys[metric]) is not None and
                edges[i] <= m.apm[keys[metric]] < edges[i+1]]
        known=[m for m in sample if m.player.winner in (0,1)]
        result.append((label, len(known), sum(m.player.winner == 1 for m in known)/len(known)*100 if known else None))
    return result


def win_loss_metric(matches, key):
    wins=[m.apm[key] for m in matches if m.player.winner == 1 and m.apm.get(key) is not None]
    losses=[m.apm[key] for m in matches if m.player.winner == 0 and m.apm.get(key) is not None]
    return median(wins) if wins else None, len(wins), median(losses) if losses else None, len(losses)


def farm_value(match, farm_no):
    if farm_no is not None:
        return match.farms.get(farm_no)
    values = list(match.farms.values())
    return sum(values) / len(values) if values else None


def farm_batch_winrates(matches, size, farm_no):
    """Chronological winrate batches; n counts observed timing + known outcomes."""
    result=[]
    cohort=sorted((m for m in matches if farm_value(m,farm_no) is not None),key=_chronology_key)
    for batch in batches(cohort, size, lambda m: farm_value(m, farm_no)):
        chunk=cohort[(batch.index-1)*size:batch.index*size]
        known=[m for m in chunk if m.player.winner in (0,1)]
        rate=(sum(m.player.winner==1 for m in known)/len(known)*100) if known else None
        result.append(Batch(batch.index,batch.games,len(known),rate,batch.start_date,batch.end_date))
    return result


def farm_win_loss_values(matches, farm_no):
    wins=[farm_value(m,farm_no) for m in matches if m.player.winner == 1 and farm_value(m,farm_no) is not None]
    losses=[farm_value(m,farm_no) for m in matches if m.player.winner == 0 and farm_value(m,farm_no) is not None]
    return median(wins) if wins else None,len(wins),median(losses) if losses else None,len(losses)


def research_quartiles(matches, tech_id, category, timing, tech_name=None):
    """Tie-preserving quartile buckets from one median timing per match.

    Only valid timing observations with a known outcome enter buckets. Repeated
    researches for the selected technology are reduced to a per-match median.
    Tied timings stay together, so small or heavily tied samples may yield fewer
    than four non-empty buckets.
    """
    observations=[]; win_values=[]; loss_values=[]
    for match in matches:
        rows=[r for r in match.researches if r.get('tech_id')==tech_id and
              (tech_name is None or r.get('tech_name')==tech_name) and
              (category is None or r.get('category')==category) and r.get(timing) is not None]
        if not rows or match.player.winner not in (0,1): continue
        value=median([r[timing] for r in rows])
        observations.append((value,match.player.winner))
        (win_values if match.player.winner else loss_values).append(value)
    observations.sort(key=lambda x:x[0])
    groups=[]
    for value,outcome_value in observations:
        if not groups or groups[-1][0]!=value: groups.append([value,[]])
        groups[-1][1].append(outcome_value)
    # Assign whole tie groups to approximately equal sized quartiles.
    buckets={}
    if groups:
        total=len(observations); cumulative=0; group_index=0
        for value,outcomes in groups:
            target=min(3,(cumulative*4)//max(total,1))
            buckets.setdefault(target,[]).append((value,outcomes)); cumulative+=len(outcomes); group_index+=1
    result=[]
    for i,bucket in sorted(buckets.items()):
        values=[v for v,outs in bucket for _ in outs]; wins=sum(sum(outs) for _,outs in bucket); n=len(values)
        low,high=min(values),max(values); label=f'Q{i+1} {format_time(low)}–{format_time(high)}'
        result.append(ResearchQuartile(label,low,high,n,wins,wins/n*100 if n else None))
    return result, (median(win_values) if win_values else None,len(win_values),median(loss_values) if loss_values else None,len(loss_values))


ELO_BRACKETS = ((None, 1000, '< 1000'), (1000, 1200, '1000–1200'),
                (1200, 1400, '1200–1400'), (1400, 1600, '1400–1600'),
                (1600, 1800, '1600–1800'), (1800, 2000, '1800–2000'),
                (2000, None, '2000+'))


def elo_bracket_groups(matches, value):
    """Group valid metric samples by starting Elo; unrated records are omitted."""
    results=[]
    for low, high, label in ELO_BRACKETS:
        sample=[]
        for match in matches:
            elo=match.player.elo
            metric=value(match)
            if elo is None or metric is None:
                continue
            if (low is None and elo < high) or (high is None and elo >= low) or (low is not None and high is not None and low <= elo < high):
                sample.append(metric)
        if sample:
            results.append({'label':label,'n':len(sample),'value':median(sample)})
        else:
            results.append({'label':label,'n':0,'value':None})
    return results
