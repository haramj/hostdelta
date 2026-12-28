import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock

from examples import agent_consumer

UNTIL = "2026-09-25T10:00:00Z"
PRIVATE = "synthetic-content-not-for-diagnostics"


def brief(code=0, **fields):
    report = {"type": "brief", "schema_version": 1, "window": {"until": UNTIL},
              "findings": [{"summary": PRIVATE}], "coverage": {"collection_ok": True}}
    report.update(fields)
    return subprocess.CompletedProcess([], code, json.dumps(report).encode(), PRIVATE.encode())


def run_cycle(*responses, process=agent_consumer.print_summary, args=()):
    runner = Mock(side_effect=responses)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = agent_consumer.main(args, run=runner, process=process)
    return status, runner.call_args_list, out.getvalue(), err.getvalue()


class AgentConsumerTests(unittest.TestCase):
    def test_success_and_warning_process_then_ack_exact_window(self):
        for code in (0, 2):
            with self.subTest(code=code):
                status, calls, output, error = run_cycle(
                    brief(code), subprocess.CompletedProcess([], 0),
                    args=["--brief-timeout", "1.5", "--ack-timeout", "2"],
                )
                self.assertEqual((status, error), (0, ""))
                self.assertEqual(json.loads(output)["findings"], [{"summary": PRIVATE}])
                self.assertEqual(calls[0].args[0], ["hostdelta", "brief", "--consumer", "health-agent", "--json",
                                                   "--fail-on", "warning", "--require-coverage"])
                self.assertEqual(calls[1].args[0], ["hostdelta", "ack", "--consumer", "health-agent",
                                                   "--until", UNTIL, "--json"])
                self.assertEqual([c.kwargs["timeout"] for c in calls], [1.5, 2])
                self.assertTrue(all(not c.kwargs.get("shell") for c in calls))

    def test_failed_poll_never_processes_or_acks(self):
        for response in (subprocess.TimeoutExpired("brief", 1, stderr=PRIVATE), OSError(PRIVATE), brief(1)):
            with self.subTest(response=type(response).__name__):
                processor = Mock()
                status, calls, out, err = run_cycle(response, process=processor)
                self.assertEqual((status, len(calls), out), (1, 1, ""))
                processor.assert_not_called()
                self.assertNotIn(PRIVATE, err)
                self.assertIn("not acknowledged", err)

    def test_invalid_brief_never_processes_or_acks(self):
        for response in (
            subprocess.CompletedProcess([], 0, ("invalid " + PRIVATE).encode()),
            subprocess.CompletedProcess([], 2, b"[]"),
            brief(schema_version=True), brief(schema_version=2), brief(type="ack"),
            brief(findings={}), brief(coverage=[]), brief(coverage={}), brief(window={}),
            brief(window={"until": PRIVATE}), brief(window={"until": "2026-09-25T10:00:00"}),
        ):
            with self.subTest(payload=response.stdout):
                processor = Mock()
                status, calls, out, err = run_cycle(response, process=processor)
                self.assertEqual((status, len(calls), out), (1, 1, ""))
                processor.assert_not_called()
                self.assertIn("Invalid", err)
                self.assertNotIn(PRIVATE, err)

    def test_gap_reports_remain_visible_but_are_not_acknowledged(self):
        for response in (brief(3), brief(2, coverage={"collection_ok": False})):
            with self.subTest(code=response.returncode):
                status, calls, out, err = run_cycle(response)
                self.assertEqual((status, len(calls)), (3, 1))
                self.assertIn("coverage", json.loads(out))
                self.assertIn("collection gap", err)
                self.assertNotIn(PRIVATE, err)

    def test_processing_failure_does_not_echo_exception_or_ack(self):
        processor = Mock(side_effect=RuntimeError(PRIVATE))
        status, calls, out, err = run_cycle(brief(2), process=processor)
        self.assertEqual((status, len(calls), out), (1, 1, ""))
        processor.assert_called_once()
        self.assertIn("Processing failed", err)
        self.assertNotIn(PRIVATE, err)

    def test_ack_failures_do_not_retry_or_log_arbitrary_errors(self):
        for response, expected in ((subprocess.TimeoutExpired("ack", 1, stderr=PRIVATE), "outcome unknown"),
                                   (subprocess.CompletedProcess([], 1, b"", PRIVATE), "exited 1"),
                                   (OSError(PRIVATE), "Could not run")):
            with self.subTest(expected=expected):
                status, calls, out, err = run_cycle(brief(), response)
                self.assertEqual((status, len(calls)), (1, 2))
                self.assertIn("coverage", json.loads(out))
                self.assertIn(expected, err)
                self.assertNotIn(PRIVATE, err)

    def test_timeouts_must_be_finite_and_positive(self):
        for flag in ("--brief-timeout", "--ack-timeout"):
            for value in ("-1", "0", "inf", "nan", "3601"):
                with self.subTest(flag=flag, value=value), self.assertRaises(SystemExit) as exc:
                    run_cycle(args=[flag, value])
                self.assertEqual(exc.exception.code, 2)
