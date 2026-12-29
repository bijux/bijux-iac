"""Protect checkout identity, consumer work and the complete generated commit."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-C", str(root), *arguments], check=True,
                          capture_output=True, text=True).stdout.strip()


def admit_index_visibility(root: Path) -> None:
    """Refuse hidden or partial index views without refreshing or changing flags."""
    defaults = {
        "core.ignorestat": False, "core.sparseCheckout": False,
        "core.sparseCheckoutCone": False, "index.sparse": False,
        "core.splitIndex": False, "core.untrackedCache": False, "core.trustctime": True,
    }
    for name, expected in defaults.items():
        default = "true" if expected else "false"
        if git(root, "config", "--bool", f"--default={default}", "--get", name) != default:
            raise ValueError(f"index visibility requires ordinary checkout configuration: {name}")
    if git(root, "config", "--default=default", "--get", "core.checkStat").lower() != "default":
        raise ValueError("index visibility requires ordinary stat checks: core.checkStat")
    monitor = git(root, "config", "--default=", "--get", "core.fsmonitor").lower()
    if monitor not in {"", "false", "no", "off", "0"}:
        raise ValueError("index visibility refuses a configured filesystem monitor: core.fsmonitor")
    if git(root, "rev-parse", "--shared-index-path"):
        raise ValueError("index visibility refuses a shared split index")
    # -v exposes assume-unchanged and -f exposes fsmonitor-valid. --sparse
    # retains sparse-directory entries so inspection never expands the index.
    for option in ("-v", "-f"):
        for record in git(root, "ls-files", "--sparse", option, "-z").split("\0"):
            if record and not record.startswith("H "):
                raise ValueError("index flags must expose every tracked path before synchronization")


def admit_git_attributes(root: Path, paths: set[str]) -> set[str]:
    """Admit only untransformed attributes and explicitly qualified auto/LF paths."""
    if git(root, "config", "--default=false", "--get", "core.autocrlf").lower() not in {"false", "no", "off", "0"}:
        raise ValueError("transforming Git configuration is unsupported: core.autocrlf")
    if git(root, "config", "--default=native", "--get", "core.eol").lower() not in {"native", "lf"}:
        raise ValueError("transforming Git configuration is unsupported: core.eol")
    if not paths:
        return set()
    result = subprocess.run(["git", "-C", str(root), "check-attr", "-z", "--stdin",
                             "filter", "working-tree-encoding", "ident", "text", "eol"],
                            input=("\0".join(sorted(paths)) + "\0").encode(), check=True, capture_output=True)
    fields = result.stdout.split(b"\0")
    if fields[-1:] != [b""] or (len(fields) - 1) % 3:
        raise ValueError("cannot qualify complete Git attributes")
    attributes: dict[str, dict[str, bytes]] = {}
    for index in range(0, len(fields) - 1, 3):
        path, attribute, value = fields[index:index + 3]
        attributes.setdefault(os.fsdecode(path), {})[os.fsdecode(attribute)] = value
    names = {"filter", "working-tree-encoding", "ident", "text", "eol"}
    if set(attributes) != paths or any(set(values) != names for values in attributes.values()):
        raise ValueError("cannot qualify complete Git attributes")
    qualified = set()
    for path, values in attributes.items():
        for attribute in ("filter", "working-tree-encoding", "ident"):
            if values.get(attribute) not in {b"unspecified", b"unset"}:
                raise ValueError(f"transforming Git attribute is unsupported: {path} {attribute}")
        text, eol = values.get("text"), values.get("eol")
        if text == b"auto" and eol == b"lf":
            qualified.add(path)
        elif text == b"unset" and eol in {b"unspecified", b"unset", b"lf"}:
            continue
        elif text == b"unspecified" and eol in {b"unspecified", b"unset"}:
            continue
        else:
            raise ValueError(f"transforming Git attribute is unsupported: {path} text/eol")
    return qualified


def admit_raw_tracked_bytes(root: Path, *, exclude: frozenset[str] | set[str] = frozenset()) -> None:
    """Detect worktree edits that Git's clean conversion can otherwise hide."""
    records = subprocess.run(["git", "-C", str(root), "ls-files", "--stage", "-z"],
                             check=True, capture_output=True).stdout.split(b"\0")
    for record in filter(None, records):
        metadata, raw_path = record.split(b"\t", 1)
        mode, identity, stage = metadata.split()
        relative = os.fsdecode(raw_path)
        if relative in exclude:
            continue
        if stage != b"0" or mode not in {b"100644", b"100755", b"120000"}:
            raise ValueError(f"raw tracked bytes require a regular or symbolic Git entry: {relative}")
        path = root / relative
        try:
            for parent in path.relative_to(root).parents:
                if parent != Path('.') and (root / parent).is_symlink():
                    raise ValueError(f"raw tracked bytes require unaliased ancestors: {relative}")
            info = path.lstat()
            if len(identity) not in {40, 64}:
                raise ValueError(f"raw tracked bytes require a supported object identity: {relative}")
            digest = hashlib.sha1() if len(identity) == 40 else hashlib.sha256()
            if mode == b"120000" and stat.S_ISLNK(info.st_mode):
                content = os.fsencode(os.readlink(path))
                if path.lstat().st_ino != info.st_ino:
                    raise ValueError(f"raw tracked bytes changed during inspection: {relative}")
                digest.update(b"blob " + str(len(content)).encode() + b"\0" + content)
            elif mode != b"120000" and stat.S_ISREG(info.st_mode):
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
                with os.fdopen(descriptor, "rb") as stream:
                    opened = os.fstat(stream.fileno())
                    if not stat.S_ISREG(opened.st_mode) or (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
                        raise ValueError(f"raw tracked bytes changed during inspection: {relative}")
                    digest.update(b"blob " + str(opened.st_size).encode() + b"\0")
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                    after = os.fstat(stream.fileno())
                    if (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) != (
                        after.st_size, after.st_mtime_ns, after.st_ctime_ns
                    ) or (path.lstat().st_dev, path.lstat().st_ino) != (opened.st_dev, opened.st_ino):
                        raise ValueError(f"raw tracked bytes changed during inspection: {relative}")
            else:
                raise ValueError(f"raw tracked bytes require the indexed file type: {relative}")
        except OSError as error:
            raise ValueError(f"raw tracked bytes are unavailable: {relative}") from error
        if digest.hexdigest().encode() != identity:
            raise ValueError(f"preserve raw tracked bytes before synchronization: {relative}")


def admit_reviewed_bytes(root: Path, reviewed: dict[str, tuple[bytes, bool] | None]) -> None:
    """Refuse candidates Git would normalize before any managed output is written."""
    paths = {path for path, value in reviewed.items() if value is not None}
    for relative in admit_git_attributes(root, paths):
        body = reviewed[relative][0]
        # Reject all CRLF under auto/LF, even when Git might classify the file as
        # binary. This avoids invoking a potentially changing clean filter while
        # proving the accepted text bytes cannot undergo newline conversion.
        if b"\r\n" in body:
            raise ValueError(f"generated bytes would be transformed by Git: {relative}")


def admit_checkout(root: Path, repository: str, *, branch: str | None = None) -> dict:
    root = root.resolve()
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError(f"target must be an exact repository root: {repository}")
    origin = git(root, "remote", "get-url", "origin").removesuffix(".git")
    allowed = {f"https://github.com/bijux/{repository}", f"git@github.com:bijux/{repository}",
               f"https://gitlab.com/bijux-oss/{repository}", f"git@gitlab.com:bijux-oss/{repository}",
               f"https://gitlab.com/bijux/{repository}", f"git@gitlab.com:bijux/{repository}"}
    if origin not in allowed:
        raise ValueError(f"target origin does not identify {repository}: {origin}")
    if git(root, "config", "--bool", "--default=true", "--get", "core.filemode") != "true":
        raise ValueError(f"checkout must track executable modes during synchronization: {repository}")
    current = git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch is not None and current != branch:
        raise ValueError(f"target branch must be {branch}: {repository} is on {current}")
    admit_index_visibility(root)
    tracked = set(git(root, "ls-files", "-z").split("\0")) - {""}
    if admit_git_attributes(root, tracked):
        admit_raw_tracked_bytes(root)
    if git(root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError(f"preserve staged, unstaged and untracked target work before synchronization: {repository}")
    common = Path(git(root, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = root / common
    return dict(root=root, common=common.resolve(), branch=current, head=git(root, "rev-parse", "HEAD"))


def admit_paths(root: Path, paths: set[str]) -> None:
    """Reject aliases and special files, including ignored inputs at owned paths."""
    root = root.resolve()
    for relative in sorted(paths):
        parts = PurePosixPath(relative)
        if parts.is_absolute() or not parts.parts or any(p in {".", ".."} for p in parts.parts):
            raise ValueError(f"managed path must be bounded: {relative}")
        current = root
        for index, part in enumerate(parts.parts):
            current /= part
            if not os.path.lexists(current):
                continue
            mode = current.lstat()
            if stat.S_ISLNK(mode.st_mode) or not (stat.S_ISDIR(mode.st_mode) or stat.S_ISREG(mode.st_mode)):
                raise ValueError(f"managed paths require regular files and directories: {relative}")
            if stat.S_ISREG(mode.st_mode) and (mode.st_nlink != 1 or index != len(parts.parts) - 1):
                raise ValueError(f"managed path aliases or file ancestors are unsupported: {relative}")
            if index == len(parts.parts) - 1 and stat.S_ISDIR(mode.st_mode):
                raise ValueError(f"managed file destination is a directory: {relative}")
    # Source-only fixture generation can use a fresh directory. Existing Git
    # destinations must preserve every local preimage, including ignored files.
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    if result.returncode == 0 and Path(result.stdout.strip()).resolve() == root:
        admit_index_visibility(root)
        admit_git_attributes(root, paths)
        selected = sorted(paths)
        for record in git(root, "ls-files", "--stage", "-z", "--", *selected).split("\0"):
            if not record:
                continue
            metadata, relative = record.split("\t", 1)
            mode, _, stage = metadata.split()
            path = root / relative
            if mode not in {"100644", "100755"} or stage != "0":
                raise ValueError(f"managed Git entries require unambiguous regular-file modes: {relative}")
            if path.is_file() and bool(path.stat().st_mode & 0o111) != (mode == "100755"):
                raise ValueError(f"preserve local managed executable changes before synchronization: {relative}")
        for arguments in (("diff", "--name-only", "--"),
                          ("diff", "--cached", "--name-only", "--"),
                          ("ls-files", "--others", "--")):
            if git(root, *arguments, *selected):
                raise ValueError("preserve local managed changes before synchronization")


def refuse_legacy_trees(root: Path, repository: str) -> None:
    if repository == "bijux-std":
        return
    for name in ("bijux-docs", "bijux-makes-py", "bijux-checks", "bijux-gh"):
        path = root / "shared" / name
        if os.path.lexists(path):
            raise ValueError(f"preserve potentially mixed-ownership legacy tree before synchronization: shared/{name}")


def commit_paths(root: Path, owned: set[str], message: str, *,
                 reviewed: dict[str, tuple[bytes, bool] | None] | None = None) -> bool:
    """Stage a finite reviewed set and compare the entire index and resulting tree."""
    admit_index_visibility(root)
    qualified = admit_git_attributes(root, owned)
    if git(root, "diff", "--cached", "--name-only"):
        raise ValueError("preserve the pre-existing index before generated staging")
    changed = set(git(root, "diff", "--name-only", "-z", "HEAD").split("\0")) - {""}
    changed.update(set(git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")) - {""})
    if not changed:
        return False
    if not changed <= owned:
        raise ValueError(f"generated change escaped the reviewed owned path set: {sorted(changed - owned)}")
    if reviewed is None or set(reviewed) != owned:
        raise ValueError("generated staging requires a complete independently reviewed byte and mode plan")
    if qualified:
        admit_raw_tracked_bytes(root, exclude=owned)
        admit_reviewed_bytes(root, reviewed)
    for relative in sorted(changed):
        expected = reviewed[relative]
        path = root / relative
        if expected is None:
            if os.path.lexists(path):
                raise ValueError(f"reviewed deletion still has a worktree path: {relative}")
        elif (path.is_symlink() or not path.is_file() or path.read_bytes() != expected[0]
              or bool(path.stat().st_mode & 0o111) != expected[1]):
            raise ValueError(f"generated bytes or mode differ from reviewed plan: {relative}")
    parent = git(root, "rev-parse", "HEAD")
    git(root, "--literal-pathspecs", "add", "--all", "--", *sorted(changed))
    staged = set(git(root, "diff", "--cached", "--name-only", "-z", parent).split("\0")) - {""}
    if staged != changed or git(root, "diff", "--name-only"):
        raise ValueError("complete generated index differs from reviewed changes")
    indexed = {}
    for record in git(root, "ls-files", "--stage", "-z", "--", *sorted(changed)).split("\0"):
        if record:
            metadata, relative = record.split("\t", 1)
            mode, identity, stage = metadata.split()
            if relative in indexed or stage != "0":
                raise ValueError("generated index contains an ambiguous entry")
            indexed[relative] = mode, identity
    for relative in sorted(changed):
        expected = reviewed[relative]
        if expected is None:
            if relative in indexed:
                raise ValueError(f"reviewed deletion remains in the generated index: {relative}")
            continue
        mode, identity = indexed.get(relative, (None, None))
        if mode != ("100755" if expected[1] else "100644"):
            raise ValueError(f"staged mode differs from reviewed plan: {relative}")
        body = subprocess.check_output(["git", "-C", str(root), "cat-file", "blob", identity])
        if body != expected[0]:
            raise ValueError(f"staged blob differs from reviewed generation plan: {relative}")
    if qualified:
        admit_raw_tracked_bytes(root)
    tree = git(root, "write-tree")
    git(root, "commit", "-m", message)
    if git(root, "rev-parse", "HEAD^{tree}") != tree or git(root, "rev-parse", "HEAD^") != parent:
        raise ValueError("resulting generated commit differs from the complete reviewed tree or parent")
    committed = set(git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD").split("\0")) - {""}
    if committed != changed:
        raise ValueError("complete generated commit diff differs from reviewed owned paths")
    return True
