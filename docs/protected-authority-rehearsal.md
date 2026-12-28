# Protected authority rehearsal

The transition runner prepares expiring review packets and applies individual
protective operations. Its default command is read-only. Source review, a passing
test, a candidate producer declaration or a matching readback grants no writer.
Current committed authority remains GitLab-owned.

The route covers the two foundation repositories and the two existing public
qualification repositories. Foundation operations target `main`. Isolated rule
operations target only `refs/heads/authority-rehearsal`; they preserve default
main, existing helper workflows, unrelated rules and Actions settings. The inert
fixture may execute on `authority-rehearsal-candidate` to attach genuine checks to
an intentionally unmerged candidate. It supplies no production producer proof.

## Review packet and decision

Use a clean physical checkout of the reviewed, accepted IaC GitHub source. The
runner checks its actual origin, revision, tree and index. It independently reads
both foundations' GitHub/canonical/personal source revisions, authenticated
operator identities, complete protections and effective rules, collaborators,
deploy keys, workflows, execution rights and writer queues. Pages, member
identities and terminal evidence are bounded and checked. Unavailable data stays
unavailable; it is never an empty population.

The repository installation endpoint describes only the authenticated App; it is
not a full installed-writer census. App-specific unavailable evidence remains
explicit. The zero-bypass global update fence must exclude every App writer,
including unknown installation grants. Final grant retirement cannot be inferred
from that fence or from an unavailable inventory.

The broker pin file contains exactly `github` and `gitlab`, each with an ordinary
absolute executable `path`, exact semantic `version` and executable `sha256`.
These are pins for the existing authenticated `gh` and `glab` installations, not
credential values. Origin/TLS/debug/token overrides are refused. Actual CLI API
invocations and captured output share a 512-invocation, 64-MiB, 300-second budget.
The byte bound is checked after CLI capture; it is not a streaming network cap.
Each individual CLI call also has a 30-second timeout and an 8-MiB JSON bound.

For example, prepare an isolated settings packet after the separately reviewed
fixture source and branch setup have been delivered:

```bash
python3 -B -m scripts.governance.transition.cli \
  --repository bijux/bijux-iac-qualification \
  --scope isolated-rehearsal \
  --broker-pins artifacts/authority-governance/broker-pins.json \
  --operation install-rehearsal-history \
  --operation install-rehearsal-legacy \
  --operation freeze-rehearsal-legacy \
  --operation restore-rehearsal-legacy \
  --lifetime 3600 \
  --output artifacts/authority-governance/isolated-request.json
```

Output is an exclusive, private artifact. It binds a random request ID, exact
numeric target/ref, runner revision/tree, accepted standard, all source revisions,
complete before-image, allowed operations, recovery boundaries and expiry.
Lifetime cannot exceed 24 hours. An incomplete packet remains nonaccepting.
Preparation neither applies settings nor creates a decision.

The authenticated user reviews the exact stable runner and per-repository packet
digest, expiry and recovery plan. The previously trusted external operator-session
adapter records that actual decision in private custody outside the candidate
checkout. Agent comments, owner self-signoff, repository labels and request fields
cannot authenticate this decision. A distinct GitHub account or a fabricated
native approval is not required or substituted.

The preexisting operator directory, `intents` and `decisions` directories must be
ordinary, operator-owned and mode `0700`. Decision files are ordinary, single-link
mode `0600` files named `<request_sha256>.decision.json`. The exact fields are:

| Field | Binding |
| --- | --- |
| `schema` | Integer `1` |
| `request_sha256`, `runner_revision`, `repository_id` | The reviewed packet and actual target |
| `decision` | `approve-protected-request` |
| `reviewer` | `kind: authenticated-user` and the actual external reviewer identity |
| `operator` | Actual independently authenticated GitHub and GitLab IDs/logins |
| `provenance` | `surface: authenticated-user-conversation` and the genuine decision reference |
| `recorded_at`, `expires_at` | Chronology inside the reviewed request lifetime |

The product exposes only the reader for this ledger. It cannot authenticate a
conversation or write an approval record. Custody assumes a cooperating trusted
operator on one host; it is not a distributed or adversarial-host lock.

Apply one operation from the approved packet:

```bash
python3 -B -m scripts.governance.transition.operator apply \
  --request artifacts/authority-governance/isolated-request.json \
  --operation install-rehearsal-history \
  --operator-root "$operator_root" \
  --broker-pins artifacts/authority-governance/broker-pins.json \
  --output artifacts/authority-governance/isolated-history-result.json
```

The runner starts with a read-only broker. A repository lock spans final reads,
durable intent, the request and verified readback. The complete current source and
role census is repeated inside the final mutation guard, after broker identity
latency; expiry and decision are checked after those reads. Successful effects are
retained by exact request/operation identity. An interrupted or uncertain write
leaves a persistent hold. Missing receipts or claims, changed source, expired
decisions and unknown disposition forbid replay. Never remove a hold to retry.

## Later native-effect reconciliation

Only uncertain `install-native-policy` and `install-rehearsal-native` creations
have a later-effect reconciliation route. It never repeats a provider POST or
changes an original intent, unknown outcome or historical decision. The new
record says that a unique current effect was independently observed; it does not
claim that the original request succeeded or prove historical causation.

The operator retains private `outcomes` custody outside the candidate checkout,
with a private subdirectory named by the governed numeric repository ID. The
directories must already exist and be owned by the operator. Preparation reads
the original authentic request, decision, surviving intent, ordered journal and
exact marker while holding repository exclusion. Two complete fresh equal
provider observations must prove one distinct native ID with the exact owned
body and unchanged global/history fences, main, branch, settings and workflows.

```bash
python3 -B -m scripts.governance.transition.outcomes.cli prepare \
  --repository bijux/bijux-iac-qualification \
  --uncertain-request "$uncertain_request_sha256" \
  --operator-root "$operator_root" \
  --broker-pins artifacts/authority-governance/broker-pins.json \
  --output artifacts/authority-governance/native-effect-review.json
```

This command creates no decision or authority. A **new authenticated external
user decision** must bind its exact request, runner, source references, original
uncertainty hashes, complete outcome-file census, both observations and expiry.
Only after that decision exists in the external ledger may the operator use
`outcomes.cli adopt --request artifacts/authority-governance/native-effect-review.json`
with the same operator-root and broker-pins options and a distinct artifact
output. All provider access remains read-only. Three complete fresh observations
span the new claim and durable append; final source, runner, expiry and genuine
decision checks precede closing the original hold. The original marker bytes are
preserved inside the later record, and the original unknown journal stays intact.

An interruption after the append retains the hold. Preparation must then account
for that record, and another new decision must bind the refreshed packet and
preceding record digest. Conflicting histories, lost claims, malformed files or
missing decisions refuse rather than selecting a convenient record. Restore
damaged custody only from independently verified private recovery evidence; do
not delete records or manufacture consent. Other uncertain operation types remain
blocked without an admitted reconciliation route. A later recovery operation also
requires its own current externally approved request; reconciliation grants no
native merge or publication authority.

## Protective operations

| Surface | Owned effect and recovery |
| --- | --- |
| GitHub admission | Freeze the existing legacy ID to update-only/no bypass; restore its complete retained PR/check parameters only while GitHub history and GitLab custody still match |
| GitLab writers | Set canonical merge access to zero and the existing personal deploy key to `can_push: false`, preserving all branch/access/key IDs and other fields |
| GitLab runtime | Drain all active pipeline states, including `canceling`, and retain inactive schedules plus complete protected-environment grants before disabling CI and runners |
| Historical workflows | Disable individual existing workflow IDs while global execution remains off; retain the complete unchanged catalogue |
| Native policy | Install a distinct prospective native policy behind the surviving legacy global fence and independent history guard; uncertain creation never retries |
| Review events | Install only the source-declared review root's two review events for actual owner `222414480`, with a complete Actions-policy census and unchanged source/execution fences; removal targets only its exact retained identity |
| Read-only validation | Narrow job defaults, stage only accepted inspected root/callee IDs and enable Actions only after historical writers are quarantined, the review event policy is present, and both GitLab paths are fenced |
| Post-GitHub recovery | Freeze the positively retained native ID, disable execution and preserve the observed GitHub-only commit; never recreate a retired legacy ID or rewind history |

Use `--project-id` only for an explicitly allowed GitLab operation and
`--workflow-id` only for the selected owned workflow operation. The accepted Std
contract declares six prospective Std contexts and ten IaC contexts, including
their distinct execution-origin jobs. Declarations remain unverified and grant no
writer. The owning corrected Std family and each actual IaC common,
infrastructure and review family require separate maintained signature, immutable
root/callee/action closure, current run/attempt, complete physical-job/check
census, original input and final signer verification. Historical isolated proofs
cannot stand in for current production qualification.

The IaC common and review producer APIs live under
`scripts.validation.github.common` and `scripts.validation.github.review`.
Their workflow owners render immutable same-repository callees without candidate
checkout. Their `verification.observe` entrypoints accept an independently admitted
numeric/root/callee/trusted-root policy and use accepted Std verification
primitives. They do not learn trust from a request, candidate metadata or signed
self-reported claims. Candidate workload subprocesses receive a verified runtime
whitelist and owned home/cache paths; parent credentials are excluded.

The runner does not retire production legacy admission or resume a production
native writer. Those actions need their separately qualified transition route.
The isolated protocol can retire its fixture legacy ID behind distinct native
admission and continuous history protection to rehearse that boundary safely.

## Runtime custody and recovery

GitLab protected-environment APIs become unavailable when project CI is disabled.
The runner retains the actual pre-disable grant IDs and supported roles, together
with the drained queue. It preserves those dormant grants during rehearsal;
invented role-zero grants and hidden-empty observations are refused. An already
disabled personal project retains an unavailable environment observation. Final
grant retirement, if required, is a separate reviewed change.

Before a GitHub-only merge, recovery restores runtime first, verifies the same
environment grant IDs and reviewed empty queue/inactive schedules, restores exact
GitLab branch/key custody, and only then restores legacy GitHub admission with
Actions disabled. Every operation needs current consent and exact source.

If the original consent expires, prepare a different request using
`--operator-root "$operator_root" --retained-request ORIGINAL_REQUEST_SHA256`.
The reader verifies the old authentic decision and surviving successful journal
claims as historical facts. It does not renew them. A fresh user decision binds
the new request and current source. Prior or unowned unresolved holds still
refuse; only the positively authenticated current intent under its held repository
lock is distinguished from prior uncertainty.

After GitHub history advances, legacy restore refuses. A fresh request freezes
the same positively retained native identity and preserves the new head. This
recovery does not require or imply resuming native integration/publication.

## Real rehearsal evidence

The inert fixture renderer is
`scripts.governance.transition.isolated.fixture.render`. Its two manual jobs have
no token permissions, checkout, secrets, environment, deployment, package or
network operation. The exact namespace, owner, actor, event, workflow ref/SHA and
expected candidate SHA are checked. Deliver its source normally and independently
compare candidate bytes before using it. A new manual root must first be
registered on default main; avoid accidentally replaying an unrelated historical
full workload when contributing fixture source.

The separate trusted external `gh` probe adapter binds the settings request digest
and an explicit probe-plan digest into the same user-reviewed composite packet.
It owns only exact qualification-target dispatch, non-force branch-update and
commit-preserving PR-merge probes, with fresh source/ref/check readback and durable
unknown disposition. The product settings broker exposes none of those mutations.

Retain each actual failed-test, genuinely missing-context, changed-base,
direct-update, old-fixture-publisher, interrupted-replacement and stale-plan
refusal separately. A bare403/404 or missing credential is unavailable, not proof
that a rule rejected a write. A skipped check is present and may satisfy GitHub
status admission; prove missing context using a different probe name at a fresh
candidate SHA. Capture the passing PR's actual merge and the later same-ID freeze
that preserves its new commit. Compare full before/after rules, unchanged main,
unrelated settings/workflows and current custody after every case.

Production qualification PRs remain nonmerging behind the zero-bypass writer
fence. Record each repository's actual producer families, independently verified
context census, source/protection readbacks and genuine external decision
separately. Local controls, accepted source delivery and dormant workflow files
are preparation evidence; they do not complete protected operational acceptance.

Production proof trust is separate from workflow discovery. The operator keeps
`policies/<repository-id>.policy.json` outside the candidate checkout in private
operator custody. Its exact envelope contains `policy` and `admission_request`.
The request permits only `admit-production-proof-policy`, binds the complete
policy bytes, both current foundation sources, accepted standard, runner and
expiry, and requires a genuine external authenticated user decision in the
separate decision ledger. A source declaration, observed closure or technical
review cannot install that decision. Missing, changed or expired custody keeps
production admission unavailable.

Each policy names every owning production role, immutable root and callee bytes,
complete reusable/action implementation closure, numeric workflow identity and
Sigstore trust-root digest. Workflow structure is parsed by an explicitly pinned
Python 3.14.4 distribution and PyYAML 6.0.3 package. Isolated execution excludes
site hooks and ambient module paths; complete distribution and package digests
are checked around parsing. Runtime discovery produces candidate evidence only,
not approval of those bytes or production authority.

Prepare a policy envelope with the read-only command below. The supplied policy
is a reviewed candidate containing the closed fields validated by
`qualification.policy`; discovery does not choose trusted signer bytes. The
operator-session adapter installs the exact envelope privately only after the
user reviews its request digest, sources and expiry and records the independent
decision. This command never populates the decision ledger.

```sh
python3 -B -m scripts.governance.transition.qualification.cli prepare-policy \
  --repository bijux/bijux-iac --policy artifacts/operator/policy-candidate.json \
  --broker-pins artifacts/operator/broker-pins.json \
  --output artifacts/operator/policy-review.json
```

Production activation requires distinct current PR and existing-main selections.
The selection JSON contains `pull_request: {number, roles}` and `manual: {roles}`;
each role value is exactly `{run_id, attempt}`. Std roles are `standards` and
`review`; IaC roles are `common`, `review` and `infrastructure`. Manual selections
exclude the inapplicable review role. Every remaining manual family is required,
including its complete actual job/check population. No saved verification flag
or isolated-repository proof supplies this capability.

```sh
python3 -B -m scripts.governance.transition.qualification.cli prepare-activation \
  --repository bijux/bijux-iac --operator-root /absolute/private/operator \
  --retained-request ORIGINAL_REQUEST_SHA256 \
  --runs artifacts/operator/production-runs.json \
  --trusted-root /absolute/private/operator/trusted_root.jsonl \
  --broker-pins artifacts/operator/broker-pins.json \
  --output artifacts/operator/activation-review.json
```

The command reruns maintained signature verification, exact executed root/callee
and implementation closure checks, original source sidecar and domain completion
checks. Std must supply its owning 85-workload family plus final signer, including
`policy / github`. IaC must supply its three owning PR families and all ten
required contexts. Current review events are compared across both review trigger
types, including newer failed executions and fresh complete material review
inputs. Final physical censuses include manual jobs and independent check-run
populations. Complete checks for one tested head can be reused across roles only
within that same fresh observation. The combined proof reader has an explicit
160-read, 300-second, 64-MiB limit inside the shared operator
512-invocation/300-second/64-MiB limit. Exhaustion means unavailable, never a
reason to reuse stale observations or omit an owner.

After a separate actual user decision for the activation request, the existing
operator command accepts `--operation retire-legacy-admission` plus
`--production-runs` and `--trusted-root`. It re-verifies proof in that invocation;
only then can one guarded DELETE remove the exact retained frozen legacy ID.
The distinct native ID, complete retained PR parameters, all required contexts,
independent history guard and unrelated policies survive. The old GitLab writer
and CI runtime must already be fenced, native tokens must default to read-only,
and workflow source must match the admitted validation-only population. A lost
acknowledgement leaves an unresolved hold and has no automatic retry.

This source route does not declare that a provider transfer has occurred. The
current authority inventory, contributor routing and publication route remain
unchanged until actual activation and its separately reviewed narrow authority
change are evidenced. Both foundation synchronizations must then stop in both
directions, with historical records retained; no GitHub-to-GitLab mirror is
implicitly enabled. Post-GitHub-commit recovery uses a fresh source-bound decision
to freeze the **same retained native policy ID** and preserve the new head and
history guard. It does not require an obsolete production policy to remain
current, resurrect the old admission ID or restore a GitLab/App writer.

Within one invocation, intermediate policy rechecks validate private bytes,
ledger consent, runner, standard and expiry without claiming a new provider
observation. The initial policy observation reads the actual source and operator
bindings. Activation then binds the independently captured complete initial frame
and, after proof and broker latency, the independently captured complete final
frame to that same request. A cached intermediate frame cannot replace this final
binding. This avoids repeating fourteen source/actor API calls at every private
ledger check while preserving the write-boundary source and role checks.

Proof reads use a dedicated read-only broker with the exact settings broker's
pins, environment and shared invocation budget. Arming a guarded settings write
therefore never arms the proof reader. The accepted maintained verification
function runs unchanged through a supplied subprocess adapter: its exact version
and attestation commands resolve the pinned absolute `gh`, use the pinned broker
environment and charge captured bytes and elapsed time to the same budget.
Structural parser subprocesses also use that budget. Both clamp their timeout to
the remaining shared deadline. No source-managed verifier is patched, no global
module is replaced, and a verifier refusal still prevents activation.

Immutable execution source is batched across roles, including action
implementations, and exact Git commit objects may be reused by their full object
ID. Their parents are still compared to the fresh PR base/head. Initial physical
rows are reused in the initial independent context census only after each has
passed maintained verification's complete final reobservation. Final admission
reads physical manual and PR jobs again. Its independently repeated workflow
catalogues also reject a newly queued manual execution or changed highest
attempt; a successful earlier manual proof cannot hide either.

On an operator host without the legacy Ruby 3.3.12 parser, source inspection uses
that same separately admitted Python parser. First retain and genuinely admit the
production policy envelope. Then pass `--production-parser --operator-root
/absolute/private/operator` when preparing staging requests through
`transition.cli`. This is explicit selection; it has no ambient parser fallback
and cannot install or approve its own runtime. The prepared source inspection
binds `parser_policy_sha256`. Apply reopens the matching private admission and
uses those exact executable/distribution/package bytes. The dedicated activation
prepare/apply commands select it from the already verified production capability.
Supported outcome reconciliation also reopens that exact parser when the original
request carried it. Missing, changed or expired parser consent refuses; no
creation is replayed to work around that refusal. Post-native-commit freeze and
execution-disable requests do not need an obsolete production parser policy.
