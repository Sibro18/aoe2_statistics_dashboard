"""Check that the evidence export retains every decoded value and operation."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aoe2_replay.cli.replay_evidence import export_recording, inventory

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "replays" / "1.aoe2record"


class EvidenceExportTests(unittest.TestCase):
	def test_inventory_counts_repeated_paths_and_tuples(self):
		data = {
			"chapters": [
				{"operations": [{"Sync": {"time": 5}}, {"Sync": {"time": 7}}], "flags": (1, 2)}
			]
		}
		fields = {(r["path"], r["type"]): r["count"] for r in inventory(data)}
		self.assertEqual(fields[("$.chapters[].operations[].Sync.time", "int")], 2)
		self.assertEqual(fields[("$.chapters[].flags", "tuple")], 1)
		self.assertEqual(fields[("$.chapters[].flags[]", "int")], 2)

	@unittest.skipUnless(SAMPLE.is_file(), "Local replay 1.aoe2record missing")
	def test_complete_real_recording_export(self):
		with tempfile.TemporaryDirectory() as tmp:
			output, fields = Path(tmp) / "full.json", Path(tmp) / "fields.json"
			decoded = export_recording(SAMPLE, output, fields)
			exported = json.loads(output.read_text())
			# JSON arrays replace tuples, but contain the same nested values.
			expected = json.loads(json.dumps(decoded, allow_nan=False))
			self.assertEqual(exported, expected)
			counts = {(r["path"], r["type"]): r["count"] for r in json.loads(fields.read_text())}
			chapter = decoded["chapters"][0]
			self.assertEqual(
				counts[("$.chapters[].operations[]", "dict")], len(chapter["operations"])
			)
			self.assertGreater(counts[("$.chapters[].operations[].Action.action_data", "dict")], 0)

	def test_export_fails_for_invalid_data(self):
		with tempfile.TemporaryDirectory() as tmp:
			path = Path(tmp) / "bad.aoe2record"
			path.write_bytes(b"not a replay")
			with (
				patch(
					"aoe2_replay.cli.replay_evidence.aoe2rec_py.parse_rec", side_effect=ValueError("invalid")
				),
				self.assertRaisesRegex(ValueError, "invalid"),
			):
				export_recording(path, Path(tmp) / "out.json", None)
			self.assertFalse((Path(tmp) / "out.json").exists())
