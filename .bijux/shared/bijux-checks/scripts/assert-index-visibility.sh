#!/usr/bin/env bash
set -euo pipefail

python3 - "$1" <<'PY'
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1]).resolve()

def git(*arguments):
    return subprocess.run(["git", "-C", str(root), *arguments], check=True,
                          capture_output=True, text=True).stdout

try:
    if Path(git("rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise ValueError("refresh requires an exact Git checkout root")
    defaults = {
        "core.filemode": True, "core.ignorestat": False, "core.sparseCheckout": False,
        "core.sparseCheckoutCone": False, "index.sparse": False,
        "core.splitIndex": False, "core.untrackedCache": False, "core.trustctime": True,
    }
    for name, expected in defaults.items():
        default = "true" if expected else "false"
        if git("config", "--bool", f"--default={default}", "--get", name).strip() != default:
            raise ValueError(f"ordinary checkout configuration required: {name}")
    if git("config", "--default=default", "--get", "core.checkStat").strip().lower() != "default":
        raise ValueError("ordinary stat checks required: core.checkStat")
    monitor = git("config", "--default=", "--get", "core.fsmonitor").strip().lower()
    if monitor not in {"", "false", "no", "off", "0"}:
        raise ValueError("configured filesystem monitor is unsupported")
    if git("rev-parse", "--shared-index-path").strip():
        raise ValueError("shared split index is unsupported")
    # Inspect visibility flags without refreshing, expanding or rewriting the index.
    for option in ("-v", "-f"):
        if any(record and not record.startswith("H ")
               for record in git("ls-files", "--sparse", option, "-z").split("\0")):
            raise ValueError("flags must expose every tracked path")
except (OSError, ValueError, subprocess.CalledProcessError) as error:
    print(f"ERROR: index visibility must be established before refresh: {error}", file=sys.stderr)
    sys.exit(1)
PY
