# Native manual publication control

Foundation image publication runs through the source-owned GitHub controller
and defaults to `preflight`. Capability and publisher policy come from the exact
accepted standards source and IaC inventory. This controller does not change App
permissions or the retained hubs' deployment backend. Its source, durable claim
and authenticated registry checks do not depend on a live GitLab service.

## Foundation documentation and product publication

The GitHub controller admits manual Std and IaC requests through the same
source-owned native controller and source verification used for foundation
images. It also admits documentation requests for Core and GNSS when each
request names that repository's current GitHub main and publishes to that same
repository. Its existing publisher admission verifies the exact accepted merge,
required checks and Actions producer bindings. Other consumer publications
continue to require their own supported route. The controller does not accept
GitLab pipeline identities or load a GitLab token.
Before dispatch, the source must be a strict descendant of the recorded GitHub
post-retirement checkpoint for the selected repository. This separates new identities from
the retired controller epoch. Requests at or before that boundary, unrelated
histories and unavailable comparisons refuse rather than reconstructing an old
outcome. The receipt records the boundary and leaves old history unresolved.

The controller reconciles all admitted GitHub-native requests in its current
epoch, including image requests, and retains each intent before dispatch. A
missing or ambiguous current-epoch receipt still prevents a retry. These checks
do not assert that legacy requests, grants or GitLab records were absent. The
protected publisher still verifies its destination and actual event separately.

## Retained legacy controller accounting

`inventory/publication-controller.json` selects the GitHub controller and
records its source-owned manual policy, workflow identity and required contexts.
The retained GitLab adapter refuses because it is no longer the selected owner.
The policy describes native owner-run admission; it does not claim an independent
human review. The native foundation route does not query the old provider.

Archived-source readback has a separate `observed-archived` result. Two complete
authenticated observations bind all four retained project identities, disabled CI
and exact protected-main revisions. This result does not assert an empty job or
pipeline population, qualify controller receipts, or claim grant revocation.
Those surfaces retain their own evidence requirements. The existing controller
does not accept archival metadata as a substitute for its nonexecuting/history
admission; hidden feature APIs are not empty histories.

Both providers retain non-cancelling `publication-control` serialization. This
is not a cross-provider lock. A reviewed transition must pass through a
zero-writer interval and reconcile the previous owner before changing accepted
ownership. Recorded foundation rehearsal and recovery custody remains historical accounting.

Historical replay reads provider-owned controller receipt history. GitLab
archives bind exact project/pipeline/job and accepted source ancestry, including
failed jobs. The current GitHub epoch accounts for every attempt and its uniquely
named artifact, digest, physical caller and source. Missing, expired, erased,
malformed or ambiguous current-epoch receipts block replay. Retain historical
records; deleting history is not a supported reconciliation method.

The pipelines API can omit count headers. The reader requires explicit page,
next-page and per-page metadata, a terminal empty page, and a repeated immutable
census. Any supplied total remains binding, following the current
[GitLab pagination contract](https://docs.gitlab.com/api/pipelines/).

Operation identity binds operation, requested source repository/SHA, workflow,
tag, candidate and independent destination repository/SHA/path. A new evidence
pipeline or attempt does not create a new publication. Different sources sharing
a Hub remain distinct. An acknowledged operation returns `already-dispatched`
without another POST. Unknown writes or an interrupted `dispatching` receipt
require independent downstream readback and prevent retry and ownership transfer.
A matching Hub head, new run ID or repeated command cannot clear that uncertainty.

## Foundation image publication

Foundation executable requests have their own immutable typed value. The owning
Std image contract interprets candidate, digest-bootstrap, promotion and mapping-repair strings; IaC binds the
result to the exact foundation repository, numeric identity and source-owned
package destination. Equivalent platform JSON maps have one canonical request
identity. Candidate digest, attempt and evidence changes remain distinct request
bytes, while the package/version release key remains the same so conflicting
claims can be reconciled independently of evidence retries. This typed value
does not establish current source, approval, verified image contents or controller
admission. It neither extends the active manual target map nor enables dispatch.

Managed publisher selections are owned in `inventory/publication-targets.json`.
IaC reads those explicit choices alongside the versioned Std workflow data
contract, rejects unknown versions and identities, and retains its own manual
controller and documentation destination checks. This inventory describes
only repositories under IaC governance; it is not required for independent
consumption of Std. The initial selections match the previously accepted Std
projection. Other workflow parsing and foundation authority readers still use
the retained historical Std interface and are not migrated by this change.

The image control request model accepts the owning eight fields in one bounded
JSON value. Its repository, source revision and release tag must agree with the
separate controller headers. The source-validation run and attempt identify the
foundation's native validation, independently of the candidate run and attempt
inside the image request. Product candidate fields and GitLab pipeline selectors
cannot substitute for either identity. Protected image control admits explicit digest bootstrap, promotion and the recorded mapping-only repair;
candidate construction remains a separate read-only producer operation.

The image history reducer requires the provider's complete, physically bound
receipt census. Retained image bytes are revalidated through the owning contract
and tied to the independent controller source, tag, candidate and destination.
One acknowledged identical request deduplicates; a different candidate, digest,
attempt or evidence cannot claim the same package/version. An uncertain outcome
blocks another promotion for that package, including a later version. A positively
confirmed pre-request stop does not reserve a version. Std-only admission does not
borrow or require an IaC image acknowledgement. The retained ORAS route defaults
to the same GHCR repository: its unknown writes or acknowledged same-version
claims cannot be relabelled as executable images by changing workflow identity.
These reductions do not establish provider provenance, current approval or
registry contents; the caller must qualify those independently before dispatch.

The executable-image API bridge acquires the exact accepted Std pin through the
existing official-source reader. It compares captured shared files and execute
intent to committed Git blob identities, verifies managed directory and workflow
checksums, and executes only the captured verified loader. The factory receives
an independently derived finite source hash map before compiling dependencies;
a successful post-execution fingerprint comparison would be too late. Request
identity and semantic hashing remain owned by that shared API. An older pin
without the API refuses instead of importing a sibling checkout, changing Python
module search paths or learning implementation trust from an image candidate.

Publication claim data binds the whole typed request and its package/version,
the independent IaC controller source/run/attempt/job, and the acknowledged
publisher source/run/attempt. Ordinary copy admission is at most 300 seconds.
Expiry ends permission to begin copying; it never releases writer exclusion or
asserts that an earlier publisher performed no write. Creating or validating this
object is not signature verification, native admission or a grant. The publisher
must independently verify the controller's maintained signature, source closure
and native receipt before interpreting those fields as an issued claim.
The `copy` purpose requires the unexpired admission window. The separate
`release-receipt` purpose allows later read-only acknowledgment only through a
live verified promotion callback binding the same native invocation, successful
promotion job, retained provider receipt and current exact registry digest. That
callback is required even during the copy window; saved verdicts cannot supply it.

The image dispatch lifecycle fsyncs content-addressed receipt history before POST,
after its acknowledgment and before publishing claim bytes. Loss of acknowledgment,
interruption or failed claim retention keeps the package unresolved. The controller
finishes after the claim is signed and uploaded, without waiting for the target;
the target independently requires that successful native completion. An identical
acknowledged request deduplicates without issuing another claim. Earlier image or
ORAS publishers of the same package, including a different version, require live
verified completion before another dispatch. Missing or unknown dispatch results
cannot be cleared by the completion callback or by claim expiry.

Digest bootstrap is a separate terminal operation. Its publisher copies only
an immutable tested digest, leaves the version and release mapping unwritten,
and emits `foundation-image-bootstrap-RUN-ATTEMPT` with exactly `bootstrap.json`.
Its `awaiting-public-visibility` result does not assert public access or release
success. The owner can change visibility after the native run finishes; no claim
window or expiry releases the retained package exclusion.

A later promotion must match every bootstrap source, candidate, platform, digest,
evidence and version field except the operation. The controller authenticates
the original maintained signed claim, both successful controller owners, and
all seven terminal publisher jobs/checks: prepare and promote succeeded, all
candidate owners and release origin were positively skipped. It verifies the
provider-bound receipt against the accepted shared API, rereads authenticated
complete version-tag absence, and downloads the exact complete OCI graph with
no credentials. A private digest, partial graph, unavailable tag catalogue,
unknown dispatch or missing receipt keeps the claim held. The internal read-only
`bootstrap-receipt` purpose permits interpretation after the copy window only
through those live observations; it is not exposed as a publisher copy purpose.

The original acknowledgment and claim stay in complete history. Duplicate rows
for the same typed request and run share one verification with exact typed
custody. Bootstrap and promotion retain distinct typed request identities even
when their older product dispatch intent is identical; contradictory runs for
one typed request still refuse. The supported continuation uses the same current
installed controller revision, apart from the explicitly recorded historical
exception below. Generic failed-bootstrap and existing-version recovery remain unavailable.

Promotion admission also requires fresh public fullgraph readability and complete
authenticated tag absence before issuing its own claim. Both registry transports
use the accepted read-only API and pinned tool. The public reader receives no
token or actor. Slow public and authenticated reads precede the final source,
controller and candidate checks. Immutable signature and source work can be reused
within the invocation, while original native frames, complete artifact catalogues
and registry observations are refreshed. Source proof, captured binary evidence
and OCI graph limits remain separate; their shared deadline remains 300 seconds.

The publisher's supported read-only entrypoint is
`python3 -E -s -B -m scripts.publication.github.claims`. It requires the installed
`--controller-revision`, exact `--publisher-run` and `--publisher-attempt`, the
independently verified `--standard-source`, normalized owning `--request-json`,
fresh `--artifacts`, pinned `--gh`, owning `--trusted-root` and explicit
`--purpose copy` or `--purpose release-receipt`. Its Python `verify` API accepts
the corresponding explicit inputs; neither interface accepts a saved verdict as
authorization. The controller must be current protected normal-merge main and
retain the exact same accepted Std pin used by the producing source.

The verifier reads the complete request-hash-named artifact population, validates
its provider ZIP/run/source identity, calls the unchanged maintained signature
verifier, compares the complete root/action implementation closure and reobserves
both successful controller owners. It also checks the actual App-dispatched
publisher source, highest attempt and current `promote` or `release_origin` job.
Only the known strict downstream receipt job may be unscheduled during copy;
every prerequisite and candidate-only skipped owner must be physically present.
Release receipt use requires all seven physical publisher owners, a successful
promotion job, the provider-bound one-file promotion artifact and fresh complete
registry graph readback through the approved read-only ORAS capability.

`claim_sha256` is SHA256 of sorted compact claim JSON without a newline. The
maintained origin separately retains the SHA256 of signed `claim.json`, which
has a final newline. A verified result binds purpose, request, controller source
and exact target invocation and explicitly grants no writer rights. Its API,
signature, parser, registry qualifier and supply reads share a 300-second
deadline; missing data, expired copy admission or cross-repository artifact
access refusal remains unavailable. The actual producing token's controller
artifact access must be qualified before activation; public repository metadata
or an owner's CLI access does not prove that capability.

The optional `--session` mode keeps this same fixed read-only verifier alive
under one shared deadline. Before its initial reply it waits, within that
deadline, for the exact named claim artifact and successful controller run.
Ambiguity, a failed controller or an unavailable API refuses immediately.
The parent-owned stdin pipe accepts only `fresh`, `recheck` and `close`, each
terminated by a newline. Initial and fresh replies carry
`session_operation: initial|fresh` and `freshness: native-source-current`;
recheck replies carry `session_operation: recheck` and
`freshness: references-clock-current`. Every reply retains the exact request,
claim, purpose and target invocation. A fresh observation rereads complete native
frames and current sources immediately before a protected copy. A recheck reads
current references, invocation identity and clock for planning only. Immutable
signed bytes, signature verification and source closure are reused within this
owned process; mutable native frames are read again. There are at most 32
observations, and neither the pipe nor a saved reply can select another request.
Closing emits only `{"status":"closed"}`. Failure emits a sanitized unavailable
reply and terminates; the durable publication claim remains held.

The executable-image route does not read GitLab. Retained archive and disabled-CI
observations are historical accounting, with no live availability prerequisite.
Historical execution queues and controller receipts remain unavailable; they are
not reconstructed as empty or successful histories. Current GitHub controller
history, unresolved dispatches and package claims retain complete accounting.

Current image-controller history is selected from immutable workflow source
that explicitly binds the typed foundation-image request. Each invocation
recaptures the complete provider run population and every earlier current-route
attempt. A started controller requires its exact retained final receipt and
content-addressed original states; missing custody, active earlier attempts,
changed artifacts or a final no-write result that erases an earlier possible
write refuse. Cached artifact bytes remain bound to fresh provider metadata.
The run census is repeated before returning. Pre-image workflow runs retain
their IDs and source revisions as unavailable legacy accounting; they are never
reported as successful, empty, or part of the complete current image history.
Current GitHub source/claim exclusion and authenticated registry observations
govern that legacy limitation. An uncertain current image operation is never waived by it.

A failed acknowledged image publisher can be settled only by the owning live
pre-copy verifier. The supported case is the exact immutable OCI resolver
contract whose parent index was not addressable as a local blob. Its maintained
historical controller signature authenticates the original request and image
digest; all original successful controller owners and all seven failed-publisher
jobs/checks must still match their numeric source, App, suite, run and attempt.
The complete original OCI layout and fixed source/tool bytes must prove that
the first protected copy was unreachable. Current authenticated registry reads
must show no present version. A registry 404 remains unavailable, never an
empty tag catalogue or an independent no-write proof.

Settlement retains the original acknowledged POST, signed claim and receipt
history. It records `pre-copy-refusal` separately from successful publication;
the technical fact explicitly grants no provider authority or lease release.
The same acknowledged request still deduplicates. A different request requires
fresh current source/candidate admission and a new actual owner invocation.
This settlement is limited to that same package/version. Publishing after an
earlier successful version remains blocked until the separate live
completed-publication verifier is installed in the controller.
Expired claims may be read for this historical proof but cannot renew copy
authority. Unknown dispatches, other failures, missing signatures, conflicting
tags and changed original native custody remain blocked. Saved settlement JSON
is evidence only: the live verifier is rerun at both history boundaries.

Candidate payload ZIPs use a separate read-only binary evidence transport capped
at 20 HTTP requests and 512 MiB of compressed plus expanded bytes. This allows
the actual two-platform context payload without increasing the maintained
source-proof reader's 32 MiB ZIP or 64 MiB family limits. The binary reader uses
the maintained fixed GitHub/artifact-storage origins, exact owning repository,
provider artifact digest and closed member population. It shares the controller's
remaining 300-second deadline and aggregate 512-request ceiling. It never
executes candidate content. Historical pre-copy settlement may download the
original pure OCI layout within the same binary bound and verify its complete
graph against the maintained signed claim. It reuses immutable signature work
but refreshes original native frames, artifact metadata, local layout bytes and
registry observations. The publisher independently verifies the new layout
before its exact-digest copy.

Before dispatch, the controller consumes the candidate through the accepted
shared image verification API. Its policy comes from the current protected
accepted source checkout, numeric workflow identity and complete action closure.
The exact candidate run must be the latest owning manual execution at that
source. Both the seven-member evidence artifact and three-member origin artifact
retain their provider identities; the complete supporting source census is
derived independently from physical Git blobs. The maintained signature verifier
checks the exact inline signer and typed candidate subject. The invocation then
reuses that immutable verification while rereading complete native candidate
frames, artifacts, source bytes and highest attempt before dispatch. A saved
candidate report cannot construct this live source-owned admission capability.
Source-role catalogues are requested directly for the independently selected
accepted SHA and `main`, retaining complete pagination and every status/event.
A newer failed or pending current-source role therefore still supersedes an
older success. Unrelated old branches do not consume the proof budget. The
controller's durable request history remains a separate unfiltered census.

Within one controller invocation, its readers share verified raw Git blob bytes
by repository and Git object ID. Fresh GraphQL reads still bind each source path
to its exact commit, ordinary tree mode, blob ID and size before using those
bytes. Reuse requires the same read credential, pinned executable and shared
budget; every hit checks the blob digest and the reader and invocation deadlines.
Only actual downloaded bytes count again toward transport limits. Repository
metadata, source-role admissions, native frames, history and artifact metadata
are always read through their existing live verification paths. The cache is
neither persisted nor shared with another invocation.

Each owning invocation reader uses the existing aggregate request ceiling for
combined current and historical proof work. Each actual read still consumes the
same shared 512-call budget; standalone readers retain their 160-call
allocation. All reader byte and time bounds remain unchanged.

Candidate freshness is scoped to the candidate role in the shared image
workflow. Only positively identified publication App runs are excluded; newer
owner or unknown-actor runs still supersede the selected candidate even when
pending or failed. Generic source-role freshness remains unchanged.
The recorded bootstrap claim from accepted controller `f42b211d3313a561e927074ef8382f777b7e2d3b`
may be verified after source maintenance only with its exact recorded claim
digest, accepted Git ancestry, identical controller workflow and unchanged Std
pin. Its maintained signature, complete original native custody, live public
fullgraph and fresh authenticated tag absence remain required. Other historical
bootstrap claims require separately admitted source policy.

### Recorded mapping-only repair

The mapping-repair operation is limited to the recorded Std `v0.1.0` image from
`18213ee31fded2d67b63036736b4fd30694bf708`. Its original promotion run
`52502302334`, attempt 1, successfully wrote the public version, qualified the
public image and attested the mapping, but the final release-origin job failed
after creating the GitHub release and before uploading its assets. That failed
job cannot become a successful maintained mapping signer by reinterpreting its
earlier attestation step.

The eight dispatch fields still select the original image and candidate. A
separate signer revision comes only from the independently verified accepted Std
checkout. It identifies the current repair code and genuine current-main source
proof, and is included in the normalized request identity. The outer controller
commit and publisher claim bind that code revision; the image subject retains
its original revision. Caller input cannot choose another signer or introduce
a ninth dispatch field.

Repair admission authenticates the exact original successful controller claim,
its complete original native frame, the retained successful promotion receipt
and both authenticated and credential-free complete OCI graph observations. The
recorded controller receipt retains its original acknowledgment and the two
earlier package settlements. Any later unknown writer, changed original custody
or different repair still blocks; an identical acknowledged repair deduplicates.
This preserves existing package custody rather than treating a present version
as absent or retrying the original copy.

The `mapping-repair` claim purpose is valid only in the new current
`release_origin` job, with prepare successful and all image-build/copy owners
positively skipped. Its source-owned admission window is at most 600 seconds.
Every protected asset write requires a fresh current native/source observation,
the original promotion proof and exact public image. Expiry never releases the
package exclusion. The worker retains the existing 300-second invocation limit;
normal copy admission also remains 300 seconds.

The publisher can only fill missing exact assets on the recorded release using
the unchanged mapping bytes. It cannot create another release, replace a tag,
copy an OCI object or overwrite a different existing asset. A new successful
maintained signer authenticates those original mapping bytes separately from
the image source. Local fixtures represent external verification/provider
responses; source acceptance alone does not claim successful hosted repair.

The foundation workflow prepares only the pinned GitHub verifier and accepted
portable Ruby parser through `python3 -B -m scripts.publication.images.runtime`.
Parser archive, executable and complete library tree must match the accepted
neutral runtime lock before execution. The image controller selects that exact
ordinary executable, with isolated loader paths and no inherited credentials;
a matching system Ruby version alone cannot replace the qualified distribution.
An independently installed publisher may bootstrap just the verifier from its
already verified IaC checkout with
`python3 -E -s -B -m scripts.publication.images.runtime --verifier-only`.
This requires no token, Std checkout or parser installation. It uses only the
owning fixed verifier lock and artifact cache, validates archive/executable
bytes before execution, and prints one JSON line with `schema_version: 1`,
`status: verified`, version, absolute executable path, executable SHA256 and
`writer_grants: false`. Missing or changed supply fails. The publisher must
still perform its current source and claim verification before any write.

The owning two-job `publication-control` workflow accepts one additional optional
`foundation_image_request` JSON string for `release-foundation-image`; it contains
the exact eight owning publisher inputs. The top-level repository, accepted
commit and version must agree, and explicit source run/attempt inputs select the
current native foundation proof. Candidate production remains a separate
read-only workflow invocation. The dependency job validates the current native
owner and accepted source before the protected execution job can see its key.
The image route uses its source-owned admission rather than activating legacy
product-controller JSON policies or borrowing a qualification flag.

The execution composes current source and candidate verification, existing
single-repository App scope, current GitHub/registry facts, complete current
controller history, durable intent and claim emission. Slow external boundary
reads precede the final complete source/controller/candidate observations and
current references. Only matching final identities permit the fsynced intent and
single POST. The controller does not wait for publisher completion. It signs and
uploads the exact three public claim members, retains the complete public
receipt history and finishes; private runtime, authentication and registry
configuration directories are excluded from uploads. The source-owned worker
waits for that actual successful controller, avoiding a cyclic publisher wait.
Missing installed publisher activation/source variables remain unavailable.
Existing-tag recovery remains refused without an independently verified release;
this route does not infer a no-op or completion from dispatch acknowledgment.
Proof, public source graph and candidate payload reads use only the explicit
built-in read-only job token. The existing selected App token stays within its
fixed SDK identity, variable and dispatch operations, and is not supplied to
signature/parser proof subprocesses or binary payload readers. Cross-repository
read refusal remains unavailable; there is no alternate credential fallback.
The image context discards old GitLab credentials and invokes no retired-provider
metadata, queue or history transport. Retired observations remain historical;
their absence or availability neither grants nor blocks GitHub publication.

A first registry namespace may remain unavailable before any image exists. That
result grants no version-tag permission or empty-catalogue claim. After accepted
source admission and durable publisher custody, the source publisher can upload
only the exact tested OCI content by immutable digest. It must then obtain a
complete authenticated namespace/tag readback before planning version promotion.
Known conflicting content or tags refuse; a version tag is never written from a
404, an incomplete listing or an unavailable read. The controller performs no
registry copy itself, and retained App/package grants are not called revoked.

The package entrypoint is `python3 -B -m scripts.publication`. It accepts
`--operation verify-credential`, `--operation preflight` or the explicitly
selected `--operation dispatch`. Without the argument it reads
`PUBLICATION_OPERATION`, defaulting to `preflight` when absent. Empty or unknown
operations refuse. A local CLI session cannot substitute for native admission.

## Native admission

The physical `publication / control` job must belong to a real running child of
canonical `bijux-oss/bijux-iac`, project `88949971`, on its current protected
`main`. The actual `publish / request` bridge owns that child; actual parent,
child, job, source SHA and owner review are read independently. Only manual
`web` or explicitly selected `api` parents are admitted. All five immutable IaC
validation jobs and the read-only governance plan archive must qualify at the
controller SHA. The native ownership check repeats after credential work and
before dispatch.

Std and IaC target requests additionally name an exact source pipeline. Native
source admission checks canonical and GitHub current refs, source-owned physical
jobs, merged owner review and immutable artifacts. Std requires its complete
acceptance evidence and contract coverage; IaC requires its five-job plan.
GitHub mirror status cannot substitute for either source's native verification.
Other family sources retain existing GitHub Actions publisher admission.

Mixed authority can select a GitHub Std run and its exact current attempt while
the controller remains GitLab. The adapter acquires the exact accepted GitHub
Std pin and uses its owning `attestation.verify`, `family.completed` and
`NativeAPI` APIs under the shared 40-request/180-second/64-MiB observation budget.
Numeric ownership, independently admitted full root/callee/action closure,
maintained verification and complete family/signer completion remain mandatory.

`inventory/publication-source-proofs.json` currently has null production profiles:
GitLab source admission remains current and GitHub production proof is unavailable.
Later reviewed qualification must install exact production policy/trust-root
bytes and select the source provider. Frozen/retired providers refuse. Isolated
qualification or candidate metadata cannot supply production trust. Production
Std source interpretation requires its owning 85-workload population, including
`policy / github`, followed by the separately verified signer. The historical
84-workload shared qualification default is not that production contract. This
family cannot replace IaC's separately qualified five-duty validation, and manual
controller execution does not invent an infrastructure validation event.

The canonical contracts gate and protected GitLab controller use the same
immutable MCR image and accepted Std runtime lock. The owning bootstrap verifies
the complete system package inventory, exact tools and portable Ruby library tree;
Ruby 3.3.12 provides the structural YAML parser. The additional IaC-owned
`configs/publication/gh-runtime.json` pins official GitHub CLI 2.107.0 archives and
executable digests for Linux amd64 and macOS arm64. Archive hashes pass before
parsing, executable hashes pass before execution, and reuse rechecks supply,
receipt and runtime version. Missing offline supply and corrupt caches refuse.
Preserve poisoned bytes and receipts, then restore the reviewed archive into a
fresh artifact tree; an ambient CLI or changed version is not a recovery path.
Updating these identities requires vendor release/checksum comparison, reviewed
source and fresh native compatibility checks. The GitHub controller uses the same
CLI acquisition with its pinned Ruby setup. No clean vulnerability-audit claim or
additional publication authority follows from consuming this runtime.

Foundation documentation continues to route to Hub: `/standards/` for Std and
`/infrastructure/` for IaC. The controller selects and binds the Hub destination
commit separately from the requested foundation commit. Hub's unchanged
exact-commit, App actor, Actions verification and protected Pages admission still
run before its own build and deployment. A reachable existing site is not proof
of a new deployment.

## Request inputs

The root pipeline exposes these named string inputs. The child maps them to the
same environment-variable names for the controller.

| Typed pipeline input | Contract |
| --- | --- |
| `PUBLICATION_OPERATION` | `preflight` by default; `verify-credential` and explicit `dispatch` are supported |
| `PUBLICATION_TARGET_REPOSITORY` | One applicable governed family repository |
| `PUBLICATION_TARGET_WORKFLOW` | Existing applicable manual publisher, including `deploy-docs` and existing release families |
| `PUBLICATION_TARGET_COMMIT` | Exact current accepted source SHA |
| `PUBLICATION_TARGET_TAG` | Required admitted version tag for releases; empty for docs |
| `PUBLICATION_TARGET_CANDIDATE_RUN` | Existing npm candidate run identity when that capability is enabled; otherwise empty |
| `PUBLICATION_TARGET_PIPELINE_ID` | Required positive native source pipeline ID for Std/IaC; empty for legacy sources |
| `PUBLICATION_TARGET_RUN_ID` | GitHub Std source run; mutually exclusive with its GitLab pipeline |
| `PUBLICATION_TARGET_RUN_ATTEMPT` | Required exact current attempt with its GitHub source run; otherwise empty |

Each publisher exposes exactly its applicable required string inputs:
`accepted_commit` for documentation; `accepted_commit` and `release_tag` for
releases; npm additionally requires `candidate_run_id`. Extra fields and
case-ambiguous aliases refuse. Candidate run IDs are positive ASCII integers of
at most twenty digits and are irrelevant to every other publisher.

Release tags use `vMAJOR.MINOR.PATCH` with an optional SemVer prerelease suffix.
Numeric components and numeric prerelease identifiers have no leading zeros;
identifiers use ASCII letters, digits and hyphens separated by single dots.
The tag is at most 128 characters. Build metadata is refused because different
registry version/tag normalizations can collapse distinct requests. For `release-pypi`, prerelease/post/dev suffixes are limited to the single
lowercase spellings `-a.N`, `-b.N`, `-rc.N`, `-post.N` and `-dev.N`. These map to
PEP 440's `aN`, `bN`, `rcN`, `.postN` and `.devN` respectively. Synonyms, compact
forms, uppercase labels, numeric-only suffixes and other SemVer labels refuse
instead of borrowing a colliding PyPI identity. The exact
tag must still resolve to the accepted source; backend package metadata and
publisher-specific compatibility checks remain mandatory. This grammar does not
assert that every prerelease spelling is accepted by every package registry.

Planned npm capability remains disabled until its existing accepted enablement
contract permits it. Credential verification retains existing delivery-state
exceptions but does not prove dispatch write permission. Preflight qualifies the
request and performs no workflow dispatch.

The read-only publication audit recognizes `.yml` and `.yaml` filenames and
refuses duplicate publisher identities across extensions. An absent, truncated
or malformed discovery response is unavailable; a complete empty tree is an
authoritative observation, subject to the declared required publishers.
Before dispatch, complete immutable tree discovery selects exactly one applicable
publisher filename. Its ordinary file type, Git blob identity and decoded bytes
must agree with the exact accepted source. Admission retains that filename and
both controller routes dispatch it explicitly; there is no extension fallback
or filename substitution after review.

Documentation and package destinations retain independent numeric repository
identity, full name, default branch and App trust observations. A matched Hub
never supplies trust for a separate source-owned package publisher.

## Foundation failure diagnostics

A failed foundation invocation reports its finite source-owned stage and an
allowlisted guard code. The App transport records only a closed operation name,
request lifecycle and validated HTTP status. Provider bodies, request payloads,
credentials and arbitrary exception messages are excluded. Unrecognized failures
remain explicitly unclassified.

Diagnostics append metadata to the actual last durable controller state. They
preserve the operation identity, original receipt history, write-attempt flags
and any unknown outcome. If diagnostic retention fails, the console reports it
as unavailable; no replacement outcome or retry permission is invented.

## Credential contract

Only the existing `bijux-publication` App is admitted. The mirror App and ambient
CLI/session tokens cannot supply publication authentication.

| Protected GitLab variable | Type | Value or meaning |
| --- | --- | --- |
| `BIJUX_PUBLICATION_APP_ID` | Environment variable | `5265926` |
| `BIJUX_PUBLICATION_INSTALLATION_ID` | Environment variable | Verified existing selected installation; must match App readback |
| `BIJUX_PUBLICATION_ACTOR_ID` | Environment variable | `340710222` |
| `BIJUX_PUBLICATION_APP_PRIVATE_KEY` | File variable | Existing App PEM; never emitted into logs, receipts or artifacts |

These variables are protected, raw, scoped to `publication-control`. The File
variable is not masked because it contains a multiline PEM. The protected
environment retains Maintainer deployment role `40`. The controller refuses
debug tracing. Existing App permissions remain exactly Actions write, contents
read, checks read, Actions variables read and metadata read. A short-lived token
is minted for only the actual selected destination and independently read back
to confirm its one repository and expiry.

## Native CI integration contract

The root pipeline retains its five validation jobs and exposes
`BIJUX_PUBLICATION_REQUEST`, a string input restricted to `"0"` or `"1"` and
defaulting to `"0"`. Selecting `"1"` on a protected current-main web or API
pipeline requests the manual controller. Operation defaults independently to
`preflight`. API-source validation additionally verifies the actual protected
current default branch; ordinary API pipelines are refused. A manual request
excludes the automatic mirror bridge on both web and API pipelines.

The `publish / request` bridge supplies only the nine named typed request inputs
to `.gitlab/publication-control.yml`. It disables inherited variables and sets
its separate reserved `BIJUX_PARENT_PIPELINE_ID` from native `CI_PIPELINE_ID`,
outside the request schema. `forward.yaml_variables: true` carries that fixed
parent binding, while `forward.pipeline_variables: false` prevents arbitrary
caller pipeline variables from entering the child. Typed input defaults preserve
`preflight`; empty or unknown operation strings are rejected before execution.

The child owns one `publication / control` job, protected `publication-control`
environment, non-cancelling publication concurrency and only
`artifacts/publication/control/` receipts. It consumes current native identity;
it does not synthesize any GitHub execution context. Its script invokes the
package entrypoint `python3 -B -m scripts.publication`, using the locked Python
3.14.4, GitHub CLI and Ruby parser runtime described above.

## Retained inert controller qualification

`inventory/publication-qualification.json` retains the former public isolated
Std qualification identity, accepted receiver commit and exact reviewed receiver
bytes with `admission: retired`. The installed descriptor is mandatory even for
an injected selection. The CLI refuses before native admission, credential
minting, history collection or dispatch; a raw retired descriptor cannot create
an installation client. This target is outside current publication admission.

The receiver and controller protocol remain available as historical source and
deterministic local fixtures. Historical tests construct their own explicitly
active fixture descriptor; they do not reactivate the committed target. Receiver
readers and isolated protection observers also require explicit nonarchived,
nondisabled metadata before any source or resource census. Missing flags are
unavailable, not an active target.

The retained `BIJUX_PUBLICATION_INERT_REQUEST`, bridge and protected child describe
the old controller qualification interface, not a current operational route.
Existing receipt authority names and readers remain unchanged so prior
acknowledgements, uncertain writes and incomplete history keep their original
meaning. No retirement marker turns an unknown outcome into a successful or
replayable request. Current source retirement neither rewrites custody nor
changes provider settings; provider retirement and retained-evidence readback
are separately verified.

See [qualification retirement](qualification-retirement.md) for the distinction
between historical fixtures and live callers.

## Shared destinations and scheduling

Requests for Std and IaC documentation independently target the same Hub. The
native resource group and the retained GitHub controller concurrency group are
both `publication-control`, independent of the requested repository or workflow.
Only the currently admitted authority may execute; the two providers do not
establish a cross-provider lock. Their handover remains a separate freeze gate.

Within one provider, requests execute one at a time without cancelling a running
publication. Queue order is not guaranteed. GitHub can supersede an older pending
run when another request enters the group; an operator must inspect its actual
run status and re-request deliberately rather than infer delivery or retry an
uncertain dispatch. Every executing request rechecks current source and controller
ownership after credential work. Two requests sharing a Hub retain distinct
requested sources, controller identities and dispatch acknowledgements. Source
fixtures verify that independence and explicit sequential outcomes; hosted queue
ordering and cutover qualification remain separate evidence.

## Receipts and outcomes

Receipts identify the native controller, requested source, destination,
operation, evidence and dispatch acknowledgement without credentials. They are
written before credentials, before a dispatch attempt, and after its outcome.
An ambiguous dispatch failure remains `remote_writes: null` and is not retried.
A positive dispatch acknowledgement followed by receipt I/O failure retains
`remote_writes: true`, the acknowledged workflow run ID, and
`status: dispatch-receipt-failed`. Failure-stage and storage-failure diagnostics
contain no exception messages or credentials. Historical claim failures retain
a finite substage and a closed underlying guard through the lifecycle wrapper.
Failure receipts append numeric reader and shared-budget counters separately;
these observations provide no writer or settlement authority. Best-effort failure writes never
replace the known or unknown dispatch outcome, and the CLI still emits that
sanitized outcome if fallback storage also fails.
A successful dispatch acknowledgement does not claim a completed deployment or
release; the actual downstream publisher owns that outcome.

Hosted verification binds a controller result to its actual source, native
parent, child, physical caller and retained receipt. Local contract tests use
controlled transport fixtures and perform no real publication or deployment.
