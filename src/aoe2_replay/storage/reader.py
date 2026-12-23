"""Read-only access to the parser's schema 7 database."""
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
            if self.conn.execute('PRAGMA user_version').fetchone()[0] != 7:
                raise ValueError('This database is not SQLite schema 7')
            self.conn.execute('SELECT id FROM match_players LIMIT 1')
        except Exception:
            self.conn.close()
            raise

    def close(self):
        self.conn.close()

    def players(self):
        return list(self._stream(self.conn.execute('''SELECT p.id, p.current_name, count(mp.id) AS games
            FROM players p JOIN match_players mp ON mp.player_id=p.id
            GROUP BY p.id ORDER BY games DESC, p.current_name COLLATE NOCASE''')))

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
