import base64
import contextlib
import gzip
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.parser.models import Analysis, Apm, PlayerInfo, ReplayData
from aoe2_replay.integrations.models import RemoteMatch
from aoe2_replay.integrations import http
from aoe2_replay.integrations.worlds_edge import replay_guid
from aoe2_replay.integrations.aoe2_companion import paginated_matches
from aoe2_replay.application.collection import CollectionResult, HistoryOutcome, ProfileResult
from aoe2_replay.parser.loader import UnsupportedReplay
from aoe2_replay.application.ingestion import AnomalousReplayError, ImportResult, import_replay
from aoe2_replay.cli.fetch import _ids, main as fetch_main
from aoe2_replay.application import collection
from aoe2_replay.integrations.worlds_edge import ranked_match_types


def run_for_player(profile_id, _db, *, mode="1v1", limit=50, persistent=False,
                   delay=0, opener=None, sleeper=lambda _: None, ranked_match_types=None,
                   should_continue=None, on_result=None):
    with patch("aoe2_replay.application.collection.ranked_match_types", return_value=ranked_match_types or {6}):
        result = collection.collect_profiles(
            [profile_id], Path(_db.db_path), mode=mode, limit=limit, persistent=persistent,
            delay=delay, opener=opener, sleeper=sleeper, should_continue=should_continue,
            on_result=on_result,
        )
    row = result.profiles[0]
    output = {"imported": result.imported, "skipped": result.skipped, "errors": result.errors}
    if result.cancelled:
        output["cancelled"] = 1
    if persistent:
        output["stop_reason"] = row.history.status
        output["shortfall"] = result.shortfall
    return output


def encoded_options(match_uuid):
	raw_guid = UUID(match_uuid).bytes_le
	fields = [b"1:sample", b"52:" + base64.b64encode(raw_guid)]
	metadata = bytes([len(fields)]) + b"".join(len(field).to_bytes(4, "little") + field for field in fields)
	return base64.b64encode(zlib.compress(json.dumps(base64.b64encode(metadata).decode()).encode())).decode()


def api_match(match_id=444, profile_id=12, *, seconds=900, matchtype_id=6, guid=None):
	guid = guid or str(uuid4())
	return {
		"id": match_id,
		"options": encoded_options(guid),
		"matchtype_id": matchtype_id,
		"startgametime": 1_700_000_000,
		"completiontime": 1_700_000_000 + seconds,
		"matchhistoryreportresults": [
			{"profile_id": profile_id}, {"profile_id": profile_id + 1}
		],
		"matchurls": [{"profile_id": profile_id, "url": f"https://storage.invalid/{match_id}.gz"}],
	}


def response(data):
	return io.BytesIO(data)


def archive_bytes():
	stream = io.BytesIO()
	with zipfile.ZipFile(stream, "w") as archive:
		archive.writestr("nested/replay.aoe2record", b"record bytes")
	return stream.getvalue()


class FetchReplayTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name)
		self.db_path = self.root / "nested" / "matches.db"
		self.db = MatchDatabase(self.db_path)

	def companion_match(self, match_id, profile_ids=(12, 13), match_type=6):
		return RemoteMatch("aoe2_companion", match_id, profile_ids, None, "1v1",
				   match_type, profile_ids)

	def test_parse_ids_and_file_comments(self):
		path = self.root / "ids.txt"
		path.write_text("# pro players\n271202\n\n199325 # comment\n271202\n", encoding="utf-8")
		self.assertEqual(_ids(["199325", "55"], path), [199325, 55, 271202])
		with self.assertRaisesRegex(ValueError, "positive"):
			_ids(["0"], None)

	def test_companion_persistent_paginates_until_target_imports(self):
		def match(mid):
			return {"matchId": mid, "internalLeaderboardId": 6,
					"teams": [{"players": [{"profileId": 12}]}, {"players": [{"profileId": 13}]}]}
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "data.aoe2companion.com" not in req.full_url:
				return response(archive_bytes())
			page = int(urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)["page"][0])
			items = [match(page * 100 + i) for i in range(50)] if page == 1 else [match(201), match(202)]
			return response(json.dumps({"matches": items, "page": page, "perPage": 50}).encode())
		with patch("aoe2_replay.application.collection.import_replay", side_effect=[ImportResult("duplicate") for _ in range(50)] + [ImportResult("imported"), ImportResult("imported")]):
			stats = run_for_player(12, self.db, limit=2, persistent=True,
				mode="1v1", delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 2)
		self.assertEqual(sum("data.aoe2companion.com" in url for url in calls), 2)

	def test_companion_metadata_has_no_guid_and_pov_falls_back_on_404(self):
		payload = {"matches": [{"matchId": 444, "internalLeaderboardId": 6, "teams": [
			{"players": [{"profileId": 12}]}, {"players": [{"profileId": 13}]}
		]}]}
		with patch("aoe2_replay.integrations.http.request_bytes",
				   return_value=json.dumps(payload).encode()):
			match = next(paginated_matches(12, delay=0, sleeper=lambda _: None))
		self.assertIsNone(match.expected_replay_guid)
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "profileId=12" in req.full_url:
				raise urllib.error.HTTPError(req.full_url, 404, "expired", {}, None)
			return response(archive_bytes())
		with patch.object(collection, "paginated_matches", return_value=iter([match])), \
			patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("imported")):
			stats = run_for_player(12, self.db, limit=1, persistent=True,
				mode="1v1", delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		self.assertEqual(len(calls), 2)
		self.assertIn("profileId=13", calls[-1])

	def test_companion_any_mode_accepts_unranked_or_unmapped_type(self):
		item = {"matchId": 445, "internalLeaderboardId": 999, "teams": [
			{"players": [{"profileId": 12}]}, {"players": [{"profileId": 13}]},
			{"players": [{"profileId": 14}]},
		]}
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "data.aoe2companion.com" in req.full_url:
				return response(json.dumps({"matches": [item]}).encode())
			raise urllib.error.HTTPError(req.full_url, 404, "expired", {}, None)
		with patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("duplicate")):
			stats = run_for_player(12, self.db, mode="any", persistent=True,
				limit=1, delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types=set())
		self.assertEqual(stats["errors"], 1)
		self.assertEqual(sum("profileId=" in url for url in calls), 3)

	def test_normal_fallback_preserves_expected_guid_and_non_404_stops(self):
		match = api_match()
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			raise urllib.error.HTTPError(req.full_url, 503, "down", {}, None)
		with patch("aoe2_replay.application.collection.import_replay") as imported:
			stats = run_for_player(12, self.db, mode="1v1", delay=0, opener=opener,
				sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["errors"], 1)
		self.assertTrue(all("profileId=12" in url for url in calls if "profileId=" in url))
		imported.assert_not_called()

		calls.clear()
		def fallback_opener(req, timeout=30):
			calls.append(req.full_url)
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			if "profileId=12" in req.full_url:
				raise urllib.error.HTTPError(req.full_url, 404, "expired", {}, None)
			return response(archive_bytes())
		with patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("imported")) as imported:
			stats = run_for_player(12, self.db, mode="1v1", delay=0,
				opener=fallback_opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		self.assertEqual(imported.call_args.kwargs["expected_uuid"], replay_guid(match))

	def test_persistent_page_failure_preserves_prior_import_count(self):
		item = {"matchId": 700, "internalLeaderboardId": 6,
				"teams": [{"players": [{"profileId": 12}]}, {"players": [{"profileId": 13}]}]}
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "data.aoe2companion.com" in req.full_url:
				if "page=1" in req.full_url:
					items = [item] + [{"matchId": 700 + n, "internalLeaderboardId": 99} for n in range(49)]
					return response(json.dumps({"matches": items}).encode())
				raise urllib.error.HTTPError(req.full_url, 503, "down", {}, None)
			return response(archive_bytes())
		with patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("imported")):
			stats = run_for_player(12, self.db, limit=2, persistent=True,
				mode="1v1", delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		self.assertEqual(stats["errors"], 1)
		self.assertEqual(stats["stop_reason"], "failed")
		self.assertEqual(stats["shortfall"], 1)

	def test_companion_checks_cancel_while_filtering_page(self):
		items = [{"matchId": n, "internalLeaderboardId": 99, "teams": []} for n in range(1, 51)]
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			return response(json.dumps({"matches": items}).encode())
		checks = iter([True, True, False])
		control = {}
		matches = paginated_matches(12,
			delay=0, opener=opener, sleeper=lambda _: None,
			should_continue=lambda: next(checks), control=control)
		self.assertEqual(list(matches), [])
		self.assertEqual(control["stop_reason"], "cancelled")
		self.assertEqual(len(calls), 1)

	def test_cancel_after_companion_yield_is_not_reported_as_exhaustion(self):
		item = self.companion_match(800)
		keep_going = {"value": True}
		def yielded_after_check(*args, **kwargs):
			yield item
			keep_going["value"] = False
		with patch.object(collection, "paginated_matches", side_effect=yielded_after_check):
			stats = run_for_player(12, self.db, persistent=True, limit=1,
				mode="1v1", delay=0, should_continue=lambda: keep_going["value"],
				ranked_match_types={6}, opener=lambda *args, **kwargs: response(archive_bytes()))
		self.assertEqual(stats["stop_reason"], "cancelled")
		self.assertEqual(stats["shortfall"], 0)

	def test_persistent_companion_import_uses_schema_writer(self):
		guid = str(uuid4())
		match = self.companion_match(888)
		players = [PlayerInfo("P12", 1, 1, "Britons", aoe_user_id=12),
			   PlayerInfo("P13", 2, 1, "Franks", aoe_user_id=13)]
		perspectives = [ReplayData(guid, "temp.aoe2record", "2026-01-01", 900000, player, [],
			all_players=players, initial_age="feudal") for player in players]
		with patch.object(collection, "paginated_matches", return_value=iter([match])), \
			patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), \
			patch("aoe2_replay.application.ingestion.analyze", return_value=Analysis(Apm(apm_median=3))):
			stats = run_for_player(12, self.db, persistent=True, limit=1,
				mode="1v1", delay=0, opener=lambda *args, **kwargs: response(archive_bytes()),
				sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM match_players").fetchone()[0], 2)

	def test_cli_processes_multiple_ids(self):
		with patch("aoe2_replay.cli.fetch.collect_profiles", return_value=CollectionResult()) as fetch:
			self.assertEqual(fetch_main(["--ids", "10", "20", "--db", str(self.db_path), "--delay", "0"]), 0)
		self.assertEqual(fetch.call_args.args[0], [10, 20])

	def test_cli_persistent_flag_reaches_each_profile(self):
		output = io.StringIO()
		result = CollectionResult(
			profiles=[ProfileResult(10, history=HistoryOutcome("history_exhausted", True))],
			shortfall=2,
		)
		with patch("aoe2_replay.cli.fetch.collect_profiles", return_value=result) as fetch, \
			contextlib.redirect_stdout(output):
			fetch_main(["--ids", "10", "20", "--persistent", "--limit", "2",
						"--db", str(self.db_path), "--delay", "0"])
		self.assertTrue(fetch.call_args.kwargs["persistent"])
		self.assertIn("Profile 10: available history ended; 2 short of target", output.getvalue())

	def test_cli_any_skips_ranked_metadata(self):
		with patch("aoe2_replay.application.collection.ranked_match_types",
				   side_effect=AssertionError("unneeded")) as ranked, \
			patch("aoe2_replay.integrations.http.request_bytes",
				  return_value=b'{"matchHistoryStats": []}'):
			self.assertEqual(fetch_main(["--ids", "10", "--mode", "any",
									 "--db", str(self.db_path), "--delay", "0"]), 0)
		ranked.assert_not_called()

	def test_options_uuid_matches_replay_guid_and_numeric_id_is_not_uuid(self):
		guid = "4a68cf90-7d3f-4057-b9fe-65aead21d453"
		match = api_match(guid=guid)
		self.assertEqual(replay_guid(match), guid)
		self.assertIsNone(replay_guid({"id": 12345, "options": "bad"}))

	def test_replay_guid_mismatch_is_rejected_before_save(self):
		player = PlayerInfo("P", 1, 1, "Britons", aoe_user_id=12)
		replay = ReplayData(str(uuid4()), "temp.aoe2record", "2026-01-01", 900000, player, [])
		with tempfile.TemporaryDirectory() as temp:
			path = Path(temp) / "temp.aoe2record"
			path.write_bytes(b"mock")
			with patch("aoe2_replay.application.ingestion.load_replay", return_value=[replay]):
				with self.assertRaisesRegex(ValueError, "does not match"):
					import_replay(path, self.db, expected_uuid=str(uuid4()))
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 0)

	def test_short_wall_duration_is_downloaded_and_existing_uuid_is_skipped(self):
		short = api_match(match_id=1, seconds=779, guid=str(uuid4()))
		existing_uuid = str(uuid4())
		with self.db.connect() as conn:
			conn.execute(
				"INSERT INTO matches(match_uuid,file_name,played_at,duration_ms,match_type,is_rated) VALUES(?,?,?,?,?,?)",
				(existing_uuid, "existing", "2026-01-01", 900000, "1v1", 1),
			)
		existing = api_match(match_id=2, guid=existing_uuid)
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"result": {"code": 0}, "matchHistoryStats": [short, existing]}).encode())
			return response(b"replay archive")
		with patch("aoe2_replay.application.collection.import_replay", side_effect=UnsupportedReplay("Match shorter than 13 minutes")):
			stats = run_for_player(
				12, self.db, delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6}
			)
		self.assertEqual(stats, {"imported": 0, "skipped": 2, "errors": 0})
		self.assertEqual(len(calls), 2)

	def test_download_zip_pipeline_saves_all_players_and_cleans_temp(self):
		guid = str(uuid4())
		match = api_match(guid=guid)
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"result": {"code": 0}, "matchHistoryStats": [match]}).encode())
			return response(archive_bytes())
		temp_paths = []
		real_tempdir = tempfile.TemporaryDirectory
		def tracking_tempdir(*args, **kwargs):
			item = real_tempdir(*args, **kwargs)
			temp_paths.append(Path(item.name))
			return item
		players = [
			PlayerInfo("P12", 1, 1, "Britons", aoe_user_id=12),
			PlayerInfo("P13", 2, 1, "Britons", aoe_user_id=13),
		]
		perspectives = [
			ReplayData(guid, "temp.aoe2record", "2026-01-01T00:00:00+00:00", 900000, player, [], all_players=players, initial_age="feudal")
			for player in players
		]
		with patch("tempfile.TemporaryDirectory", tracking_tempdir), \
			patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), \
			patch("aoe2_replay.application.ingestion.analyze", return_value=Analysis(Apm(apm_median=3))):
			stats = run_for_player(
				12, self.db, delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6}
			)
		self.assertEqual(stats, {"imported": 1, "skipped": 0, "errors": 0})
		self.assertEqual(len(calls), 2)
		self.assertIn("profileId=12", calls[1])
		self.assertTrue(all(not path.exists() for path in temp_paths))
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM match_players").fetchone()[0], 2)

	def test_404_is_counted_and_anomaly_is_logged(self):
		match = api_match(guid=str(uuid4()))
		def history_then_404(req, timeout=30):
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			raise urllib.error.HTTPError(req.full_url, 404, "expired", {}, None)
		stats = run_for_player(
			12, self.db, delay=0, opener=history_then_404, sleeper=lambda _: None, ranked_match_types={6}
		)
		self.assertEqual(stats, {"imported": 0, "skipped": 0, "errors": 1})
		match["id"] = 445
		match["options"] = encoded_options(str(uuid4()))
		def anomaly(req, timeout=30):
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			return response(archive_bytes())
		with patch("aoe2_replay.application.collection.import_replay", side_effect=AnomalousReplayError("broken chain")):
			stats = run_for_player(
				12, self.db, delay=0, opener=anomaly, sleeper=lambda _: None, ranked_match_types={6}
			)
		self.assertEqual(stats, {"imported": 0, "skipped": 1, "errors": 0})
		self.assertIn("broken chain", (self.db_path.parent / "bad_replays.log").read_text())

	def test_fetch_outcomes_have_separate_bounded_log(self):
		match = api_match(match_id=88, seconds=779, guid=str(uuid4()))
		def opener(req, timeout=30):
			return response(json.dumps({"matchHistoryStats": [match]}).encode())
		with patch("aoe2_replay.application.collection.import_replay", side_effect=UnsupportedReplay("Match shorter than 13 minutes")):
			stats = run_for_player(
				12, self.db, delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6}
			)
		log = (self.db_path.parent / "fetcher.log").read_text(encoding="utf-8")
		self.assertEqual(stats["skipped"], 1)
		self.assertIn("profile=12 match 88 skipped", log)
		self.assertIn("replay rejected: Match shorter than 13 minutes", log)

	def test_log_failure_does_not_change_success_or_suppress_callback(self):
		match = api_match(guid=str(uuid4()))
		def opener(req, timeout=30):
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			return response(archive_bytes())
		players = [PlayerInfo("P12", 1, 1, "Britons", aoe_user_id=12)]
		perspectives = [ReplayData(replay_guid(match), "temp.aoe2record", "2026-01-01", 900000, players[0], [], all_players=players, initial_age="feudal")]
		outcomes = []
		with patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), \
			patch("aoe2_replay.application.ingestion.analyze", return_value=Analysis(Apm(apm_median=3))), \
			patch.object(collection, "_log", side_effect=OSError("disk full")):
			stats = run_for_player(12, self.db, delay=0, opener=opener,
				sleeper=lambda _: None, ranked_match_types={6}, on_result=lambda *args: outcomes.append(args))
		self.assertEqual(stats["imported"], 1)
		self.assertEqual(outcomes[-1][2], "imported")

	def test_fetch_log_redacts_urls_and_rotates(self):
		collection._log(
			self.db_path,
			"profile=12 match 1 error " + collection.sanitize_reason(
				"HTTP error at https://example.invalid/path?secret=token"
			),
		)
		path = self.db_path.parent / "fetcher.log"
		self.assertIn("<url-redacted>", path.read_text())
		self.assertNotIn("secret=token", path.read_text())
		path.write_text("x" * 1_000_001, encoding="utf-8")
		collection._log(self.db_path, "session-summary")
		self.assertTrue(path.with_suffix(".log.1").exists())
		self.assertIn("session-summary", path.read_text())

	def test_gzip_expansion_is_bounded(self):
		with patch("aoe2_replay.integrations.http.MAX_RESPONSE_BYTES", 64):
			with self.assertRaisesRegex(ValueError, "expanded replay exceeds"):
				http.extract_record(gzip.compress(b"x" * 65), self.root, "large")

	def test_rate_limit_retries_exponentially(self):
		attempts, sleeps = [], []
		def opener(req, timeout=30):
			attempts.append(req.full_url)
			if len(attempts) == 1:
				raise urllib.error.HTTPError(req.full_url, 429, "slow down", {}, None)
			return response(b"ok")
		self.assertEqual(http.request_bytes("https://example.test", delay=0, opener=opener, sleeper=sleeps.append), b"ok")
		self.assertEqual(len(attempts), 2)
		self.assertEqual(sleeps, [1.0])

	def test_ranked_metadata_and_mode_filter(self):
		payload = {"leaderboards": [
			{"isranked": 1, "leaderboardmap": [{"matchtype_id": 6}]},
			{"isranked": 0, "leaderboardmap": [{"matchtype_id": 7}]},
		]}
		self.assertEqual(ranked_match_types(delay=0, opener=lambda req, timeout=30: response(json.dumps(payload).encode()), sleeper=lambda _: None), {6})
		team = api_match(matchtype_id=6)
		team["matchhistoryreportresults"].append({"profile_id": 14})
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			return response(json.dumps({"matchHistoryStats": [team]}).encode())
		stats = run_for_player(12, self.db, mode="1v1", delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["skipped"], 1)
		self.assertEqual(len(calls), 1)

	def test_any_mode_keeps_unranked_and_any_player_count(self):
		match = api_match(matchtype_id=0)
		match["matchhistoryreportresults"].extend([{"profile_id": 14}, {"profile_id": 15}])
		def opener(req, timeout=30):
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			return response(archive_bytes())
		with patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("imported")) as imported:
			stats = run_for_player(12, self.db, mode="any", delay=0, opener=opener,
				sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		imported.assert_called_once()

	def test_any_mode_does_not_fetch_ranked_metadata(self):
		with patch("aoe2_replay.application.collection.ranked_match_types", side_effect=AssertionError("unneeded")):
			stats = run_for_player(12, self.db, mode="any", delay=0,
				opener=lambda req, timeout=30: response(json.dumps({"matchHistoryStats": []}).encode()))
		self.assertEqual(stats["imported"], 0)
		self.assertEqual(stats["errors"], 0)

	def test_normal_mode_falls_back_to_other_pov_only_after_404(self):
		match = api_match()
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			if "profileId=12" in req.full_url:
				raise urllib.error.HTTPError(req.full_url, 404, "expired", {}, None)
			return response(archive_bytes())
		with patch("aoe2_replay.application.collection.import_replay", return_value=ImportResult("imported")) as imported:
			stats = run_for_player(12, self.db, mode="1v1", delay=0, opener=opener,
				sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["imported"], 1)
		self.assertTrue(any("profileId=13" in url for url in calls))
		imported.assert_called_once()


if __name__ == "__main__":
	unittest.main()
