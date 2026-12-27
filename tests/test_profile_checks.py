import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from aoe2_replay.cli.main import main as cli_main
from aoe2_replay.storage.reader import Database
from aoe2_replay.storage.writer import MatchDatabase, SCHEMA_SQL


class ProfileCheckStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "library.db"
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript(SCHEMA_SQL)
            conn.execute("DROP TABLE profile_checks")
            conn.execute("PRAGMA user_version=7")
            conn.commit()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO players(id,aoe_user_id,current_name,last_seen_at) VALUES(9,9,'Player','2026-01-01')"
            )
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def test_upgrade_backup_preserves_data_and_is_idempotent(self):
        backup = MatchDatabase.upgrade_database(self.path)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(backup)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 7)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 8)
            self.assertEqual(conn.execute("SELECT current_name FROM players").fetchone()[0], "Player")
            self.assertEqual(conn.execute("SELECT count(*) FROM profile_checks").fetchone()[0], 0)
        self.assertIsNone(MatchDatabase.upgrade_database(self.path))

    def test_schema7_is_read_only_compatible_and_unknown(self):
        with closing(Database(self.path)) as reader:
            self.assertIsNone(reader.last_checked_at(9))
            self.assertEqual(reader.players(), [])
        with self.assertRaisesRegex(ValueError, "Schema 7 database"):
            MatchDatabase(self.path)

    def test_profile_check_is_utc_monotonic_and_does_not_create_player(self):
        MatchDatabase.upgrade_database(self.path)
        writer = MatchDatabase(self.path)
        latest = datetime(2026, 1, 2, tzinfo=timezone(timedelta(hours=2)))
        expected = "2026-01-01T22:00:00.000000Z"
        self.assertEqual(writer.record_profile_check(901, latest), expected)
        self.assertEqual(writer.record_profile_check(901, datetime(2026, 1, 1, tzinfo=timezone.utc)), expected)
        with closing(Database(self.path)) as reader:
            self.assertEqual(reader.last_checked_at(901), expected)
            self.assertEqual(reader.players(), [])

    def test_malformed_schema_is_untouched(self):
        bad = Path(self.temp.name) / "bad.db"
        with closing(sqlite3.connect(bad)) as conn:
            conn.execute("PRAGMA user_version=7")
        before = bad.read_bytes()
        with self.assertRaises(ValueError):
            MatchDatabase.upgrade_database(bad)
        self.assertEqual(bad.read_bytes(), before)
        self.assertEqual(list(Path(self.temp.name).glob("bad.db.schema7.*")), [])

    def test_profile_id_and_clock_validation(self):
        MatchDatabase.upgrade_database(self.path)
        writer = MatchDatabase(self.path)
        for profile_id in (True, "5", 0, 2**63):
            with self.assertRaises(ValueError):
                writer.record_profile_check(profile_id, datetime.now(timezone.utc))
        with self.assertRaises(ValueError):
            writer.record_profile_check(5, datetime(2026, 1, 1))

    def test_after_ddl_failure_rolls_back_but_keeps_completed_backup(self):
        sqlite_connect = sqlite3.connect

        def guarded_connect(path, *args, **kwargs):
            connection = sqlite_connect(path, *args, **kwargs)
            if Path(path) == self.path:
                def authorize(action, first, second, database, source):
                    if action == sqlite3.SQLITE_PRAGMA and first == "user_version" and second == "8":
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK
                connection.set_authorizer(authorize)
            return connection

        with patch("aoe2_replay.storage.writer.sqlite3.connect", side_effect=guarded_connect):
            with self.assertRaises(sqlite3.DatabaseError):
                MatchDatabase.upgrade_database(self.path)
        backups = list(Path(self.temp.name).glob("library.db.schema7.*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite_connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 7)
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='profile_checks'").fetchone())

    def test_cli_upgrade_and_rejects_replay_options(self):
        with patch("aoe2_replay.cli.main.MatchDatabase.upgrade_database", return_value=self.path) as upgrade:
            self.assertEqual(cli_main(["--upgrade-db", "--db", str(self.path)]), 0)
            upgrade.assert_called_once_with(str(self.path))
        with self.assertRaises(SystemExit):
            cli_main(["--upgrade-db", "--player", "Sibro", "--db", str(self.path)])

    def test_malformed_v8_writer_refused(self):
        bad = Path(self.temp.name) / "bad8.db"
        with closing(sqlite3.connect(bad)) as conn:
            conn.execute("CREATE TABLE quarantine(k)")
            conn.execute("PRAGMA user_version=8")
        with self.assertRaises(ValueError):
            MatchDatabase(bad)
