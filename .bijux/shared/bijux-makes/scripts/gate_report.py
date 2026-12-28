#!/usr/bin/env python3
"""Expose effective membership through the repository's native Make entrypoint."""
from pathlib import Path
import sys

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
