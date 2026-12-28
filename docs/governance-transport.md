# Ruleset transport and preservation

The protected governance workflow defaults to a read-only preflight using
`github-api`. Its plan owns only additions to required check contexts, their
GitHub Actions App 15368 bindings, and the Pollenomics selector from explicit
`main` to the default branch. It refuses any existing unbound check, context
removal, missing managed ruleset, unrelated baseline protection drift, or
repository settings drift.

## Read-only repository settings

`python3 -m scripts.github.settings plan` observes the existing current GitHub
development projection. The default operation is also `plan`; neither form
reads or replays an application receipt. `check` returns zero only for matching
observed settings, one for drift and two for unavailable or invalid evidence.
Plan retains drift without requesting a mutation. Both commands emit JSON with
`remote_writes: false`, `application_ready: false` and
`settings_writes_supported: false`. Reader-hidden fields remain explicitly
unavailable; they are not treated as absent settings.

This projection currently contains twelve development repositories and excludes
the two foundation mirror roles. Numeric repository identity and visible-field
types must match before comparing settings. These observations neither qualify
prospective authority nor authorize applying settings. There is no standalone
settings PATCH route: the retained `apply_settings` boundary refuses writes,
and the reviewed check-only application route continues to refuse settings
drift. Review arguments cannot enable an unsupported settings writer.

## Ruleset plan and review

`scripts/github/protection.py` owns the shared protection envelope for API audit,
API planning and generated Terraform JSON. Required check integrations, merge
parameters and status-check defaults have one source. Repository-specific review
counts and contexts come from the validated inventory. Render and workspace
admission reject a changed generated module or additional unowned `main.tf`.

The API transport retains each complete ruleset response as a before-image.
It copies every rule and parameter into the request, including
`require_extra_approval_for_unattributed_changes`, `required_reviewers`, and
unrelated protections. It sends only `rules` and `conditions`; name,
enforcement, bypass actors, and other top-level fields stay unchanged. This
uses GitHub's [partial repository ruleset update](https://docs.github.com/en/rest/repos/rules#update-a-repository-ruleset)
contract, with an explicit API version. A JSON round trip must retain every
value before a plan can qualify.

The saved JSON plan and receipt bind accepted main, inventory and source input
digests, complete before-images, producer evidence, and the API version. A
changed source, saved plan, or live state requires a fresh preflight and reviewed
decision. Each
operation rereads its own complete before-image immediately before a write;
no-op operations never write. Readback must match every retained field except
the server-owned `updated_at` value. A failed write or readback keeps the
operation outstanding even when a general policy audit passes.

The [Terraform JSON](https://developer.hashicorp.com/terraform/internals/json-format) reader supports compatible format-major `1` exports only
when `complete: true`, `errored: false` and a typed `applyable` flag are explicit.
Older exports missing these flags remain unavailable; absence is never evidence
of completion. A complete unchanged plan may be non-applyable. A mutating plan
cannot claim that state. Unknown additional minor-version metadata is ignored.
No-op and omitted operations must preserve the complete protection envelope with
JSON scalar types intact. Omitted operations also need identical known prior
protection. The locked provider's computed `id`, `node_id`, `ruleset_id` and
`etag` metadata may vary; unknown enforcement, selectors, review controls,
bypass grants and check integrations refuse admission. All planned resources
must match the independently owned policy and inventory. JSON loading rejects
duplicate members and non-finite numbers before summaries are published.

The supported scope deliberately excludes both bypass additions and removals.
The current source policy declares no bypass actors; the API writer omits that
field and refuses a nonempty or unavailable baseline, while Terraform batch
application remains unavailable. A matching review descriptor cannot expand this
scope. Bypass edits require a separately reviewed owning policy and writer route.
Check additions and explicitly declared review-count policy changes can still
qualify for read-only planning within their supported protection envelope.

The explicit `terraform` choice retains the locked provider schema guard and
saved binary plan path for planning; application refuses because a batch cannot
establish per-target freshness. Provider 6.13.0 cannot represent every active API
parameter; that path refuses before import or planning instead of silently
removing protections. The API transport does not upgrade or reinterpret the
provider. Public pull-request Terraform plans remain read-only and cannot
authorize privileged application.

Application remains a separate explicit manual operation on protected accepted
main. A preflight is never an application receipt. GitHub operations are not
atomic: a failure retains completed and outstanding operations and the final
audit. Retrying requires rereading live state and creating a new plan; there
is no automatic rollback or transactional success claim. An unexpired reviewed
decision may be reused only when the fresh plan has identical semantics. Expiry
or material changes require a new reviewed decision.

Every complete receipt state is retained in `artifacts/governance/receipt-history/`
under the SHA256 of its exact bytes. Publishing `receipt.json` uses a flushed
file and atomic replacement after the previous and proposed states are retained;
new directory entries and file contents pass durability barriers before return.
The protected workflow retains that history even when execution fails.
Unpublished staging files remain separate in `receipt-staging/` and cannot be
admitted as complete historical states. Every existing snapshot is checked
before publication, with limits of 4,096 entries and 64 MiB; extending either
bound requires verified evidence retirement. Successful retries reestablish
directory and snapshot durability barriers rather than trusting a prior attempt.

Before the first operation, the sole receipt writer admits capacity for the
whole sequence: one applying state, an intent/readback pair for each target,
and one terminal audit or failure state. Every publication is budgeted at the
existing 1 MiB JSON maximum, rather than its expected smaller size. The 4,096-entry
and 64 MiB history limits are unchanged. Insufficient capacity refuses before a
remote operation; verified history retirement is required before another attempt.
This conservative quota check does not reserve filesystem free space or admit
concurrent writers to the same receipt directory. Storage failures and abrupt
process termination retain their existing reconciliation requirements.

After review binding, changed settings, rulesets or unavailable validation inputs
publish `application-refused`, with no attempted operations and `remote_writes:
false`. A pre-operation interrupt publishes `interrupted` and is re-raised.
Inventory validators that exit through `SystemExit` also produce a terminal
preflight failure; they cannot leave a provisional receipt looking unfinished.
Caught failures after operation intent retain their existing uncertain outcomes,
not a claim that no write occurred.

Receipt persistence refuses duplicate or non-finite JSON, corrupt history,
symlink and hardlink aliases, and non-directory parents. A failure before atomic
replacement leaves the previous complete pointer intact; an interruption after replacement
can leave the newer complete state visible. The verified history preserves both
states for reconciliation. This storage guarantee does not establish that an
attempted remote operation converged or that a later dispatch was reviewed.

A protected `preflight` dispatch publishes a separate immutable
`governance-review-RUN-ATTEMPT` artifact containing `review.json`. Review that
file's complete intended effects, repository settings and ruleset baselines.
The preflight summary reports the run ID, attempt and canonical descriptor
SHA256. Application now requires all three explicit inputs: `reviewed_run`,
`reviewed_attempt`, and `reviewed_digest`. The digest is SHA256 of the parsed
JSON serialized with sorted keys and compact separators, not the pretty-printed
file bytes. It can also be computed locally:

```sh
python3 -c 'from pathlib import Path; from scripts.io.json import strict_json; from scripts.execution.decision_binding import canonical_digest; print(canonical_digest(strict_json(Path("review.json").read_bytes())))'
```

An apply dispatch creates a fresh preflight, then resolves the prior descriptor
using a dedicated read-only Actions token. It checks the primary repository,
workflow, successful manual main run, exact attempt and source revision; the
complete paginated artifact inventory; immutable artifact ID, archive digest,
origin and timestamps; and the exact single bounded `review.json` member without
extracting archive paths. It refuses the current run as a review source. Missing,
expired, foreign, ambiguous or unavailable evidence never counts as approval.
Only a separate explicit protected preflight publishes the descriptor; apply
cannot approve its own freshly generated plan. No REST run field is treated as
proof of dispatch inputs: the source-owned preflight-only producer binds that
operation inside the immutable descriptor.

The decision expires 24 hours after descriptor creation, including equality at
the deadline. Material changes to baseline, intended effects, transport, source
revision, input digests or API/provider representation require a new preflight
and reviewed descriptor. Changing private binary plan bytes alone does not change
the semantic decision. Semantic comparison preserves nested JSON kinds: booleans
cannot stand in for numbers, object key order is immaterial, arrays retain their
order, and equal finite integer/decimal numbers remain equivalent. Non-finite,
cyclic and non-JSON values are refused before descriptor publication or binding.
The descriptor digest remains bound to its exact canonical JSON representation.
Expiry is checked again after each target's complete
ruleset before-image read, immediately before its possible PUT. Each target also
rereads its repository identity and settings after earlier operations. API
application remains limited to check additions and the retained selector; it
cannot write repository settings. Terraform read-only planning and validation
remain supported, but batch application now explicitly refuses because it
cannot establish freshness immediately before each target change.

Before a target operation can send a request, the durable receipt records an
`intent-recorded` outcome. The `attempted` list identifies operation invocations;
it does not prove a request was sent or accepted. `write_may_have_occurred`
expresses uncertainty for possible writes and stays false for no-ops. Only a
successful complete transport readback produces `observed-converged` and moves
the target to `completed`. A caught interruption or failure retains `uncertain`
outcomes and outstanding targets. Abrupt process exit may leave the last durable
intent visible; it must be reconciled as unresolved. A successful family audit
never replaces missing target readback. An interrupted audit cannot produce a
successful application status. Restart requires a fresh preflight and review;
an interrupted receipt cannot be replayed. Historical complete receipts remain
available for reconciling partial effects. Workflow receipt artifact names include
the run and attempt so reruns retain their predecessors.

These guards do not make GitHub updates atomic. Another writer can still change
settings or a ruleset after its last read and before PUT, and an intervening
ruleset edit can be overwritten without being detectable from the final planned
readback. The API has no established compare-and-swap guarantee in this transport.
The bounded read-to-write interval and complete readback reduce exposure without
claiming to eliminate that race. No fixture establishes hosted dispatch success
or live convergence. The GitLab foundation admission refusal, independent
publication controls, authority roles and product publication holds still apply;
this review mechanism grants none of those authorities.

## Provider process inputs

The isolated Terraform child receives only executable search paths, its home and
temporary directories, locale/platform inputs, and the declared GitHub owner/token
variables. Its provider-data directory, disabled CLI configuration, automation
mode and noninteractive input mode are source-controlled values. Unrelated job
variables, CLI authentication fallbacks, provider logging and ambient API endpoint
overrides are not inherited.

The anonymous read-plan route additionally admits its paired loopback `/api/v3`
gateway and legacy-client setting, with an empty provider token. A foreign or
inconsistent gateway, or a token in this mode, refuses before the child starts.
Authenticated execution uses only the explicit `TF_VAR_github_token`; other job
credentials are not a substitute. These local process controls neither grant
administrative access nor qualify a live governance application.
