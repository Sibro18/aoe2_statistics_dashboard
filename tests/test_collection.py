import json
import sqlite3
import tempfile
import unittest
import urllib.parse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from aoe2_replay.application.collection import collect_profiles
from aoe2_replay.application.ingestion import ImportResult
from aoe2_replay.integrations import http
from aoe2_replay.integrations.models import RemoteMatch


class CollectionServiceTests(unittest.TestCase):
    def test_successful_empty_history_saves_utc_check_and_failure_keeps_prior(self):
        fixed = datetime(2026, 1, 2, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            http, "request_bytes", return_value=b'{"matchHistoryStats": []}'
        ):
            path = Path(tmp) / "library.db"
            first = collect_profiles([10], path, mode="any", delay=0, clock=lambda: fixed)
            self.assertTrue(first.profiles[0].check_saved)
            saved = first.profiles[0].last_checked_at
            with patch.object(http, "request_bytes", side_effect=TimeoutError("offline")):
                failed = collect_profiles([10], path, mode="any", delay=0, clock=lambda: fixed)
        self.assertEqual(saved, "2026-01-02T00:00:00.000000Z")
        self.assertEqual(failed.profiles[0].last_checked_at, saved)
        self.assertFalse(failed.profiles[0].check_saved)

    def test_persistent_empty_history_saves_check(self):
        fixed = datetime(2026, 2, 1, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            http, "request_bytes", return_value=b'{"matches": []}'
        ):
            result = collect_profiles(
                [11], Path(tmp) / "library.db", mode="any", persistent=True,
                delay=0, clock=lambda: fixed,
            )
        self.assertTrue(result.profiles[0].history.successful)
        self.assertTrue(result.profiles[0].check_saved)
        self.assertEqual(result.profiles[0].last_checked_at, "2026-02-01T00:00:00.000000Z")

    def test_metadata_failure_and_precancel_keep_previous_check(self):
        from aoe2_replay.storage.writer import MatchDatabase

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            writer = MatchDatabase(path)
            prior = writer.record_profile_check(12, datetime(2026, 1, 1, tzinfo=timezone.utc))
            with patch("aoe2_replay.application.collection.ranked_match_types",
                       side_effect=TimeoutError("metadata failed")):
                failed = collect_profiles([12], path, mode="1v1", delay=0)
            cancelled = collect_profiles([12], path, mode="any", delay=0,
                                         should_continue=lambda: False)
        self.assertEqual(failed.profiles[0].last_checked_at, prior)
        self.assertEqual(cancelled.profiles[0].last_checked_at, prior)
        self.assertFalse(failed.profiles[0].check_saved)

    def test_timestamp_write_failure_does_not_stop_later_profiles(self):
        from aoe2_replay.storage.writer import MatchDatabase

        calls = []

        def fail_first(self, profile_id, checked_at):
            calls.append(profile_id)
            if profile_id == 20:
                raise sqlite3.OperationalError("locked")
            return checked_at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

        with tempfile.TemporaryDirectory() as tmp, patch.object(
            http, "request_bytes", return_value=b'{"matchHistoryStats": []}'
        ), patch.object(MatchDatabase, "record_profile_check", fail_first):
            result = collect_profiles(
                [20, 30], Path(tmp) / "library.db", mode="any", delay=0,
                clock=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(calls, [20, 30])
        self.assertEqual([profile.check_saved for profile in result.profiles], [False, True])
        self.assertEqual(result.errors, 1)

    def test_replay_download_error_checks_requested_profile_only(self):
        from aoe2_replay.storage.reader import Database
        from aoe2_replay.storage.writer import MatchDatabase

        match = RemoteMatch(
            "worlds_edge", 501, (20, 30), "guid", "1v1", 1, (20, 30)
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            with patch("aoe2_replay.application.collection.fetch_history", return_value=[match]), \
                 patch("aoe2_replay.application.collection.http.request_bytes",
                       side_effect=TimeoutError("download failed")):
                result = collect_profiles([20], path, mode="any", delay=0)
            self.assertTrue(result.profiles[0].history.successful)
            with closing(Database(path)) as reader:
                self.assertIsNotNone(reader.last_checked_at(20))
                self.assertIsNone(reader.last_checked_at(30))

    def test_repeated_companion_page_does_not_overwrite_prior_check(self):
        from aoe2_replay.storage.reader import Database
        from aoe2_replay.storage.writer import MatchDatabase

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            writer = MatchDatabase(path)
            old = writer.record_profile_check(40, datetime(2026, 1, 1, tzinfo=timezone.utc))
            repeated = [
                RemoteMatch("aoe2_companion", 777, (40,), None, None, None, (40,))
                for _ in range(50)
            ]
            with patch("aoe2_replay.integrations.aoe2_companion.fetch_page", return_value=repeated), \
                 patch.object(http, "request_bytes", side_effect=TimeoutError("download failed")):
                result = collect_profiles([40], path, mode="any", persistent=True, limit=2, delay=0)
            self.assertEqual(result.profiles[0].history.status, "no_progress_page")
            self.assertFalse(result.profiles[0].check_saved)
            with closing(Database(path)) as reader:
                self.assertEqual(reader.last_checked_at(40), old)


    def test_history_outcomes_are_independent_across_profiles(self):
        calls = []

        def request(url, **kwargs):
            calls.append(url)
            profile_id = int(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["profile_ids"][0].strip("[]"))
            if profile_id == 10:
                raise TimeoutError("history failed")
            return b'{"matchHistoryStats": []}'

        with tempfile.TemporaryDirectory() as tmp, patch.object(http, "request_bytes", side_effect=request):
            result = collect_profiles([10, 20], Path(tmp) / "library.db", mode="any", delay=0)

        self.assertEqual(result.errors, 1)
        self.assertEqual(
            [(row.history.status, row.history.successful) for row in result.profiles],
            [("failed", False), ("completed", True)],
        )
        self.assertEqual(len(calls), 2)

    def test_cancel_before_batch_does_not_make_provider_requests(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(http, "request_bytes", side_effect=AssertionError("network call")):
            result = collect_profiles(
                [10, 20], Path(tmp) / "library.db", mode="any", delay=0,
                should_continue=lambda: False,
            )
        self.assertTrue(result.cancelled)
        self.assertEqual([row.history.status for row in result.profiles],
                         ["unattempted", "unattempted"])

    def test_persistent_target_on_full_page_does_not_fetch_next_page(self):
        calls = []

        def request(url, **kwargs):
            calls.append(url)
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "page" in query:
                return json.dumps({"matches": [
                    {"matchId": value, "internalLeaderboardId": 6, "teams": [
                        {"players": [{"profileId": 10}]},
                        {"players": [{"profileId": 11}]},
                    ]}
                    for value in range(1, 51)
                ]}).encode()
            return b"record"

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(http, "request_bytes", side_effect=request), \
             patch("aoe2_replay.application.collection.import_replay",
                   return_value=ImportResult("imported")):
            result = collect_profiles(
                [10], Path(tmp) / "library.db", mode="any", persistent=True,
                limit=1, delay=0,
            )

        page_calls = [url for url in calls if "page=" in url]
        self.assertEqual(len(page_calls), 1)
        self.assertEqual(result.profiles[0].history.status, "target_met")
        self.assertEqual(result.imported, 1)
        self.assertEqual(result.shortfall, 0)

    def test_cancellation_during_empty_companion_response_is_not_success(self):
        state = {"continue": True}

        def request(url, **kwargs):
            state["continue"] = False
            return b'{"matches": []}'

        with tempfile.TemporaryDirectory() as tmp, patch.object(http, "request_bytes", side_effect=request):
            result = collect_profiles(
                [10], Path(tmp) / "library.db", mode="any", persistent=True, delay=0,
                should_continue=lambda: state["continue"],
            )
        self.assertTrue(result.cancelled)
        self.assertEqual(result.profiles[0].history.status, "cancelled")
        self.assertFalse(result.profiles[0].history.successful)

    def test_later_cancellation_preserves_earlier_profile_shortfall(self):
        state = {"continue": True}

        def report(profile, match, status, reason):
            if status == "shortfall":
                state["continue"] = False

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(http, "request_bytes", return_value=b'{"matches": []}'):
            result = collect_profiles(
                [10, 20], Path(tmp) / "library.db", mode="any", persistent=True,
                limit=3, delay=0, should_continue=lambda: state["continue"],
                on_result=report,
            )
        self.assertTrue(result.cancelled)
        self.assertEqual(result.profiles[0].history.status, "history_exhausted")
        self.assertEqual(result.profiles[1].history.status, "unattempted")
        self.assertEqual(result.shortfall, 3)
