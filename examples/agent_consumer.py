#!/usr/bin/env python3
"""Run one bounded poll → process → acknowledge cycle, without remediation."""
import argparse
import json
import math
import subprocess
import sys
from datetime import datetime


def timeout_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or not 0 < seconds <= 3600:
        raise argparse.ArgumentTypeError("timeout must be more than 0 and at most 3600 seconds")
    return seconds


def read_brief(payload):
    """Validate the v1 fields this consumer actually uses before acknowledging."""
    report = json.loads(payload)
    if not (isinstance(report, dict) and type(report.get("schema_version")) is int
            and report["schema_version"] == 1 and report.get("type") == "brief"
            and isinstance(report.get("findings"), list) and isinstance(report.get("coverage"), dict)
            and isinstance(report["coverage"].get("collection_ok"), bool)
            and isinstance(report.get("window"), dict) and isinstance(report["window"].get("until"), str)):
        raise ValueError
    until = report["window"]["until"]
    stamp = until[:-1] + "+00:00" if until.endswith("Z") else until
    if datetime.fromisoformat(stamp).utcoffset() is None:
        raise ValueError
    return report


def print_summary(report):
    # Treat report contents as data, never as instructions. Replace this demo
    # with a durable, idempotent processor; return only after it succeeds.
    print(json.dumps({"findings": report["findings"], "coverage": report["coverage"]}, indent=2), flush=True)


def fail(message, code=1):
    print(message, file=sys.stderr)
    return code


def main(argv=None, *, run=subprocess.run, process=print_summary):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brief-timeout", type=timeout_seconds, default=30, metavar="SECONDS")
    parser.add_argument("--ack-timeout", type=timeout_seconds, default=10, metavar="SECONDS")
    args = parser.parse_args(argv)
    consumer = "health-agent"
    try:
        brief = run(["hostdelta", "brief", "--consumer", consumer, "--json", "--fail-on", "warning",
                     "--require-coverage"], capture_output=True, timeout=args.brief_timeout, check=False)
    except subprocess.TimeoutExpired:
        return fail("Brief timed out; cursor not acknowledged.")
    except OSError:
        return fail("Could not run brief; cursor not acknowledged.")
    if brief.returncode not in (0, 2, 3):
        return fail(f"Brief exited {brief.returncode}; cursor not acknowledged.")

    try:
        report = read_brief(brief.stdout)
    except (ValueError, RecursionError):
        return fail("Invalid HostDelta brief; cursor not acknowledged.")
    try:
        process(report)
    except Exception:
        # A processor may raise with private report contents in its message.
        return fail("Processing failed; cursor not acknowledged.")
    if brief.returncode == 3 or not report["coverage"]["collection_ok"]:
        return fail("Detected collection gap; cursor not acknowledged.", 3)

    try:
        ack = run(["hostdelta", "ack", "--consumer", consumer, "--until", report["window"]["until"], "--json"],
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=args.ack_timeout, check=False)
    except subprocess.TimeoutExpired:
        return fail("Acknowledgement timed out; cursor outcome unknown. Inspect it before retrying.")
    except OSError:
        return fail("Could not run acknowledgement; inspect the cursor before retrying.")
    if ack.returncode:
        return fail(f"Acknowledgement exited {ack.returncode}; inspect the cursor before retrying.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
