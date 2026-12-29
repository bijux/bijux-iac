# Bijux Shared Standards

This directory owns shared-directory synchronization, checksum validation, and
standards check execution.

Unregistered repositories use the versioned
[consumer declaration and CLI](consumer/README.md) to discover, check, plan and
explicitly update immutable standards without an upstream roster change.
Existing registered consumers retain the interfaces documented below.

The canonical managed workflow is `.github/workflows/bijux-std.yml`.
`scripts/validate-shared-contracts.sh` validates synchronized shell, Python, and
JSON assets in both this repository and downstream consumer layouts.

## Capability Selection

Repositories may select managed shared libraries with
`BIJUX_STD_CAPABILITIES`. The `common` capability is always included.

Selections normalize whitespace and repeated tokens before planning or removal.
An omitted selection retains the full inventory; an explicitly blank selection
is an error. Runtime, documentation, and exceptional execution-policy pins are
independent authorities. The GitHub synchronizer advances only the runtime pin
by default; `--advance-std-sha --couple-docs-pin` explicitly advances both runtime
and documentation pins. An exceptional policy authority remains unchanged.

The GitHub synchronizer admits the entire consumer batch before generation. Each
target must be an exact Git checkout with the intended repository origin and
branch, distinct physical and Git identities, and no staged, unstaged or
untracked work. Git executable-mode tracking must be enabled. Ignored inputs at managed destinations and path aliases are
refused. Existing divergent destination branches and potentially mixed legacy
trees require an owner to preserve or resolve them first. Generated commits
stage a finite source-derived path set and verify the complete index, parent,
tree and resulting commit diff. A consumer with exceptional execution authority
uses its existing composition writer and verifier instead of generic adoption.

GitHub checksum verification derives required files and disabled destinations
from the applicable source projection and repository profile. An empty,
duplicate, omitted or unexpected checksum row fails verification; a listed
digest alone never defines membership. Refresh renders the complete derived
list after all required regular files and disabled destinations are checked.
Callers using arbitrary checkout paths pass the explicit repository identity.

Historical directory and file SHA-256 rows continue to attest content only.
They do not encode executable bits, symbolic links, hard links, timestamps or
ownership. `scripts/directory-tree-sha256.sh --structure DIRECTORY` separately
binds regular-file content, paths, empty directories and executable intent. The
supported structural inputs are unaliased regular files and directories;
symbolic links, hard links, special files and newline filenames are refused.
Existing cache and bytecode exclusions remain. Other permission bits,
timestamps and ownership are intentionally outside this portable contract.
Pinned refreshes qualify staged structure, retained components compare with
their independent accepted source, and strict checks compare installed
structure with the selected runtime or documentation source.

Canonical workflow snapshots record input content and executable identities,
compare generation, synchronization, governance and documentation rosters with
declared intentional exclusions, and label recorded consumer pins as historical
capture provenance. Full manifest capture reads clean identified checkouts into
an artifact snapshot, rejects ambiguous typed release configuration, and
rechecks those exact inputs before writing output. Captured pins do not confer
current source authority or certify consumer adoption.

```bash
BIJUX_STD_CAPABILITIES="docs rust" make bijux-std-update
BIJUX_STD_CAPABILITIES="docs rust" make bijux-std-checks
```

Available capabilities are declared in `bijux-std-checks.yml`:

- `common`: provider-neutral CI contracts, shared checks, GitHub governance, and language-neutral Make modules.
- `docs`: shared documentation shell and assets.
- `python`: Python Make modules.
- `rust`: Rust Make modules.
- `node`: private-root npm workspace Make contracts.
- `gitlab`: explicitly selected historical GitLab replay and archive admission; no active runtime bootstrap.
  This capability is opt-in; existing consumer profiles do not enable it.

Refresh selects the verified remote source's capability inventory so newly added
common dependencies arrive in the same refresh. The previous local inventory
remains part of user-work checks and recovery. Missing or malformed remote
inventory fails before managed files change.

When capabilities are explicitly selected, the updater removes unselected
managed directories and writes a manifest containing only selected directories.
Without `BIJUX_STD_CAPABILITIES`, synchronization retains the complete shared
set for existing consumers. A consumer with a tracked exact
`.github/standards/bijux-ui.sha` instead selects common and already installed
non-docs components by default. Refresh therefore neither restores the
superseded Std renderer nor adds unrelated components. Explicit
capability selections still control the retained set, including an intentional
`docs` selection for legacy compatibility or rollback.

An additive refresh can preserve installed, independently accepted components while
advancing common governance. Set `BIJUX_STD_UPDATE_PRESERVE_UNSELECTED=1` together
with an explicit capability selection, and run the updater from the exact accepted
source checkout. For example, select `BIJUX_STD_CAPABILITIES=common` to retain the
documentation, Python, Rust and Node components. This mode preserves their manifest rows
and refuses modified, untracked, aliased or unaccepted inputs. Unselected runtime
components must also match the new source; otherwise select their capability.
The default replacement behaviour above remains unchanged.

The governance writer exposes `write_std_pin(..., preserve_docs=True)` to retain
the tracked `.github/standards/bijux-docs.sha` while advancing the standard pin.
Use it only after qualifying the selected shared components and canonical workflow
projection. Full consumer checks verify retained documentation against its own
exact accepted source and other components against the standard source. Refresh
and validate both checksum manifests before committing the composed result.
A preserved source is not permission to reuse an artifact from a different commit.

Consumers with installed documentation use
`scripts/verify-documentation-components.sh` for their source-of-truth check.
`BIJUX_STD_ROOT` and `BIJUX_STD_REF` continue to select the declared documentation
source; the separate standard pin selects common governance. The check covers
the actual installed capability profile, both accepted sources, the retained
documentation projection and optional `DOCS_SITE_DIR` verification. Unknown
retained source-of-truth contracts are refused. Repositories without installed
documentation continue to use their applicable shared standards checks.

Masterclass uses its canonical `promote_masterclass(..., keep_documentation=True)`
composition instead of the common updater. It preserves its accepted programme
baseline and independently admitted documentation while advancing governance.

## Source Pinning

`BIJUX_STD_REF` accepts an exact commit SHA, branch, or tag. Downstream
repositories should use an accepted exact commit SHA. The updater fetches and
checks out that object in detached mode before copying managed content.

The active source is `https://github.com/bijux/bijux-std.git`. A GitLab origin
is refused before acquisition unless historical replay is explicitly selected:

```sh
BIJUX_STD_HISTORICAL_GITLAB_SOURCE=1 \
BIJUX_STD_GIT_URL=https://gitlab.com/bijux-oss/bijux-std.git \
BIJUX_STD_REF=FULL_RETAINED_COMMIT_SHA bash shared/bijux-checks/update-bijux-std.sh
```

Replace `FULL_RETAINED_COMMIT_SHA` with the retained 40-character lowercase
commit identity. The update channel must remain `branch` with that exact SHA; tag mode is
refused even if a full SHA was also supplied. Branches and tags cannot select
historical supply. The exact
canonical HTTPS/SSH origins still identify `bijux-oss/bijux-std`, project
88948041; personal mirrors, other projects and lookalike hosts refuse. Replay
independently fetches the exact object and requires clean source bytes. Its
provenance records `historical_replay: true` and the configured project identity,
not current provider authority or live API verification. No GitLab fallback is
available when a GitHub fetch fails. Existing GitHub pins remain resolvable from
the official GitHub source regardless of GitLab availability.
`BIJUX_STD_ALLOW_LOCAL_SOURCE=1` always retains the `verification_only` label,
including when the configured origin names a canonical host.

## Artifact Placement

Checkout, staging, rendered validation input, and Python cache output belong
under the consumer repository's `artifacts/` directory.
