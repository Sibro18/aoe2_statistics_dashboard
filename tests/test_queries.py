"""Headless application query workflow coverage."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from aoe2_replay.application.queries import Filters, run_query
from tests.test_db import SCHEMA


class QueryWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite"
        c = sqlite3.connect(self.path)
        c.executescript(SCHEMA)
        c.close()
        c = sqlite3.connect(self.path)
        c.executemany(
            "INSERT INTO apm VALUES(?,?,?)", [(3, 60, 0.6), (7, 40, 0.5), (9, None, None)]
        )
        c.commit()
        c.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_query_service_is_read_only_and_returns_domain_matches_for_analytics(self):
        before = self.path.read_bytes()
        result = run_query(
            self.path,
            "analytics",
            {
                "filters": Filters(1).__dict__,
                "kind": "apm",
                "size": 100,
                "metrics": ["apm_efficiency"],
                "bucket": "apm",
            },
        )
        self.assertIn("matches", result)
        self.assertIn("series", result)
        self.assertEqual(self.path.read_bytes(), before)

    def test_unknown_operation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown query"):
            run_query(self.path, "missing", {})

    def test_selected_order_and_chronological_batches_preserve_unknowns_and_samples(self):
        filters = Filters(1).__dict__
        matches = run_query(self.path, "matches", {"filters": filters})
        self.assertEqual([row["match_id"] for row in matches], [5, 4, 3, 2, 1])
        self.assertIsNone(matches[-1]["player"]["elo"])
        self.assertIsNone(matches[-1]["player"]["winner"])

        analytics = run_query(
            self.path,
            "analytics",
            {
                "filters": filters,
                "kind": "apm",
                "size": 2,
                "metrics": ["apm_median", "apm_efficiency"],
                "bucket": "apm",
            },
        )
        batches = analytics["series"]["apm_median"]
        self.assertEqual([batch["start_date"] for batch in batches], ["2026-01-01", "2026-01-03"])
        self.assertEqual([batch["n"] for batch in batches], [2, 1])
        self.assertEqual([batch["games"] for batch in batches], [2, 1])
        self.assertEqual(sum(row["n"] for row in analytics["brackets"]["apm_median"]), 2)
        self.assertNotIn("table_rows", analytics)
