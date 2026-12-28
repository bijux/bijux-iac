"""Normalize staged release bytes without claiming to reproduce upstream builds."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import stat
import tarfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def members(root):
    root = Path(root).absolute()
    require(root.is_dir() and not any(path.is_symlink() for path in (root, *root.parents)),
            "Archive payload must use an ordinary staged directory")
    result = []
    def visit(directory):
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda entry: entry.name):
                path = Path(entry.path)
                info = entry.stat(follow_symlinks=False)
                mode = info.st_mode
                require((stat.S_ISREG(mode) and info.st_nlink == 1) or stat.S_ISDIR(mode),
                        "Archive payload must contain only unaliased regular files and directories")
                relative = path.relative_to(root).as_posix()
                require(not any(character in relative for character in "\n\r\x00"), "Archive member name contains control characters")
                result.append((relative, path, stat.S_ISDIR(mode)))
                if stat.S_ISDIR(mode):
                    visit(path)
    visit(root)
    require(any(not directory for _, _, directory in result), "Archive payload is empty")
    return sorted(result)


def describe(root):
    rows = []
    for name, path, directory in members(root):
        mode = 0o755 if directory or path.stat().st_mode & 0o111 else 0o644
        if directory:
            rows.append({"path": name, "kind": "directory", "mode": mode})
        else:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            rows.append({"path": name, "kind": "file", "mode": mode, "size": path.stat().st_size, "sha256": digest})
    return rows


class DigestReader:
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.stream.read(size)
        self.digest.update(data)
        return data


def create(root, destination):
    root, destination = Path(root).absolute(), Path(destination).absolute()
    require(not destination.is_relative_to(root), "Archive output must remain outside its payload")
    require(not any(path.is_symlink() for path in (destination, *destination.parents)), "Archive output must not follow links")
    description = describe(root)
    population = [(row["path"], root / row["path"], row["kind"] == "directory") for row in description]
    expected = {row["path"]: row for row in description}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                # Keep the historical ./ member namespace; normalize all incidental metadata.
                for name, path, directory in [("", root, True), *population]:
                    info = tarfile.TarInfo("./" + name if name else ".")
                    info.uid = info.gid = info.mtime = 0
                    info.uname = info.gname = ""
                    info.mode = 0o755 if not name else expected[name]["mode"]
                    if directory:
                        info.type = tarfile.DIRTYPE
                        archive.addfile(info)
                    else:
                        info.size = expected[name]["size"]
                        with path.open("rb") as stream:
                            reader = DigestReader(stream)
                            archive.addfile(info, reader)
                            require(reader.digest.hexdigest() == expected[name]["sha256"] and not stream.read(1),
                                    "Archive payload changed while packaging")
    require(describe(root) == description, "Archive payload membership or bytes changed while packaging")
    payload = json.dumps(description, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"schema_version": 1, "normalization": "bijux-staged-archive-v1",
            "payload_sha256": hashlib.sha256(payload).hexdigest(), "archive_sha256": digest,
            "archive_size": destination.stat().st_size, "members": description}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(create(args.source, args.archive), sort_keys=True))
    except (ValueError, OSError, tarfile.TarError) as error:
        raise SystemExit(str(error)) from None
