import json
import unittest
from unittest.mock import patch

from aoe2_replay.integrations import http
from aoe2_replay.integrations.aoe2_companion import fetch_page, paginated_matches
from aoe2_replay.integrations.worlds_edge import get_matches, remote_match


class ProviderParsingTests(unittest.TestCase):
    def test_worlds_edge_valid_empty_and_malformed_history(self):
        self.assertEqual(get_matches({"matchHistoryStats": []}), [])
        for payload in (
            {},
            {"matchHistoryStats": None},
            {"matchHistoryStats": [None]},
            {"result": {"code": 3}, "matchHistoryStats": []},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                get_matches(payload)

    def test_companion_valid_empty_and_malformed_history(self):
        with patch.object(http, "request_bytes", return_value=b'{"matches": []}'):
            self.assertEqual(fetch_page(12, 1), [])
        for body in (
            b"{}",
            b'{"matches": null}',
            b'{"matches": [null]}',
            b'{"result": {"code": 3}, "matches": []}',
        ):
            with self.subTest(body=body), patch.object(http, "request_bytes", return_value=body):
                with self.assertRaises(ValueError):
                    fetch_page(12, 1)

    def test_remote_match_separates_provider_match_and_profile_ids(self):
        match = remote_match({
            "id": 789,
            "matchtype_id": 6,
            "match_uuid": "6f3a5d6e-80f3-4ba0-9c64-47ab065fb231",
            "matchhistoryreportresults": [{"profile_id": 12}, {"profile_id": 13}],
            "matchurls": [{"profile_id": 12, "url": "https://example.test/replay"}],
        })
        self.assertEqual(match.provider, "worlds_edge")
        self.assertEqual(match.external_match_id, 789)
        self.assertEqual(match.external_profile_ids, (12, 13))
        self.assertEqual(match.available_replay_profile_ids, (12,))
        self.assertEqual(match.expected_replay_guid, "6f3a5d6e-80f3-4ba0-9c64-47ab065fb231")
        self.assertEqual(match.mode, "1v1")

    def test_both_providers_reject_boolean_match_ids(self):
        with self.assertRaises(ValueError):
            remote_match({
                "id": True,
                "matchhistoryreportresults": [],
            })
        with patch.object(http, "request_bytes",
                          return_value=b'{"matches": [{"matchId": true, "teams": []}]}'):
            with self.assertRaises(ValueError):
                fetch_page(12, 1)

    def test_companion_pagination_preserves_page_bound(self):
        calls = []

        def fake_request(url, **kwargs):
            calls.append(url)
            page_number = len(calls)
            page = {"matches": [
                {"matchId": index, "internalLeaderboardId": 6, "teams": []}
                for index in range((page_number - 1) * 50 + 1, page_number * 50 + 1)
            ]}
            return json.dumps(page).encode()

        control = {}
        with patch.object(http, "request_bytes", side_effect=fake_request):
            rows = list(paginated_matches(12, delay=0, max_pages=2, control=control))
        self.assertEqual(len(rows), 100)
        self.assertEqual(control["stop_reason"], "page_bound")
        self.assertEqual(len(calls), 2)
