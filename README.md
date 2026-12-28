# bijux-iac

Development, pull requests and CI live on
[GitHub](https://github.com/bijux/bijux-iac). Send contributions there.
The [canonical GitLab](https://gitlab.com/bijux-oss/bijux-iac) and
[personal GitLab](https://gitlab.com/bijux/bijux-iac) repositories retain history;
their CI, write paths and synchronization are stopped.

`bijux-iac` owns repository governance for the Bijux family. Its capability
inventory covers fourteen repositories. GitHub development governance renders
settings and `main` rulesets for twelve through the legacy product projection.
The two GitHub-owned foundations use their separate native producer and
protection contracts, preserving independent deletion and non-fast-forward guards.

Foundation mirroring is disabled in both directions. The retained
[mirror publication](docs/mirror-publication.md) implementation and receipts are
historical recovery material, not a current delivery route. See
[repository authority](docs/repository-authority.md) for current ownership and
the remaining administrative reconciliation boundary.

The repository is intentionally narrow. It owns live administration; it does
not own product code, package release logic, or the shared files synchronized
into each repository.

The [offline governance consumer](docs/offline-governance.md) validates an
explicit public profile against sanitized snapshots without credentials,
network access or provider writes. Its local OCI candidate is separate from
protected image publication and does not imply a published GHCR version.

## Why This Repository Exists

Repository settings are part of the production platform. If they are changed
manually, the family can drift in ways that are difficult to review or
reproduce: merge methods diverge, required checks disappear, stale branches
accumulate, or a renamed repository remains in an old policy list.

`bijux-iac` provides one reviewable path:

```mermaid
flowchart LR
    I["inventory/repositories.json"] --> V["Contract validation"]
    V --> S["GitHub repository settings"]
    V --> R["Rendered Terraform inputs"]
    R --> T["Repository rulesets"]
    S --> A["Live governance audit"]
    T --> A
```

Every write is derived from the committed inventory. Generated Terraform
inputs are checked into the repository so pull requests show the exact target
set before an apply can run.

## Ownership Boundaries

| Surface | Owner | Responsibility |
| --- | --- | --- |
| Live GitHub settings and rulesets | `bijux-iac` | Visibility, features, merge policy, branch deletion, sign-off policy, and `main` protection |
| Shared repository standards | `bijux-std` | Managed Make libraries, GitHub workflow sources, checks, documentation shell, generators, and checksums |
| Manual publication requests | `bijux-iac` | Authenticated exact-commit dispatch to applicable consumer publishers |
| Product behavior | Product repository | Domain code, package metadata, tests, release inputs, and product documentation |
| Portfolio website | `bijux.github.io` | Public landing site and links to published project documentation |

Managed content under `.bijux/shared/` and selected `.github/` paths is consumed
from the exact commit recorded in
[`.github/standards/bijux-std.sha`](.github/standards/bijux-std.sha). Those files
must be refreshed through the standards tooling, not edited locally.

## Governed Family

The inventory contains fourteen repositories: two foundations, two hubs,
four Rust products, five Python products, and one Node workspace product. Delivery state is
operational metadata: `published` means the public surface exists,
`planned` means it is deliberately not yet published, and `not-applicable`
means that repository does not own the surface.

| Repository | Role | Stack | Documentation | Packages |
| --- | --- | --- | --- | --- |
| `bijux-iac` | Repository governance control plane | Terraform | Not applicable | Not applicable |
| `bijux-ro-crate-node` | RO-Crate workspace product | Node | Not applicable | Planned |
| `bijux-std` | Shared standards control plane | Make | Not applicable | Not applicable |
| `bijux.github.io` | Documentation hub | Docs | Published | Not applicable |
| `bijux-masterclass` | Learning hub | Docs | Published | Not applicable |
| `bijux-canon` | Product | Python | Published | Published |
| `bijux-proteomics` | Product | Python | Published | Published |
| `bijux-pollenomics` | Product | Python | Published | Published |
| `bijux-phylogenetics` | Product | Python | Published | Published |
| `bijux-ontology` | Ontology library and adapters | Python | Not applicable | Planned |
| `bijux-core` | Product | Rust | Published | Published |
| `bijux-atlas` | Product | Rust | Published | Published |
| `bijux-gnss` | Product | Rust | Published | Published |
| `bijux-genomics` | Product | Rust | Planned | Planned |

Validation fails if a family member is missing, duplicated, renamed, assigned
the wrong stack, or given a delivery state that contradicts this contract.
This makes the `bijux-gnss` identity durable and prevents obsolete repository
names from re-entering the control plane.

Every entry uses the same `name`, `class`, `stack`, `delivery`, `settings`, and
`governance` shape, ordered by foundations, hubs, Rust products, and Python
products. Shared repository settings are declared once in
`repository_settings_defaults`. An explicit `settings: {}` inherits them;
nonempty objects declare only real differences. Issues, Discussions, Projects
and Wiki are enabled for every family member through shared defaults. Overrides
cannot disable these features or weaken the common visibility, merge,
branch-deletion or sign-off contract, and restating a default is rejected.
Unknown or duplicate keys fail validation. The inventory validator's `--write`
option writes the canonical family order and formatting.

These feature settings keep the configurable repository navigation surfaces
consistent. GitHub controls the other tab labels, ordering, responsive overflow
and availability by viewer permissions; Settings remains visible to repository
administrators. Enabling a feature does not create discussions, project boards
or wiki content. See [GitHub repository features](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository).

The separate [authority inventory](inventory/repository-authority.json) records
all fourteen current and intended roles.
Eight routes target `bijux-oss`, four target `bijux-edu`, and both hubs retain
GitHub authority. Std and IaC use canonical GitLab sources with qualified
native mirror publication. Their GitHub
mirrors cannot enter legacy Terraform resources, imports, settings plans or
mutation paths. Ontology retains its authored event verification and declares
no enabled publisher. Inventory validation requires the exact accepted
fourteen-member standards manifest. Routes do not activate publication.
See [repository authority](docs/repository-authority.md) and
[GitLab validation](docs/gitlab-validation.md).

## Repository Layout

| Path | Purpose |
| --- | --- |
| [`inventory/repositories.json`](inventory/repositories.json) | Accepted live family, settings, delivery state, and ruleset inputs |
| [`inventory/repository-authority.json`](inventory/repository-authority.json) | Fourteen current/target authority roles, verified identities and disabled publication routes |
| [`inventory/authority-governance.json`](inventory/authority-governance.json) | Desired canonical and mirror protections, exact publication identity, and Ontology publication ownership |
| [`scripts/inventory/`](scripts/inventory) | Family identity, canonical inventory formatting, and closed policy validation |
| [`scripts/github/`](scripts/github) | GitHub development audit and bounded writes |
| [`scripts/governance/`](scripts/governance) | Read-only canonical and mirror policy reconciliation |
| [`scripts/terraform/`](scripts/terraform) | Deterministic ruleset inputs and authoritative imports |
| [`scripts/execution/`](scripts/execution) | Accepted-main governance application and authenticated manual publication dispatch |
| [`infra/github/repository-rulesets/`](infra/github/repository-rulesets) | Locked Terraform module for the family’s main rulesets |
| [`tests/`](tests) | Offline contracts grouped by the same inventory, GitHub, Terraform, and execution boundaries |
| [`makes/`](makes) | Repository-owned composition of shared Make foundations |
| [`.bijux/shared/`](.bijux/shared) | Generated standards payload selected by capability |

## Governance Model

The twelve GitHub development authorities use an active ruleset targeting the
default branch. The baseline requires:

- pull requests for changes to `main`
- merge commits as the only merge method
- stale reviews dismissed after new pushes
- review conversations resolved before merge
- strict required status checks
- force pushes rejected
- branch deletion rejected

The baseline check contexts are:

- `policy / github`
- `policy / pr approval`
- `std / standard`
- `std / report`

Repository-specific checks may be added in the capability inventory. They enter
legacy Terraform only for GitHub development authorities. The current Python
release repositories also require `verification-ready` where that workflow is
available.

Std and IaC mirrors require `gitlab / validation` from publication App `5768636`.
Only that App may bypass admission; a separate deletion and force-push guard has
no bypass actors. GitHub Actions and personal GitLab mirror CI remain disabled.
See [role-specific governance](docs/repository-authority.md) for the complete
desired policy and observation requirements.

The [protected authority rehearsal](docs/protected-authority-rehearsal.md) describes
source-bound read-only packets, authentic external decisions, serialized protective
operations and recovery that preserves new GitHub history. Source delivery alone
does not activate that route.

Merged pull-request branches are deleted automatically at the repository
settings layer. That setting does not weaken the ruleset prohibition against
deleting `main`.

## Change Flow

1. Edit [`inventory/repositories.json`](inventory/repositories.json).
2. Run `make test` to validate schema, family membership, delivery state, and
   generated Terraform parity.
3. If branch policy changed, regenerate the committed input:

   ```bash
   python3 -B -m scripts.terraform.render --write
   ```

4. Run the repository gates:

   ```bash
   make fmt
   make lint
   make ci
   ```

5. Open a pull request. The plan workflow validates the inventory, imports live
   ruleset state, and produces a Terraform plan without changing GitHub.
6. Merge only after required checks pass. Review a separate protected preflight
   on accepted `main`, then supply its run ID, exact attempt and descriptor digest
   to explicit `apply`. The workflow creates a fresh API plan and refuses changed
   scope, baseline, inputs or an expired decision before each possible write.
7. The workflow audits live settings and rulesets after apply. The same audit
   is available locally:

   ```bash
   make live-audit
   ```

Terraform planning uses no persistent backend. It imports live resources into
an isolated runner state for each plan. Terraform application refuses because a
batch cannot establish freshness before each target change. The API application
boundary remains check additions and the retained selector; see
[review binding and transport limits](docs/governance-transport.md).

## Local Commands

Run commands from the repository root.

| Command | Purpose |
| --- | --- |
| `make help` | Show the supported repository interface |
| `make doctor` | Verify required local tools and artifact boundaries |
| `make test` | Run fast inventory, rendering, syntax, and family contracts |
| `make fmt` | Verify Terraform formatting without modifying source |
| `make lint` | Run contracts and Terraform initialization/validation |
| `make contract-tests` | Run network-free governance contracts used by standards CI |
| `make bijux-std-checks` | Verify managed content against the pinned `bijux-std` commit |
| `make ci` | Run the pull-request gate composition |
| `make live-audit` | Compare inventory with live GitHub settings and rulesets |
| `make producer-audit` | Retain source-bound accepted required-check producers without writes |

Generated providers, Python bytecode, reports, and other local output are
contained under `artifacts/`.
Local Terraform validation copies the governed module and committed provider
lock into a fresh execution under `artifacts/terraform/runs/`. Initialization
uses the lock read-only; runtime state and plans stay in artifacts. Formatting
checks the authored module.

## Prerequisites

Local validation requires:

- Python 3.11 or newer
- Bash
- Terraform 1.16.5
- GitHub CLI for live settings operations

The apply and live-audit paths require a GitHub token with repository
administration permission across the governed family. GitHub Actions reads it
from the `GOVERNANCE_TOKEN` secret in the `governance-apply` environment.
Configure that environment with a selected deployment branch rule matching only
`main`, and no tag rules. Keep administration credentials out of repository and
organization secrets available to this repository. In particular, move the
existing `GH_ADMIN_TOKEN` repository secret into the environment under the new
name and retire the repository copy after verifying the replacement. GitHub
cannot reveal an existing secret value; an administrator must enter its value
through GitHub settings or `gh secret set --env governance-apply`.

The manual governance workflow defaults to `preflight`, which retains a plan
without applying it. Choose `verify-credential` to check complete repository
settings visibility, ruleset administrator visibility, and check/PR reads across
the exact family without Terraform or remote writes. Its receipt is never
application-ready. Only explicit `apply` with `reviewed_run`, `reviewed_attempt`
and `reviewed_digest` can perform remote changes after a fresh accepted-main
preflight matches the separately reviewed decision. Decisions expire after 24
hours. Verify the replacement credential before retiring a repository-level administrator secret; keep its value out of logs.

PR planning uses only the workflow's read-only GitHub token. Public metadata and
ruleset reads suffice for the read-only ruleset plan. The PR receipt explicitly
records settings withheld from readers; it cannot authorize application.
Privileged preflight requires a complete settings diff and repeats discovery with
administration visibility, including bypass actors. A missing bypass field is
an audit failure, not evidence that bypass is disabled.

The application receipt binds the accepted commit, input digests, tool versions,
settings before/after values, complete live ruleset before-images, plan digest,
and operation ledger. Privileged planning re-reads those rulesets after creating
the saved plan. API application rereads each target's settings and complete
ruleset immediately before its operation; an intervening change requires a new
reviewed decision. Privileged Terraform preflight checks every existing API rule
and parameter against the locked provider schema before importing state. API
protections absent from that schema require reviewed provider support before application; a public
read-only PR plan cannot prove this preservation. Plans must preserve protections
outside the four authored rule types and their authored parameters. Binary Terraform
plans and full plan JSON can contain credentials and are never uploaded. The
fresh API plan remains on the same runner for apply; retries reconstruct live
state and require a new preflight. An unexpired reviewed decision may be reused
only when the fresh plan has identical semantics; expiry or material changes
require a new reviewed decision. Receipts without
complete ruleset before-images are not application-ready. Partial failure is recorded and audited without rollback.
The comparisons narrow the concurrency window; GitHub writes are not atomic and
no transactional rollback is promised. Do not place tokens in inventory, shell
history, or committed artifacts.

Before enforcing a required context, producer discovery binds the current normal
main merge to its exact accepted human PR head and verifies that the consumer
adopted the declared execution policy. Required checks must be completed and
successful at that head; a notification cannot replace verification. Masterclass
retains its existing-event producer selection. See
[workflow execution](docs/workflow-execution.md) for event and ownership rules.
A failed, cancelled, skipped, or pending retry cannot borrow an earlier success.
The evidence records each context, commit, check-run ID, and producing App in
`artifacts/governance/producers.json` and the privileged preflight receipt.

## Failure Policy

Validation fails closed. The repository does not silently omit unknown family
members, missing required checks, unsupported delivery states, malformed
settings, generated-input drift, failed imports, or live audit differences.
Fix the declared source or the live control plane; do not weaken a check to
hide the mismatch.

## Manual Publication

[Native publication control](docs/native-publication-control.md) provides the
manual controller on canonical GitLab IaC, defaulting to preflight after five
physical validation gates. Named typed inputs select an existing family
publisher and immutable source; a protected child uses only the existing
dispatch App token scoped to the actual destination. Manual requests exclude
automatic mirroring, and repository merges never request a product publication.

Std and IaC sources require native verification; the other family sources and
retained Hub publisher preserve their existing GitHub admission. Documentation
still builds and deploys on Hub. The [publisher protocol](docs/publication.md)
describes immutable requests and consumer audit; the native controller does not
enable a release or change that App's permissions.

## License

This repository is licensed under the MIT License. Copyright 2026 Bijan
Mousavi <bijan@bijux.io>. See [`LICENSE`](LICENSE).
