#!/usr/bin/env python3
"""Retain recipe status without replacing the repository's configured shell."""
from pathlib import Path
import sys

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.execution import shell

if __name__ == "__main__":
    raise SystemExit(shell(sys.argv[1:]))
