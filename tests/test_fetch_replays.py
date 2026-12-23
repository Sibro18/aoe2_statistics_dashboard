import base64
import io
import json
import tempfile
import unittest
import urllib.error
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.replay.models import Analysis, Apm, PlayerInfo, ReplayData
from aoe2_replay.sources import worlds_edge as fetch_replays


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

	def test_parse_ids_and_file_comments(self):
		path = self.root / "ids.txt"
		path.write_text("# pro players\n271202\n\n199325 # comment\n271202\n", encoding="utf-8")
		self.assertEqual(fetch_replays.parse_ids(["199325", "55"], path), [199325, 55, 271202])
		with self.assertRaisesRegex(ValueError, "positive"):
			fetch_replays.parse_ids(["0"])

	def test_cli_processes_multiple_ids(self):
		with patch.object(fetch_replays, "get_ranked_match_types", return_value={6}), \
			patch.object(fetch_replays, "fetch_for_player", return_value={"imported": 1, "skipped": 0, "errors": 0}) as fetch:
			self.assertEqual(fetch_replays.main(["--ids", "10", "20", "--db", str(self.db_path), "--delay", "0"]), 0)
		self.assertEqual([call.args[0] for call in fetch.call_args_list], [10, 20])

	def test_options_uuid_matches_replay_guid_and_numeric_id_is_not_uuid(self):
		guid = "4a68cf90-7d3f-4057-b9fe-65aead21d453"
		match = api_match(guid=guid)
		self.assertEqual(fetch_replays.match_uuid_metadata(match), guid)
		self.assertIsNone(fetch_replays.match_uuid_metadata({"id": 12345, "options": "bad"}))

	def test_replay_guid_mismatch_is_rejected_before_save(self):
		player = PlayerInfo("P", 1, 1, "Britons", aoe_user_id=12)
		replay = ReplayData(str(uuid4()), "temp.aoe2record", "2026-01-01", 900000, player, [])
		with tempfile.TemporaryDirectory() as temp:
			path = Path(temp) / "temp.aoe2record"
			path.write_bytes(b"mock")
			with patch("aoe2_replay.application.ingestion.load_replay", return_value=[replay]):
				with self.assertRaisesRegex(ValueError, "does not match"):
					fetch_replays.import_record(path, self.db, expected_uuid=str(uuid4()))
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 0)

	def test_short_and_existing_uuid_skip_before_replay_download(self):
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
			return response(json.dumps({"result": {"code": 0}, "matchHistoryStats": [short, existing]}).encode())
		stats = fetch_replays.fetch_for_player(
			12, self.db, delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6}
		)
		self.assertEqual(stats, {"imported": 0, "skipped": 2, "errors": 0})
		self.assertEqual(len(calls), 1)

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
		real_tempdir = fetch_replays.tempfile.TemporaryDirectory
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
		with patch.object(fetch_replays.tempfile, "TemporaryDirectory", tracking_tempdir), \
			patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), \
			patch("aoe2_replay.application.ingestion.analyze", return_value=Analysis(Apm(apm_median=3))):
			stats = fetch_replays.fetch_for_player(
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
		stats = fetch_replays.fetch_for_player(
			12, self.db, delay=0, opener=history_then_404, sleeper=lambda _: None, ranked_match_types={6}
		)
		self.assertEqual(stats, {"imported": 0, "skipped": 0, "errors": 1})
		match["id"] = 445
		match["options"] = encoded_options(str(uuid4()))
		def anomaly(req, timeout=30):
			if "getRecentMatchHistory" in req.full_url:
				return response(json.dumps({"matchHistoryStats": [match]}).encode())
			return response(archive_bytes())
		with patch.object(fetch_replays, "import_record", side_effect=fetch_replays.AnomalousReplayError("broken chain")):
			stats = fetch_replays.fetch_for_player(
				12, self.db, delay=0, opener=anomaly, sleeper=lambda _: None, ranked_match_types={6}
			)
		self.assertEqual(stats, {"imported": 0, "skipped": 1, "errors": 0})
		self.assertIn("broken chain", (self.db_path.parent / "bad_replays.log").read_text())

	def test_rate_limit_retries_exponentially(self):
		attempts, sleeps = [], []
		def opener(req, timeout=30):
			attempts.append(req.full_url)
			if len(attempts) == 1:
				raise urllib.error.HTTPError(req.full_url, 429, "slow down", {}, None)
			return response(b"ok")
		self.assertEqual(fetch_replays.request_bytes("https://example.test", delay=0, opener=opener, sleeper=sleeps.append), b"ok")
		self.assertEqual(len(attempts), 2)
		self.assertEqual(sleeps, [1.0])

	def test_ranked_metadata_and_mode_filter(self):
		payload = {"leaderboards": [
			{"isranked": 1, "leaderboardmap": [{"matchtype_id": 6}]},
			{"isranked": 0, "leaderboardmap": [{"matchtype_id": 7}]},
		]}
		self.assertEqual(fetch_replays.get_ranked_match_types(delay=0, opener=lambda req, timeout=30: response(json.dumps(payload).encode()), sleeper=lambda _: None), {6})
		team = api_match(matchtype_id=6)
		team["matchhistoryreportresults"].append({"profile_id": 14})
		calls = []
		def opener(req, timeout=30):
			calls.append(req.full_url)
			return response(json.dumps({"matchHistoryStats": [team]}).encode())
		stats = fetch_replays.fetch_for_player(12, self.db, mode="1v1", delay=0, opener=opener, sleeper=lambda _: None, ranked_match_types={6})
		self.assertEqual(stats["skipped"], 1)
		self.assertEqual(len(calls), 1)


if __name__ == "__main__":
	unittest.main()
