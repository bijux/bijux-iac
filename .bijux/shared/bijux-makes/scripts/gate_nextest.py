#!/usr/bin/env python3
"""Observe the existing nextest command through its native inventories and JUnit."""
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.nextest_observer import run
from gate_reporting.refusal import record

if __name__ == "__main__":
    try:
        code = run(sys.argv[1:], os.environ["BIJUX_GATE_REPORT_DIR"])
    except (OSError, ValueError) as error:
        record(os.environ["BIJUX_GATE_REPORT_DIR"], "nextest", error)
        code = 2
    raise SystemExit(code)
