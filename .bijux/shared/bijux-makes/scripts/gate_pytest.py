#!/usr/bin/env python3
"""Run the installed pytest with native selection and outcome receipts."""
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.pytest_observer import main
from gate_reporting.refusal import record

if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except (OSError, ValueError, ModuleNotFoundError) as error:
        if not os.environ.get("BIJUX_GATE_REPORT_DIR"):
            raise
        record(os.environ["BIJUX_GATE_REPORT_DIR"], "pytest", error)
        code = 2
    raise SystemExit(code)
