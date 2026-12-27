#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" == 2 && "$1" == --structure ]]; then
  # The historical content digest remains unchanged. Structural admission is
  # explicit so existing manifests do not silently acquire a different format.
  python3 - "$2" <<'PY_STRUCTURE'
import hashlib, json, os, stat, sys
from pathlib import Path
root = Path(sys.argv[1])
if root.is_symlink() or not root.is_dir():
    raise SystemExit('ERROR: structural input requires a regular directory')
records = []
ignored = {'__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache'}
def refuse_unreadable(error):
    raise error
for directory, folders, files in os.walk(root, followlinks=False, onerror=refuse_unreadable):
    for name in folders + files:
        path = Path(directory) / name
        info = path.lstat()
        if (path.is_symlink() or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
            raise SystemExit('ERROR: structural input requires regular source paths (unaliased files and directories): ' + str(path))
    folders[:] = [name for name in folders if name not in ignored]
    for name in folders + files:
        path = Path(directory) / name
        relative = path.relative_to(root).as_posix()
        if '\n' in relative:
            raise SystemExit('ERROR: newline filenames are outside the historical digest contract')
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            records.append((relative, 'directory'))
        elif name != '.DS_Store' and not name.endswith(('.pyc', '.pyo')):
            records.append((relative, 'regular', bool(info.st_mode & 0o111), hashlib.sha256(path.read_bytes()).hexdigest()))
payload = json.dumps(sorted(records), ensure_ascii=True, separators=(',', ':')).encode()
print(hashlib.sha256(payload).hexdigest())
PY_STRUCTURE
  exit
fi
if [[ "$#" -ne 1 ]]; then
  echo "usage: directory-tree-sha256.sh [--structure] <directory>" >&2
  exit 2
fi

target_dir="$1"
if [[ ! -d "${target_dir}" ]]; then
  echo "ERROR: missing directory ${target_dir}" >&2
  exit 1
fi

(
  cd "${target_dir}"
  find . \
    \( -type d \( \
      -name __pycache__ -o \
      -name .mypy_cache -o \
      -name .pytest_cache -o \
      -name .ruff_cache \
    \) -prune \) -o \
    \( -type f \
      ! -name .DS_Store \
      ! -name '*.py[co]' \
      -print \
    \) |
    LC_ALL=C sort |
    python3 -c '
import os
import subprocess
import sys

# Bounded batches preserve the sorted Perl shasum byte stream without per-file startup.
max_arguments = 125
max_argument_bytes = 32768
fixed_argument_bytes = sum(len(value) + 1 for value in (b"shasum", b"-a", b"256"))
batch = []
argument_bytes = fixed_argument_bytes

def hash_batch(paths):
    try:
        subprocess.run(["shasum", "-a", "256", *paths], check=True)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)

for line in sys.stdin.buffer:
    file_bytes = line[:-1] if line.endswith(b"\n") else line
    file_rel = os.fsdecode(file_bytes)
    size = len(file_bytes) + 1
    if fixed_argument_bytes + size > max_argument_bytes:
        print("ERROR: hash argument exceeds the bounded batch budget", file=sys.stderr)
        raise SystemExit(1)
    if batch and (len(batch) >= max_arguments or argument_bytes + size > max_argument_bytes):
        hash_batch(batch)
        batch = []
        argument_bytes = fixed_argument_bytes
    batch.append(file_rel)
    argument_bytes += size
if batch:
    hash_batch(batch)
'
) | shasum -a 256 | awk '{print $1}'
