"""Collect replay files matching database-level anomaly checks into data/anomalies."""
from __future__ import annotations
import argparse
import shutil
import sqlite3
from pathlib import Path
import sys

ROOT = Path.cwd()
from aoe2_replay.replay.analyzers import analyze
from aoe2_replay.replay.loader import load_replay

from aoe2_replay.storage.writer import DEFAULT_DB
DEFAULT_SOURCE = ROOT / 'replays'
DEFAULT_OUT = ROOT / 'data/anomalies'
AGE_LIMITS = {'Feudal Age': 330_000, 'Castle Age': 720_000, 'Imperial Age': 1_080_000}
# Conservative duration thresholds for identifying a potentially missing transition.
AGE_EXPECTED_BY = {'Feudal Age': 780_000, 'Castle Age': 1_200_000, 'Imperial Age': 1_800_000}


def duration(ms):
    return f'{ms // 60000}:{(ms // 1000) % 60:02d}'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db', type=Path, default=DEFAULT_DB)
    ap.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    ap.add_argument('--out', type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(Path(args.db).expanduser().resolve().as_uri() + '?mode=ro', uri=True)
    con.execute('PRAGMA query_only=ON')
    con.row_factory = sqlite3.Row
    matches = con.execute('SELECT * FROM matches').fetchall()
    anomalies = {}
    for m in matches:
        reasons = []
        if m['duration_ms'] < 780_000:
            reasons.append(f'Short/abandoned match: {m["duration_ms"]} ms (<780000)')
        # standard_rules is not persisted in this database; initial_age is only a partial proxy.
        if m['initial_age'] == 'dark':
            players = con.execute("SELECT mp.id AS mpid, p.current_name FROM match_players mp JOIN players p ON p.id=mp.player_id WHERE mp.match_id=?", (m['id'],)).fetchall()
            for player in players:
                rows = con.execute("SELECT tech_name, clicked_at_ms, finished_at_ms FROM researches WHERE match_player_id=? AND category='age'", (player['mpid'],)).fetchall()
                present = {r['tech_name'] for r in rows}
                for row in rows:
                    name = row['tech_name']
                    if name not in AGE_LIMITS:
                        continue
                    who = f"player {player['current_name']}"
                    if row['finished_at_ms'] is None and (row['clicked_at_ms'] is not None or m['duration_ms'] >= AGE_EXPECTED_BY[name]):
                        why = 'clicked without recorded completion' if row['clicked_at_ms'] is not None else f'no recorded completion in {duration(m["duration_ms"])} match (screening threshold {duration(AGE_EXPECTED_BY[name])})'
                        reasons.append(f'{who}, {name}: NULL finished_at_ms ({why})')
                    elif row['finished_at_ms'] is not None and row['finished_at_ms'] < AGE_LIMITS[name]:
                        reasons.append(f'{who}, {name}: early timestamp {row["finished_at_ms"]} ms (<{AGE_LIMITS[name]}; screening threshold, verify replay evidence)')
                for name, threshold in AGE_EXPECTED_BY.items():
                    if m['duration_ms'] >= threshold and name not in present:
                        reasons.append(f"player {player['current_name']}, {name}: no age research row in {duration(m['duration_ms'])} match (potential omission only; standard_rules unavailable)")
        for p in con.execute('''SELECT p.current_name, a.apm_median, a.eapm_median FROM match_players mp
            JOIN players p ON p.id=mp.player_id LEFT JOIN apm a ON a.match_player_id=mp.id WHERE mp.match_id=?''', (m['id'],)):
            if p['apm_median'] is None or p['eapm_median'] is None:
                reasons.append(f'Missing APM data: {p["current_name"]} apm_median={p["apm_median"]}, eapm_median={p["eapm_median"]}')
        if reasons:
            anomalies[m['id']] = (m, reasons)
    # Match source files by recorded basename, with recursive fallback.
    source_index = {}
    source_files = list(args.source.rglob('*.aoe2record'))
    for f in source_files:
        source_index.setdefault(f.name, []).append(f)
    imported_names = {m['file_name'] for m in matches}
    unimported = sorted(f for f in source_files if f.name not in imported_names)
    imported_uuids = {m['match_uuid'] for m in matches}
    source_results = []
    for path in unimported:
        try:
            perspectives = load_replay(path)
            replay = perspectives[0]
            if replay.match_uuid in imported_uuids:
                source_results.append((path, replay.match_uuid, 'duplicate UUID already imported', []))
                continue
            findings = []
            for perspective in perspectives:
                result = analyze(perspective)
                if perspective.duration_ms < 780_000:
                    findings.append(f'Short/abandoned match: {perspective.duration_ms} ms')
                if perspective.duration_ms >= 60_000 and (result.apm.apm_median is None or result.apm.eapm_median is None):
                    findings.append(f'Missing APM despite >=60s duration for {perspective.target_player.name}')
                if perspective.initial_age == 'dark':
                    for row in result.researches:
                        if row.category != 'age' or row.tech_name not in AGE_LIMITS:
                            continue
                        if row.finished_at_ms is None and (row.clicked_at_ms is not None or perspective.duration_ms >= AGE_EXPECTED_BY[row.tech_name]):
                            findings.append(f'{perspective.target_player.name}, {row.tech_name}: NULL finish')
                        elif row.finished_at_ms is not None and row.finished_at_ms < AGE_LIMITS[row.tech_name]:
                            findings.append(f'{perspective.target_player.name}, {row.tech_name}: early timestamp {row.finished_at_ms} ms')
            if findings:
                dest = args.out / path.name
                if path.resolve() != dest.resolve(): shutil.copy2(path, dest)
                status = 'decoded; anomalous; copied'
            else:
                status = 'decoded; no requested anomaly found'
            source_results.append((path, replay.match_uuid, status, findings))
        except Exception as exc:
            source_results.append((path, 'unknown', f'{type(exc).__name__}: {exc}', []))
    lines = ['# Replay anomaly report', '', f'Database: `{args.db}`', f'Matches in database: {len(matches)}', f'Matches flagged: {len(anomalies)}', '',
      'Age checks are conditional: this DB does not store `standard_rules`, so initial Dark Age is only a proxy. Timing limits and duration thresholds are screening signals for replay review, not proof of an impossible event or a missing transition. NULL completions are flagged when clicked, or when duration crosses the conservative thresholds (Feudal 13:00, Castle 20:00, Imperial 30:00). Missing age rows are potential omissions, not proof that the age was reached.', '',
      '| Filename | match_uuid | game_build | duration | exact anomaly triggered | Copy |', '|---|---|---:|---:|---|---|']
    copied=0; missing=0
    for mid, (m, reasons) in sorted(anomalies.items(), key=lambda x: x[1][0]['file_name'].casefold()):
        sources=source_index.get(m['file_name'], []); target='—'
        if len(sources) == 1:
            source=sources[0]
            dest=args.out/source.name
            if source.resolve()!=dest.resolve(): shutil.copy2(source,dest)
            target=f'copied to `{dest.name}`'; copied+=1
        elif len(sources) > 1:
            target=f'ambiguous basename ({len(sources)} source files); not copied'; missing+=1
        else:
            target='source file not found'; missing+=1
        desc='<br>'.join(r.replace('|','\\|') for r in reasons)
        lines.append(f'| `{m["file_name"]}` | `{m["match_uuid"]}` | {m["game_build"]} | {duration(m["duration_ms"])} ({m["duration_ms"]} ms) | {desc} | {target} |')
    lines += ['', f'Copied/source-present: {copied}; source-missing: {missing}.', '', '## Notes', '', '- A missing `match_players.replay_slot` also means database rows cannot verify strict event attribution from storage alone.', f'- Source scan found {len(source_files)} recordings; {len(unimported)} have no matching imported filename. Each was decoded or its exact loader exception recorded below.'
    ]
    if unimported:
        lines += ['', '## Source recordings absent from database', '', '| Filename | Decoded match_uuid | Result | Anomaly details |', '|---|---|---|---|']
        for path, match_uuid, status, findings in source_results:
            details = '<br>'.join(findings) if findings else '—'
            lines.append(f'| `{path}` | `{match_uuid}` | {status} | {details} |')
    evidence = args.out / 'evidence.md'
    if evidence.exists():
        lines += ['', evidence.read_text(encoding='utf-8').strip()]
    (args.out/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(f'Flagged {len(anomalies)} matches; copied {copied}; missing source {missing}; report {args.out / "report.md"}')
    con.close()

if __name__ == '__main__': main()
