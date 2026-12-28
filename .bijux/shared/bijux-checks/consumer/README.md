# Registration-free standards consumption

`bijux-std.py` reads a consumer-owned `bijux-std.json` in an explicit root. It
supports a Rust crate or Cargo workspace, Python and Node projects, and roots
without product manifests or Git repositories. Repository names, Bijux
installations, callbacks and upstream registration are not inputs. Embedded
standards declarations are refused so there is one configuration authority.

## Declaration and trust

The [version-1 schema](declaration.schema.json) requires:

```json
{
  "schema": 1,
  "source": {
    "url": "https://github.com/bijux/bijux-std.git",
    "revision": "FULL_REVIEWED_LOWERCASE_STD_COMMIT_SHA"
  },
  "capabilities": ["rust"]
}
```

Replace the illustrative revision with a full 40-character lowercase Git SHA.
Only the canonical public GitHub HTTPS source is supported. Alternate hosts,
mutable refs, abbreviated SHAs and source fallback refuse. Selecting a revision
is the consumer's explicit trust decision: matching origin and commit establish
byte identity, not human approval, accepted-main membership or release signature.
Review the exact source before executing its bootstrap or Make commands.

The broad capability inventory comes from the pinned source's existing
`bijux-std-checks.yml`: `common`, `rust`, `python`, `node`, `docs` and `gitlab`.
`common` is required and includes the existing CI, Make, checks and GitHub source
libraries. Files are copied below `.bijux/shared/`; GitHub sources there create no
provider-discovered workflows, publication entrypoints or permissions. Independent
finer component selection and generated workflow adoption remain separate work.

## Bootstrap and commands

The host contract is Python 3.11 or later and Git on Linux/macOS, amd64/arm64.
No container engine, YAML package, GitHub token, GitHub CLI, privileged inventory
or Bijux installation is required. Unsupported hosts refuse before mutation.
Platform admission does not claim native execution on every admitted host.

From a fresh consumer root, choose a reviewed full SHA containing this interface.
This explicit bootstrap requires its cache destination to be absent:

```sh
STD_REVISION=FULL_REVIEWED_LOWERCASE_STD_COMMIT_SHA
STD_SOURCE="artifacts/bijux-std/sources/$STD_REVISION"
(
set -eu
python3 -c 'import re,sys; assert re.fullmatch("[0-9a-f]{40}", sys.argv[1])' "$STD_REVISION"
python3 -B - "$STD_REVISION" <<'PY_BOOTSTRAP'
import os, platform, re, shutil, subprocess, sys
from pathlib import Path
revision = sys.argv[1]
if not re.fullmatch('[0-9a-f]{40}', revision):
    raise SystemExit('Bootstrap requires a full reviewed lowercase commit SHA')
if (sys.version_info < (3, 11) or platform.system() not in ('Darwin', 'Linux')
        or platform.machine().lower() not in ('arm64', 'aarch64', 'x86_64', 'amd64')):
    raise SystemExit('Bootstrap requires Python >=3.11 on Linux/macOS amd64/arm64')
root = Path.cwd()
source = root / 'artifacts/bijux-std/sources' / revision
for member in (source, *source.parents):
    if member.is_symlink() or (member.exists() and not member.is_dir()):
        raise SystemExit('Bootstrap refuses aliased or non-directory cache paths')
if source.exists():
    raise SystemExit('Bootstrap refuses an existing destination; use verified materialize')
environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0')
def git(*arguments):
    result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull,
        '-c', 'core.fsmonitor=false', '-c', 'protocol.ext.allow=never',
        '-c', 'protocol.file.allow=never', '-C', str(source), *arguments],
        env=environment, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError('Exact public bootstrap failed; no source fallback was selected')
    return result.stdout.decode().strip()
source.mkdir(parents=True)
identity = (source.stat().st_dev, source.stat().st_ino)
try:
    git('init', '--quiet')
    git('remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git')
    git('fetch', '--quiet', '--depth', '1', 'origin', revision)
    git('checkout', '--quiet', '--detach', 'FETCH_HEAD')
    if ((source / '.git').is_symlink() or not (source / '.git').is_dir()
            or git('rev-parse', '--show-toplevel') != str(source)
            or git('rev-parse', 'HEAD') != revision
            or git('config', '--get-all', 'remote.origin.url') != 'https://github.com/bijux/bijux-std.git'):
        raise RuntimeError('Bootstrap physical repository, origin or commit identity differs')
except BaseException:
    if not source.is_symlink() and source.exists() and (source.stat().st_dev, source.stat().st_ino) == identity:
        shutil.rmtree(source)
    raise
PY_BOOTSTRAP
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . declare --revision "$STD_REVISION" --capability rust
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . materialize --offline
)
```

An existing declaration can use an already reviewed CLI to explicitly
`materialize` its exact public source. Existing caches are verified, never
silently refreshed or replaced. Missing/corrupt caches fail; investigate and
explicitly restore corrupt caches from the reviewed source. `--offline` requires
an existing cache. The consumer decides whether to ignore `artifacts/` in Git.

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . discover
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . check
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . plan
```

Discovery can report an unavailable source. Check and plan require exact verified
materialization. None fetches, creates caches, stages or commits. Source blobs,
execute intent, package digests and complete membership are verified independently
of index assume-unchanged flags. Git optional index refresh and Python bytecode
writes are disabled. There are no registration or provider-inventory API calls.

Plan lists every owned create, replacement and removal, including before/after
hashes and execute intent. Review its digest before explicit application:

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . update --plan-sha256 REVIEWED_PLAN_SHA256
```

Update never fetches, stages, commits or changes branches. It re-observes source,
declaration and managed files before applying. Stale plans, conflicts, staged
paths that would change, modified files, unowned collisions and aliases refuse.
Unrelated staged, unstaged and untracked work remains intact. An already installed
desired state returns `unchanged`, including with its original reviewed digest.

Exit codes: `0` for valid discovery/materialization/plan, matched check, successful
update/recovery; `1` for check drift; `2` for unavailable/invalid inputs, conflicts
or unsafe operations. Operational stdout is schema-1 JSON. Argument syntax errors
use ordinary stderr and exit 2.

## Ownership, interruption and rollback

`.bijux/standards/managed.json` records complete file ownership. Its old population
and hashes must independently match the retained old source: deleting a receipt
row cannot discard ownership. Installed source files normalize to 0644/0755
according to committed execute intent. Product manifests, Makefile entrypoints,
independent documentation/policy pins and `.github/` remain consumer-owned.

A kernel lock permits one writer. Files and durable backups are staged below
`artifacts/bijux-std/transactions/` before the active intent and first target
replacement. Each file replacement is atomic; the full population is not one
filesystem operation. Use the same local filesystem for consumer/cache, without
another writer or concurrent directory rename. Caught application errors restore
original bytes and permission bits. Abrupt interruption leaves an active journal;
check/plan/update refuse until explicit offline recovery:

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . recover
```

Recovery binds the physical root, verifies backups and refuses overwriting work
changed independently after interruption. It needs neither a valid current
declaration nor the network. Preserve the journal on refusal; deleting it does
not establish recovery. Staging left before intent publication is disposable
only after confirming no active writer and no needed evidence.

For upgrades, review another exact source SHA in the declaration, materialize,
review the plan and update. Keep the old cache. Rollback repeats this process
using the prior declaration/source; modified files still refuse.

## Compatibility and evidence boundary

Registered synchronization, broad capabilities and SHA-pin interfaces remain
supported and unchanged. Runtime pins must agree with the new declaration;
documentation and policy pins remain independent. Existing trees without this
interface's verified receipt refuse as unowned collisions, even if bytes match.
Continue using the existing interface until a separately reviewed reversible
migration is available; this interface never infers or performs that migration.

Arbitrary-name, renamed Rust and manifest-less local fixtures establish generic
behavior, not existing-consumer adoption or outside public ownership. The
outside-consumer acceptance requires a real standalone public repository whose
owner has no Bijux installation/roster entry, executing the same bootstrap and
discovery/check/plan contract with retained calls. No external repository is
created implicitly. This contract grants no settings, publication, deployment
or infrastructure-apply authority and does not require an OCI delivery format.
