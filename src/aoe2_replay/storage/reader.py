"""Read-only access to schema 7 and schema 8 databases."""
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3

@dataclass
class Person:
    name: str
    civ: str
    elo: int | None
    winner: int | None
    team_id: int | None = None

@dataclass
class Match:
    match_id: int
    match_player_id: int
    played_at: str
    duration_ms: int | None
    map_name: str
    player: Person
    match_type: str = 'undefined'
    opponents: list[Person] = field(default_factory=list)
    farms: dict[int, int] = field(default_factory=dict)
    apm: dict = field(default_factory=dict)
    researches: list[dict] = field(default_factory=list)
    units: list[dict] = field(default_factory=list)

    @property
    def opponent_civ(self):
        if len(self.opponents) == 1:
            return self.opponents[0].civ
        return 'Multiple / Team' if len(self.opponents) > 1 else 'Unknown'

@dataclass(frozen=True)
class Filters:
    player_id: int | None
    map_name: str | None = None
    player_civ: str | None = None
    opponent_civ: str | None = None
    descending: bool = True
    match_type: str | None = None
    winner: int | None = None
    duration: str | None = None
    min_elo: int | None = None
    max_elo: int | None = None
    include_unrated: bool = False
    unit_epoch: str | None = None
    unit_name: str | None = None
    unit_rank: int | None = None

class Database:
    def __init__(self, path):
        uri = Path(path).expanduser().resolve().as_uri() + '?mode=ro'
        self.conn = sqlite3.connect(uri, uri=True)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA query_only = ON')
        self.conn.execute('PRAGMA temp_store = MEMORY')
        self.conn.execute('PRAGMA cache_size = -32000')
        try:
            version = self.conn.execute('PRAGMA user_version').fetchone()[0]
            if version not in (7, 8):
                raise ValueError('This database is not SQLite schema 7 or 8')
            self.conn.execute('SELECT id FROM match_players LIMIT 1')
        except Exception:
            self.conn.close()
            raise

    def close(self):
        self.conn.close()

    def players(self):
        has_external = any(row['name']=='aoe_user_id' for row in self.conn.execute('PRAGMA table_info(players)'))
        external = 'p.aoe_user_id' if has_external else 'NULL AS aoe_user_id'
        has_checks = self.conn.execute('PRAGMA user_version').fetchone()[0] >= 8
        checked = 'pc.last_checked_at' if has_checks and has_external else 'NULL'
        join = 'LEFT JOIN profile_checks pc ON pc.aoe_user_id=p.aoe_user_id' if has_checks and has_external else ''
        return list(self._stream(self.conn.execute(f'''SELECT p.id, {external}, p.current_name, count(mp.id) AS games,
            {checked} AS last_checked_at
            FROM players p JOIN match_players mp ON mp.player_id=p.id
            {join}
            GROUP BY p.id ORDER BY games DESC, p.current_name COLLATE NOCASE''')))

    def last_checked_at(self, profile_id):
        if self.conn.execute('PRAGMA user_version').fetchone()[0] < 8:
            return None
        row = self.conn.execute('SELECT last_checked_at FROM profile_checks WHERE aoe_user_id=?',
                                (int(profile_id),)).fetchone()
        return row[0] if row else None

    def game_summary_rows(self, match_id):
        """Return the complete match roster and metric rows through read-only queries."""
        rows = list(self._stream(self.conn.execute('''SELECT mp.id AS mpid, mp.player_number,
            p.aoe_user_id,p.current_name,c.civ_name,mp.elo_start,mp.winner,mp.team_id,m.is_rated
            FROM match_players mp JOIN players p ON p.id=mp.player_id
            JOIN matches m ON m.id=mp.match_id LEFT JOIN civs c ON c.id=mp.civ_id
            WHERE mp.match_id=? ORDER BY mp.player_number''', (match_id,))))
        if not rows:
            return None
        roster=[]
        for row in rows:
            mpid=row['mpid']
            roster.append({**dict(row),
                'farms':[dict(x) for x in self.conn.execute('SELECT farm_no,issued_at_ms FROM farm_timings WHERE match_player_id=? ORDER BY farm_no',(mpid,))],
                'apm':dict(self.conn.execute('SELECT apm_min,apm_median,apm_max,eapm_min,eapm_median,eapm_max,apm_efficiency FROM apm WHERE match_player_id=?',(mpid,)).fetchone() or {}),
                'researches':[dict(x) for x in self.conn.execute('SELECT tech_id,tech_name,category,clicked_at_ms,finished_at_ms FROM researches WHERE match_player_id=? ORDER BY tech_name,clicked_at_ms',(mpid,))],
                'units':[dict(x) for x in self.conn.execute('SELECT epoch_name,rank,unit_name FROM epoch_top_units WHERE match_player_id=? ORDER BY epoch_name,rank',(mpid,))]})
        # Library-wide benchmark player-games, queried in each selected player's
        # inclusive ±300 Elo bracket. Research rows are left as events here and
        # reduced to a per-game median by the pure analytics layer.
        for player in roster:
            elo=player['elo_start']
            player['benchmarks']={'researches':[],'farms':[],'apm':[]}
            if elo is None or not player['is_rated']: continue
            lo,hi=elo-300,elo+300
            player['benchmarks']['researches']=[dict(x) for x in self.conn.execute('''SELECT r.match_player_id,r.tech_id,r.tech_name,r.category,r.clicked_at_ms,r.finished_at_ms
                FROM researches r JOIN match_players mp ON mp.id=r.match_player_id
                JOIN matches m ON m.id=mp.match_id
                WHERE m.is_rated=1 AND mp.elo_start BETWEEN ? AND ?''',(lo,hi))]
            player['benchmarks']['farms']=[dict(x) for x in self.conn.execute('''SELECT f.match_player_id,f.farm_no,f.issued_at_ms
                FROM farm_timings f JOIN match_players mp ON mp.id=f.match_player_id
                JOIN matches m ON m.id=mp.match_id
                WHERE m.is_rated=1 AND mp.elo_start BETWEEN ? AND ?''',(lo,hi))]
            player['benchmarks']['apm']=[dict(x) for x in self.conn.execute('''SELECT mp.id AS match_player_id,a.apm_min,a.apm_median,a.apm_max,a.eapm_min,a.eapm_median,a.eapm_max,a.apm_efficiency
                FROM apm a JOIN match_players mp ON mp.id=a.match_player_id
                JOIN matches m ON m.id=mp.match_id
                WHERE m.is_rated=1 AND mp.elo_start BETWEEN ? AND ?''',(lo,hi))]
        match=self.conn.execute('''SELECT m.played_at,m.duration_ms,m.match_type,m.is_rated,maps.map_name
            FROM matches m LEFT JOIN maps ON maps.id=m.map_id WHERE m.id=?''',(match_id,)).fetchone()
        return {'match_id':match_id,'played_at':match['played_at'],'duration_ms':match['duration_ms'],
                'match_type':match['match_type'],'map_name':match['map_name'],'is_rated':match['is_rated'],'roster':roster}

    def game_list_rows(self, filters: Filters):
        """Return one read-only Games row per selected player-game.

        Team averages are only reported when team IDs identify both sides and
        every player on the side has a stored starting Elo.
        """
        matches = self.matches(filters, include_research=False)
        result = []
        for match in matches:
            roster = [dict(row) for row in self.conn.execute('''SELECT mp.player_id,mp.team_id,mp.elo_start
                FROM match_players mp WHERE mp.match_id=? ORDER BY mp.player_number''', (match.match_id,))]
            sides = {row['team_id'] for row in roster if row['team_id'] is not None}
            known_sides = match.player.team_id is not None and all(row['team_id'] is not None for row in roster) and len(sides) == 2
            own_team = [row for row in roster if known_sides and row['team_id'] == match.player.team_id]
            other_teams = [row for row in roster if known_sides and row['team_id'] != match.player.team_id]
            def average(rows):
                if not rows or any(row['elo_start'] is None for row in rows):
                    return None
                return round(sum(row['elo_start'] for row in rows) / len(rows))
            is_team = match.match_type == 'team'
            own_average = (average(own_team) if known_sides else None) if is_team else match.player.elo
            other_average = (average(other_teams) if known_sides else None) if is_team else (match.opponents[0].elo if len(match.opponents) == 1 else None)
            apm = self.conn.execute('SELECT eapm_median FROM apm WHERE match_player_id=?', (match.match_player_id,)).fetchone()
            result.append({
                'match_id': match.match_id, 'played_at': match.played_at,
                'player': match.player.name, 'player_elo': match.player.elo,
                'duration_ms': match.duration_ms, 'map': match.map_name,
                'result': match.player.winner, 'eapm_median': apm[0] if apm else None,
                'opponent_elo': other_average, 'team_elo': own_average,
                'opponent_team_elo': other_average, 'is_team': is_team,
            })
        return result

    @staticmethod
    def _stream(cursor, chunk_size=256):
        while chunk := cursor.fetchmany(chunk_size):
            yield from chunk

    def matches(self, filters: Filters, *, include_research=True):
        # Filter player, map and civilization in SQL; opponent filtering follows the
        # team-aware participant lookup so multi-opponent matches appear only once.
        sql = '''SELECT m.id AS mid, mp.id AS mpid, m.played_at, m.duration_ms, m.match_type,
                 maps.map_name, p.current_name, c.civ_name, mp.elo_start, mp.winner, mp.team_id
                 FROM match_players mp JOIN matches m ON m.id=mp.match_id
                 JOIN players p ON p.id=mp.player_id LEFT JOIN maps ON maps.id=m.map_id
                 LEFT JOIN civs c ON c.id=mp.civ_id WHERE 1=1'''
        args = []
        if filters.player_id is not None:
            sql += ' AND mp.player_id=?'; args.append(filters.player_id)
        if filters.map_name is not None:
            sql += ' AND maps.map_name=?'; args.append(filters.map_name)
        if filters.player_civ is not None:
            sql += ' AND c.civ_name=?'; args.append(filters.player_civ)
        if filters.match_type is not None:
            sql += ' AND m.match_type=?'; args.append(filters.match_type)
        if filters.winner is not None:
            sql += ' AND mp.winner=?'; args.append(filters.winner)
        if filters.min_elo is not None or filters.max_elo is not None:
            elo=[]; elo_args=[]
            if filters.min_elo is not None: elo.append('mp.elo_start>=?'); elo_args.append(filters.min_elo)
            if filters.max_elo is not None: elo.append('mp.elo_start<=?'); elo_args.append(filters.max_elo)
            sql += ' AND (' + ' AND '.join(elo) + (' OR mp.elo_start IS NULL' if filters.include_unrated else '') + ')'
            args.extend(elo_args)
        if filters.duration == 'short': sql += ' AND m.duration_sec < 1200'
        elif filters.duration == 'medium': sql += ' AND m.duration_sec >= 1200 AND m.duration_sec <= 2100'
        elif filters.duration == 'long': sql += ' AND m.duration_sec > 2100'
        if filters.unit_epoch is not None or filters.unit_name is not None or filters.unit_rank is not None:
            unit=['u.match_player_id=mp.id']; unit_args=[]
            if filters.unit_epoch is not None: unit.append('u.epoch_name=?'); unit_args.append(filters.unit_epoch)
            if filters.unit_name is not None: unit.append('u.unit_name=?'); unit_args.append(filters.unit_name)
            if filters.unit_rank == 1: unit.append('u.rank=1')
            elif filters.unit_rank == 3: unit.append('u.rank IN (1,2,3)')
            sql += ' AND EXISTS (SELECT 1 FROM epoch_top_units u WHERE ' + ' AND '.join(unit) + ')'
            args.extend(unit_args)
        sql += ' ORDER BY m.played_at ' + ('DESC' if filters.descending else 'ASC') + ', mp.id ' + ('DESC' if filters.descending else 'ASC')
        rows = self._stream(self.conn.execute(sql, args))
        matches = [Match(r['mid'], r['mpid'], r['played_at'], r['duration_ms'], r['map_name'] or 'Unknown', Person(r['current_name'], r['civ_name'] or 'Unknown', r['elo_start'], r['winner'], r['team_id']), r['match_type']) for r in rows]
        by_mpid = {m.match_player_id: m for m in matches}
        # Restrict queries to this player, avoiding SQLite's variable limit.
        for r in self._stream(self.conn.execute('''SELECT target.id AS target_id, other.match_id, other.id, other.team_id, p.current_name,
                 c.civ_name, other.elo_start, other.winner FROM match_players target
                 JOIN match_players other ON other.match_id=target.match_id AND other.id<>target.id
                 JOIN players p ON p.id=other.player_id LEFT JOIN civs c ON c.id=other.civ_id
                 WHERE (? IS NULL OR target.player_id=?) ORDER BY target.id, other.player_number''', (filters.player_id, filters.player_id))):
            m = by_mpid.get(r['target_id']) if 'target_id' in r.keys() else None
            if m and (m.player.team_id is None or r['team_id'] is None or m.player.team_id != r['team_id']):
                m.opponents.append(Person(r['current_name'], r['civ_name'] or 'Unknown', r['elo_start'], r['winner'], r['team_id']))
        if filters.opponent_civ is not None:
            matches = [m for m in matches if m.opponent_civ == filters.opponent_civ]
            by_mpid = {m.match_player_id: m for m in matches}
        tables=('farm_timings','apm','researches','epoch_top_units') if include_research else ('farm_timings','apm','epoch_top_units')
        for table in tables:
            for row in self._stream(self.conn.execute(f'SELECT t.* FROM {table} t JOIN match_players mp ON mp.id=t.match_player_id WHERE (? IS NULL OR mp.player_id=?)', (filters.player_id, filters.player_id))):
                m = by_mpid.get(row['match_player_id'])
                if not m: continue
                if table == 'farm_timings': m.farms[row['farm_no']] = row['issued_at_ms']
                elif table == 'apm': m.apm = dict(row)
                elif table == 'researches': m.researches.append(dict(row))
                else: m.units.append(dict(row))
        return matches

    def selected_research(self, player_id, tech_id):
        """Fetch one selected tech using the research_by_tech match_player_id index."""
        return self._stream(self.conn.execute('''SELECT r.* FROM researches r INDEXED BY research_by_tech
            JOIN match_players mp ON mp.id=r.match_player_id
            WHERE (? IS NULL OR mp.player_id=?) AND r.tech_id=? ORDER BY r.match_player_id,r.clicked_at_ms''',
            (player_id,player_id,tech_id)))
