"""Admit the approved ORAS archive and Linux executable before extraction or use."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tarfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

LOCK = Path(__file__).with_name("oras.lock.json")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_lock(path=LOCK, version="1.2.3", *, data=None):
    if data is None:
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024 * 1024,
                "Approved ORAS verification data is unavailable")
        data = path.read_bytes()
    require(isinstance(data, bytes) and 0 < len(data) <= 1024 * 1024, "Bounded approved ORAS lock bytes are required")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate approved ORAS lock key")
            result[key] = value
        return result
    value = json.loads(data, object_pairs_hook=unique)
    fields = {"schema_version", "version", "platform", "release_url", "checksums_url", "url",
              "archive_size", "archive_sha256", "executable_size", "executable_sha256"}
    require(isinstance(value, dict) and set(value) == fields and type(value["schema_version"]) is int
            and value["schema_version"] == 1 and value["version"] == version == "1.2.3"
            and value["platform"] == "linux/amd64", "Unapproved ORAS version or platform")
    base = "https://github.com/oras-project/oras/releases/"
    require(value["release_url"] == base + "tag/v1.2.3"
            and value["checksums_url"] == base + "download/v1.2.3/oras_1.2.3_checksums.txt"
            and value["url"] == base + "download/v1.2.3/oras_1.2.3_linux_amd64.tar.gz",
            "ORAS acquisition must use the approved official release")
    for name in ("archive", "executable"):
        require(isinstance(value[name + "_sha256"], str)
                and re.fullmatch(r"[a-f0-9]{64}", value[name + "_sha256"])
                and type(value[name + "_size"]) is int and 0 < value[name + "_size"] <= 32 * 1024 * 1024,
                "Complete ORAS archive and executable verification data is required")
    return value


def native_platform():
    require(platform.system() == "Linux" and platform.machine() == "x86_64",
            "Archive publication supports only native Linux AMD64")


def ordinary(path):
    path = Path(path).absolute()
    require(not any(member.is_symlink() for member in (path, *path.parents)), "ORAS cache must not follow links")
    require(not path.exists() or path.is_file(), "ORAS cache entry must be a regular file")
    return path


def verified(data, lock, name):
    require(len(data) == lock[name + "_size"]
            and hashlib.sha256(data).hexdigest() == lock[name + "_sha256"],
            f"ORAS {name} bytes differ from the approved identity")
    if name == "executable":
        require(data[:7] == b"\x7fELF\x02\x01\x01" and len(data) >= 20 and data[18:20] == b"\x3e\x00",
                "ORAS executable must be a Linux ELF64 little-endian AMD64 binary")


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        parsed = urlsplit(newurl)
        require(parsed.scheme == "https" and parsed.hostname in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
            and not parsed.username and not parsed.password and parsed.port in {None, 443},
            "ORAS release redirect left approved public hosts")
        return super().redirect_request(request, fp, code, message, headers, newurl)


def download(url, limit):
    # Release acquisition never inherits a token, proxy, or other publisher credential.
    with build_opener(ProxyHandler({}), PublicRedirect()).open(url, timeout=30) as response:
        return response.read(limit + 1)


def extract_executable(data, lock):
    verified(data, lock, "archive")
    # No tar member is parsed or extracted until the complete archive digest passes.
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        matches = [member for member in archive if member.name == "oras"]
        require(len(matches) == 1 and matches[0].isreg() and matches[0].size == lock["executable_size"],
                "Approved ORAS archive must contain one regular executable")
        executable = archive.extractfile(matches[0]).read(lock["executable_size"] + 1)
    verified(executable, lock, "executable")
    return executable


def install(cache, *, version="1.2.3", lock_path=LOCK, fetch=download, lock_bytes=None):
    native_platform()
    lock = read_lock(lock_path, version) if lock_bytes is None else read_lock(lock_path, version, data=lock_bytes)
    cache = Path(cache).absolute()
    require(not any(member.is_symlink() for member in (cache, *cache.parents)), "ORAS cache must not follow links")
    cache.mkdir(parents=True, exist_ok=True)
    archive_path = ordinary(cache / "oras_1.2.3_linux_amd64.tar.gz")
    if archive_path.exists():
        data = archive_path.read_bytes()
    else:
        data = fetch(lock["url"], lock["archive_size"])
        verified(data, lock, "archive")
        with archive_path.open("xb") as stream:
            stream.write(data)
    verified(data, lock, "archive")
    executable_path = ordinary(cache / "oras")
    if executable_path.exists():
        verified(executable_path.read_bytes(), lock, "executable")
    else:
        executable = extract_executable(data, lock)
        with executable_path.open("xb") as stream:
            stream.write(executable)
        executable_path.chmod(0o755)
    require(os.access(executable_path, os.X_OK), "Approved ORAS executable is not executable")
    return executable_path


def qualify(executable, *, lock_path=LOCK, lock_bytes=None, execute=None):
    native_platform()
    lock = read_lock(lock_path) if lock_bytes is None else read_lock(lock_path, data=lock_bytes)
    executable = ordinary(executable)
    verified(executable.read_bytes(), lock, "executable")
    run = subprocess.run if execute is None else execute
    require(callable(run), "Bounded approved ORAS execution capability is unavailable")
    result = run([str(executable), "version"], check=True, text=True, capture_output=True,
                            env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}, timeout=15)
    require(type(getattr(result, "returncode", None)) is int and result.returncode == 0
            and isinstance(result.stdout, str), "Approved ORAS version execution failed")
    require(re.search(r"^Version:\s+1\.2\.3\s*$", result.stdout, re.MULTILINE), "ORAS runtime version differs")
    return {"version": lock["version"], "platform": lock["platform"],
            "archive_sha256": lock["archive_sha256"], "executable_sha256": lock["executable_sha256"],
            "runtime_version": result.stdout.strip()}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--version", default="1.2.3")
    args = parser.parse_args()
    try:
        executable = install(args.cache, version=args.version)
        receipt = qualify(executable)
        print(json.dumps(receipt, sort_keys=True))
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"oras_path={executable}\n")
    except (ValueError, OSError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        raise SystemExit(str(error)) from None
