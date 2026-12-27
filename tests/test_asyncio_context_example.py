import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from hostdelta.telemetry import normalize


class AsyncioContextExampleTests(unittest.TestCase):
    def test_interleaved_scopes_restore_the_parent_even_on_failure(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "examples/asyncio_context.py"], cwd=root,
            env={**os.environ, "PYTHONPATH": str(root / "src")},
            capture_output=True, text=True, check=True, timeout=10,
        )
        self.assertEqual(result.stderr, "")
        records = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(
            [(normalize(row)["event_name"], row.get("run_id"), row.get("trace_id"))
             for row in records],
            [
                ("inventory.started", "inventory-demo", "1" * 32),
                ("shipment.check.started", "shipment-demo", "2" * 32),
                ("inventory.finished", "inventory-demo", "1" * 32),
                ("inventory.restored", "batch-demo", "a" * 32),
                ("shipment.check.failed", "shipment-demo", "2" * 32),
                ("shipment.handled", "batch-demo", "a" * 32),
                ("batch.finished", "batch-demo", "a" * 32),
                ("worker.ready", None, None),
            ],
        )
        spans = [(row["event"]["name"], row["span_id"]) for row in records
                 if "span_id" in row]
        self.assertEqual([name for name, _ in spans],
                         ["shipment.check.started", "shipment.check.failed"])
        self.assertEqual(spans[0][1], spans[1][1])
        failure = next(row for row in records
                       if row["event"]["name"] == "shipment.check.failed")
        self.assertEqual(failure["level"], "ERROR")
        self.assertEqual(failure["error"]["type"], "ValueError")
