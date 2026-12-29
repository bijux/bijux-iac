# Effective gate membership

Reporting observes the existing Make entrypoint, package catalog, nextest
selectors and pytest collection. It owns no second command or test roster.
Existing targets, assertions, concurrency and product release obligations retain
their defaults. Reporting is opt-in.

## Shared meanings

| Check | Rust | Python | Decision boundary |
| --- | --- | --- | --- |
| Formatting check | `fmt` / `fmt-rs` | configured format-check/lint target | Applying a formatter is a separate operation. |
| Lint | `lint` / `lint-rs` and prerequisites | configured package lint and prerequisites | Selected configured analyzers; no test or release implication. |
| Fast tests | `test` / `test-rs`, existing expression | `test-unit`, native roots/markers/keywords | A passing subset cannot become a complete test decision. |
| Complete tests | `test-all` / `test-all-rs`, including ignored cases | `test` with full configured `TEST_PATHS` | Exact native population and prerequisites; no required deselected/skipped cases. |
| Audit | `audit` / `audit-rs`, both cargo-deny and cargo-audit | configured security/audit targets | Policy and advisory failures propagate without suppressions. |
| Pinned source | existing `*-frozen` launch and exact commit | exact checkout used by the existing entrypoint | Source identity alone does not establish execution completion. |

Python `api-freeze` checks a configured API snapshot. It does not pin source,
run every test or reach a release decision. Pinned-source launchers are
asynchronous: launch success is not gate success. Existing `.meta` and
`.exit.status` files lack complete test/tool/artifact membership. Run the
reporter in the pinned checkout and retain its terminal decision.

## Make interface

The common entrypoint exposes `gate-plan` and `gate-run`, with explicit goals:

```sh
gmake gate-plan GATE_TARGETS='fmt lint test-all audit' RUN_ID=inspect
gmake gate-run GATE_TARGETS='fmt lint test-all audit' RUN_ID=complete
gmake gate-run GATE_TARGETS=test GATE_POLICY=collect-all GATE_JOBS=4 RUN_ID=fast
```

`GATE_REPORT_PATH` selects a new directory under repository `artifacts/`.
Existing evidence is not overwritten. `GATE_MAKEFILE` selects the existing
entrypoint; `GATE_ASSIGNMENTS_JSON` is an array of native Make assignments.
Independent Python Make consumers can include synchronized
`bijux-makes/reporting.mk` or use the same CLI:

```sh
python3 .bijux/shared/bijux-makes/scripts/gate_report.py run \
  --repo . --makefile Makefile --make gmake --target test \
  --set PACKAGE=declared-alias --policy collect-all --jobs 2 \
  --output artifacts/gates/package-tests
```

`plan` captures GNU Make's expanded dependency database without running selected
gate recipes. Trusted configuration evaluation, including `$(shell ...)` and
Makefile remaking, still executes repository configuration code. Source changes
during discovery/execution prevent success. Package profiles can use
`--directory packages/name` while `--repo` remains the actual repository root.

Reports record source commit/input census, target graph, package/crate scope,
exclusions and reasons, required tools, policy and physical outcomes. Native Make
retains scheduling; `collect-all` adds `-k`. Independent jobs may finish after
failure. Observation delegates the original shell and preserves command and
logger failures. Cancellation, missing terminal receipts, skipped dependencies,
unrun work and empty hooks remain distinct.

Python dispatch uses existing profile mappings and context overrides. Child
graphs and shared-environment/cleanup targets are selected before execution.
Receipts must match that required population; omissions, duplicates and unknown
members refuse. Scientific, benchmark and release duties remain product-owned.

## Native inventories

Rust selection comes from nextest `list --message-format json`; fresh native
JUnit owns observed cases. Configure JUnit under repository `artifacts/`:

```toml
[store]
dir = "artifacts/rust/nextest"
[profile.default.junit]
path = "junit.xml"
```

`RUST_TEST_PACKAGES='crate-a crate-b'` uses native `-p`. Its empty default retains
`--workspace`. `RUST_TEST_EXCLUDE_PACKAGES` is an explicit workspace exclusion
and cannot accompany explicit packages. Existing features, locks, profiles,
slow expressions, retries and threads retain their meanings. Missing tools,
empty tests and stale/missing/duplicate JUnit cannot complete. Nextest excludes
Rust doctests; required doctest gates belong in existing Make prerequisites.

Python uses installed pytest through native hooks, preserving configured/selected
roots, deselection, phases and outcomes. Narrower roots, skips and empty selection
cannot become complete. The baseline remains pytest `>=8.4,<10`; reporting adds
no coverage, benchmark or other product dependency.

Precollection controls such as `--ignore`, conftest exclusions and source test
files hidden by `norecursedirs` are required exclusions. Custom collection hooks
need a bound coverage adapter before claiming complete configured coverage.

`selected_gate_passed` covers the selected required population.
`complete_required_decision` also requires complete configured coverage without
required exclusions. `complete_workspace` requires independently selected
workspace scope. `release_decision` is always false. Receipts establish local
consistency; existing owner/provider admission must authenticate producer/source.

Native test populations contain distinct, nonempty string identities. Invalid
selected identities refuse before receipt reconciliation, including when a
required session never ran; malformed observed identities cannot be hidden in
a failed receipt. Native pytest node IDs and nextest case IDs retain their
original strings, including meaningful spaces and Unicode.

## Compiled reuse

The producer takes the existing nextest run invocation:

```sh
python3 .bijux/shared/bijux-makes/scripts/gate_rust_archive.py \
  --repo . --output artifacts/compiled-tests -- \
  cargo nextest run --workspace --all-features --locked \
  --config-file configs/rust/nextest.toml --target-dir artifacts/rust/target \
  --run-ignored all
```

Set `BIJUX_GATE_RUST_REUSE_RECEIPT` to its retained `producer.json` when running
the reporter with matching build arguments/environment. Before extraction or
execution, consumption verifies actual source, locks, compiler bytes/version,
independently resolved target, features, configuration, tools and archive bytes.
Build environment values, including project variables, are hashed without
retaining contents. Observer variables, Python bytecode controls and shell
process counters are excluded. External local Cargo dependencies, custom
compiler wrappers and custom target files require separately bound producers.
Source symlinks must resolve to in-repository regular files; their resolved bytes
are included in source identity. External, broken and directory source links
refuse before archive production or consumption.
Absolute retained paths bind the same checkout; rewriting a receipt does not
admit cross-machine relocation.

Artifact populations are normalized to their resolved absolute file names
before recording members. Repeated path spellings and hard-link aliases refuse
on both production and verification. Distinct regular files with equal bytes
remain distinct members. Context hashes and artifact sizes preserve JSON scalar
types, and every submitted member must survive in the recorded population.

## Supported boundaries and cost

Make selection identities retain the explicit command-line assignments, including
values referenced only by recipes. Receipts from another assignment population
cannot substitute even at the same report path. Each discovered parent and child
keeps its own `.ONESHELL` recipe count, original shell basename and shell flags.
Cancellation vetoes success even when the child returns zero and every retained
physical recipe passed. A single terminal source snapshot supplies both the
verdict and its source-consistency field. Unknown physical events remain
individually retained and veto success; classification uses their keyed native
directory/target identity without pairwise comparisons or deduplication.

Both `$(PYTEST)` and `${PYTEST}` in selected recipes require the same bound
native session. References in quoted shell data still require evidence; a
successful echo cannot replace native execution. Unquoted shell comments do
not create test obligations. Other product-owned native launch spellings need
an explicit adapter rather than an inferred successful test population.

GNU Make 4.3 or later is required. Deferred dependencies, independent double-colon
definitions, unsupported target spellings, differing child shells, repeated
ambiguous package dispatch and unmapped recursive product commands refuse a
complete decision. Unhandled nextest options, distributed pytest and retry
plugins need bound adapters. Genomics's product-owned sharded
producer/consumer/aggregate protocol is not consumed by this reporter. Its
existing runner admission and native aggregate checks remain authoritative;
this reporter makes no completeness judgment about that separate protocol.
Product scientific/release routes remain unchanged.

Compare exact case identities and measured cost with normal native commands
before changing a consumer default. Fixture measurements show integration cost,
not product speedups. Reporting adds discovery, hashing, receipts and logging.
No fast/complete default changes, and unmeasured consumer suites remain unqualified.
