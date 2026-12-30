# Registration-free standards consumption

`bijux-std.py` reads a consumer-owned `bijux-std.json` in an explicit root. It
supports a Rust crate or Cargo workspace, Python and Node projects, and roots
without product manifests or Git repositories. Repository names, Bijux
installations, callbacks and upstream registration are not inputs. Embedded
standards declarations are refused so there is one configuration authority.

## Declaration and trust

The [declaration schema](declaration.schema.json) retains capability and component
SHA selections and adds an explicit image mode. Schema 1 requires:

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
`bijux-std-checks.yml`: `common`, `rust`, `python`, `node` and `gitlab`. Documentation rendering belongs to [bijux-ui](https://github.com/bijux/bijux-ui).
`common` is required and includes the existing CI, Make, checks and GitHub source
libraries. Previously accepted Std revisions that still list the historical `docs`
capability can be selected for their supported non-doc components; that catalogue
entry does not install documentation or make `docs` selectable. Files are copied
below `.bijux/shared/`; GitHub sources there create no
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

### Consumer-owned workflow projection

The exact source also contains the versioned data contract at
`shared/bijux-checks/consumer/workflow-contract.json`. It records workflow
identities and paths, component definitions and publication-selection rules;
it contains no repository roster. A consumer can inspect a minimal projection
of its own explicit selection without looking up an upstream identity:

```json
{
  "schema": 1,
  "repository": "example-project",
  "workflow_allowlist": ["github-policy", "release-ghcr"],
  "publication_entrypoints": {"release-ghcr": {"mode": "manual-only"}}
}
```

Save that example as `workflows.json`, select the workflows the repository
actually needs, and run:

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" workflow-contract --input workflows.json
```

The command reads the supplied file and prints deterministic JSON. It does not
write workflows, contact a provider, grant permissions or authorize a release.
The projection includes `contract_sha256`, calculated over the contract object
encoded as UTF-8 JSON with sorted keys, ASCII escapes and compact separators.
Record it together with the independently verified source commit; the digest
does not establish source trust on its own.
Selecting a workflow is not evidence that its existing template supports an
unmanaged publication route. Consumers must separately configure and review
their GitHub entrypoints and any required credentials; managed publication
still requires the controller's independent admission. Checks-only consumers
can use an empty `publication_entrypoints` object. The existing managed
projection and historical source pins remain supported during migration.
Std maintainers regenerate the data contract with
`python3 -B .github/scripts/build_consumer_workflow_contract.py` when either
source inventory changes, and commit the resulting shared checksum update.

### Rust formatting on GitHub

After materializing the exact public source and installing either the `rust`
capability or `make-rust@1` component, a consumer can propose a GitHub check:

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . \
  rust-workflow-plan --toolchain 1.85.0 > artifacts/rust-workflow-plan.json
```

Choose the stable `x.y.z` toolchain that the consumer supports. Review the
proposed `content` and its SHA-256, then save that content as the indicated
`.github/workflows/bijux-std-rust.yml` and commit it in the consumer repository.
The planner never writes or replaces a workflow. The workflow is JSON, which is
also valid YAML; preserve it exactly or review any edits as consumer-owned code.
It runs for pull requests and merge groups with read-only contents access,
fetches the declaration's immutable public Std commit without a Bijux App, checks
installed standards and runs the selected Rust Make formatting gate offline
with that explicit toolchain, even if the checkout has another Rust default. It does
not create a release, request package-write access or use publication secrets.

The runner needs GitHub-hosted Ubuntu, public HTTPS access to GitHub and the
selected Rust toolchain distribution. A fork receives GitHub's ordinary
read-only workflow token; no separately installed Bijux App is required.
Image-mode declarations are refused until that workflow path is qualified.
Local generation and fixture checks do not establish hosted execution, fork or
merge-queue behavior, or the availability of the selected runner and toolchain.
Crates.io and GHCR entrypoints require separate consumer choices and are not
generated by this check-only interface.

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
desired state returns `unchanged`, including with its original reviewed digest,
only after acquiring the writer lock, refusing an active transaction and
re-observing the installed state. A concurrent writer or unfinished journal
cannot be reported as a settled no-op. Clean check and plan remain read-only
and do not acquire a writer lock or create transaction storage.

Exit codes: `0` for valid discovery/materialization/plan, matched check, successful
update/recovery; `1` for check drift; `2` for unavailable/invalid inputs, conflicts
or unsafe operations. Operational stdout is versioned JSON. Argument syntax errors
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
check/plan/update refuse until explicit offline recovery, including when all
desired files were replaced before the journal could be retired:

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

### Explicit immutable image mode

`version` reports the installed interface, source fingerprint, supported schemas
and actual host commands without reading a consumer declaration or creating a
cache. Keep this bootstrap at a separately reviewed source SHA. Changing an image
pin never downloads and executes a replacement bootstrap.

Schema 3 wraps an existing schema-1 or schema-2 selection without changing its
meaning. `runtimes.standards` is an exact runtime reference with these fields:

| Field | Required value |
| --- | --- |
| `schema_version`, `interface` | integer `1` |
| `profile` | `standards` |
| `image` | `ghcr.io/bijux/bijux-std@sha256:` followed by 64 lowercase hex characters |
| `platform` | `linux/amd64` or `linux/arm64` |
| `source_revision` | the selection's exact 40-character source SHA |

The declaration has exactly `schema`, `selection` and `runtimes`. The selection
contains the complete old declaration. An optional
`runtimes.governance-read-only` reference uses the fixed
`ghcr.io/bijux/bijux-iac` package and its own independent IaC source SHA. It may
resolve only `version`, `validate` or `compare`; this interface does not run an
IaC authority writer or substitute the Std pin for the IaC source.

Use the same resolver locally and in CI:

```sh
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . version
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . resolve --operation check
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . materialize
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . check
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . plan
python3 -B "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root . update --plan-sha256 REVIEWED_PLAN_SHA256
```

The source-owned [release catalogue](runtime/releases.json) is deliberately empty
until an actual release is independently qualified and recorded. No image tag or
registry availability is inferred. Resolution reads that reviewed catalogue
before any engine invocation. It binds repository/owner IDs, accepted-source
claim, producer workflow/run/App, executable interface, platform, index digest,
platform manifest, configuration digest and retained evidence digests. Retained
`oci_index` and `oci_manifest` strings preserve the exact original OCI JSON bytes.
The resolver hashes both and verifies the unique platform-to-leaf-to-config
relationship; an asserted pair of digests is insufficient. Direct platform-leaf
references use a null index and must match the leaf exactly. The publisher must
verify the accepted-source and producer claims; fields cannot authenticate
themselves. `resolve` never authorizes execution
and never writes. Missing metadata, mutable tags, partial digests, unknown
capabilities and a disagreeing compatibility pin refuse without a fallback.

A reviewed local candidate catalogue may be selected explicitly with the global
`--candidate-catalogue FILE` option. It must identify a `local-source-build`,
exact context and platform/configuration digests; it cannot invent hosted run
identities or become release evidence. Review this file independently of the
consumer declaration. The ordinary released path never accepts a local candidate.

The executable-image interface is narrower than the host bootstrap: `declare`,
`materialize` and `resolve` are host operations. The image provides version,
discovery, check, plan and separate-output update staging. Host `materialize`
may pull only the already admitted immutable image and imports its Git object
pack into a new cache using host-created Git configuration. It copies no image
hooks, credentials or Git configuration. `--offline` requires that image locally;
checks, plans and updates use `--pull=never` and no network after materialization.

The supported engine is an explicitly selected Docker-compatible local engine
(`--engine`, default `docker`) on Linux or macOS. Images execute Linux userspace;
platform admission does not establish native execution or performance on both
architectures. Before execution, physical configuration/source labels, platform,
entrypoint and non-root UID must match the reviewed metadata. Each invocation
creates an inert container, retains its exact ID, attaches, and removes only that
ID on success, refusal or interruption. Unconfirmed creation/cleanup returns a
blocked result with its retained identity; investigate rather than retry blindly.

Consumer inputs, real Git worktree metadata and image root are read-only. The
runtime runs as UID 65532 without network, added capabilities, ambient credentials
or a Docker socket, with bounded memory/CPU/processes and a small writable tmpfs.
Inputs and retained public source caches must be readable by that UID; private
filesystem permissions are never bypassed or broadened on existing user paths.
Linked worktrees retain their real metadata paths. Source archives need no fake
Git directory: discovery explicitly reports unavailable Git metadata and staged
index checks, while source identity and file ownership checks remain active.

Image updates write a fresh proposal under a separate output mount. The host
retains the plan, owned path/hash census and proposed bytes below
`artifacts/bijux-std/stages/`, checks every path and byte against its independently
verified Git source, then uses the existing reviewed transaction and writer lock.
The image cannot authorize additional ownership or write the checkout. Missing,
modified, aliased or unowned output refuses before application. Recovery remains
available through the reviewed host CLI without an engine or a valid declaration.
Keep prior verified source caches and image digests for an explicit rollback.

Runtime selection does not rewrite independent documentation or exceptional
policy pins. Selecting a documentation component still requires an explicit
matching documentation pin. Product manifests, provider-visible workflows and
policy files remain consumer-owned. Image mode is optional; SHA mode and its
existing synchronization readers remain supported.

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

## Independently selected components

Schema 2 uses the same `bijux-std.json` declaration and exact source pin. It
selects versioned components instead of broad capabilities; the two modes cannot
be combined. For example:

```json
{
  "schema": 2,
  "source": {
    "url": "https://github.com/bijux/bijux-std.git",
    "revision": "FULL_REVIEWED_LOWERCASE_STD_COMMIT_SHA"
  },
  "components": [{"id": "make-rust", "version": 1}]
}
```

The equivalent explicit declaration command is:

```sh
python3 "$STD_SOURCE/shared/bijux-checks/bijux-std.py" --root "$PWD" declare \
  --revision "$STD_REVISION" --component make-rust@1
```

Use the existing materialize, discover, check, plan, reviewed update and explicit
recover commands. `discover` and `plan` report `effective_components`, including
transitive dependencies, owned package directories and validation prerequisites.
Unknown components, unavailable versions, invalid dependencies and conflicting
ownership refuse before managed files change. All component versions currently
share the declaration's one exact source revision; independent component source
pins and compatibility ranges are unsupported. Existing standard pins must agree;
historical documentation pins are not rewritten by standards updates.
No pin is rewritten automatically.

The [source-owned catalogue](../components.json) defines these version-1 contracts:

| Component | Dependencies | Owned package |
| --- | --- | --- |
| `make` | none | `bijux-makes` |
| `make-rust` | `make@1` | `bijux-makes-rs` |
| `make-node` | `make@1` | `bijux-makes-node` |
| `make-python` | none | `bijux-makes-py` |
| `ci` | none | `bijux-ci` |
| `checks` | none | `bijux-checks` |
| `github` | `ci@1` | `bijux-gh` |
| `gitlab` | `ci@1` | `bijux-gitlab` |

Ownership is package-level under `.bijux/shared/`, plus the exact managed receipt
at `.bijux/standards/managed.json`. Dependencies are explicit: selecting Rust Make
installs only `bijux-makes` and `bijux-makes-rs`, with no GitHub or documentation
package. Select `github@1` in another fixture to install its library and neutral
CI dependency without Rust Make. Templates under `.bijux/shared/bijux-gh` are
inert library inputs; this selection creates no `.github/workflows` entrypoint,
publication trigger or permission. Provider workflow generation, release
configuration, runtime images and deployment remain separate contracts.

For Rust Make, author a product-owned Makefile containing:

```make
BIJUX_MAKE_COMPONENTS := rust
include .bijux/shared/bijux-makes/bijux.mk
```

Run `gmake help` to inspect entrypoints and `gmake fmt` with Cargo/rustfmt against
a consumer-owned Cargo manifest. Other gates require their documented tools and
configuration; selection does not install runtimes or fabricate product inputs.
The catalogue's validation descriptions are reported as data, never executed as
shell commands by the updater.

Edit and review the one declaration to add, upgrade or remove a selection. The
plan enumerates every create, replace and removal and its before/after hashes.
Managed membership is reconstructed from verified source trees, the complete
package checksum inventory and the prior exact-source receipt. Modified managed
files, consumer-owned collisions and overlapping staged work refuse; unrelated
staged, unstaged and untracked work is preserved. Interrupted updates retain the
same durable journal and require explicit recovery before check, plan or another
update. Keep both verified source caches for an explicit source rollback.

Schema 1 broad capabilities retain their original implicit `common` dependency
and exact output. Switching to schema 2 is an explicit reviewed migration: it can
remove broad packages, so inspect the plan. Returning to the original schema-1
declaration and retained exact source restores its prior managed output. No
existing registered consumer or broad updater is migrated automatically.
