# Foundation executable image release contract

This package declares a separate executable-image capability for exactly
`bijux/bijux-std` and `bijux/bijux-iac`. Existing product ORAS bundles retain their
own media, paths, switches and publisher identity. Declaring an image profile
never grants publication authority.

`contracts.py` owns the exact workflow dispatch fields and produces their source
schema. The canonical workflow is `release-foundation-image.yml`; its candidate
operation carries no prior producer or promotion fields. Promotion binds an
accepted source, stable version tag, exact candidate run and attempt, tested image
digest, complete platform-manifest map and the semantic candidate-evidence JSON
SHA256. That last hash is distinct from a provider artifact's outer ZIP digest.
The actual repository ID selects the profile and canonical destination; callers
cannot supply an alternate namespace. Version must match the actual source/tool
report, rather than acquiring an arbitrary requested tool version.

`oci.py` verifies bounded ordinary layout files, all content-addressed bytes and
the complete supported platform/configuration population against independently
supplied source intent. It reports licence labels and expected paths separately
from physical filesystem/third-party licence qualification. A tar bundle cannot
be treated as a successful executable smoke test. Existing native verification
artifact limits remain separate from this explicit OCI transfer domain.

## Explicit accepted-source API

A controller must first verify the complete shared root against its accepted Std
pin and managed checksums. It can then load the finite read-only contract closure
without adding directories to `sys.path` or claiming generic `consumer` module
names in its process:

```python
from pathlib import Path

shared_root = Path(VERIFIED_SHARED_ROOT)
loader = shared_root / "bijux-gh/scripts/foundation_image/source.py"
namespace = {"__file__": str(loader), "__name__": "bijux_foundation_source"}
exec(compile(loader.read_bytes(), str(loader), "exec"), namespace)
api = namespace["load_api"](shared_root, expected_source_files=VERIFIED_SOURCE_FILE_HASHES)
normalized = api.contracts.inputs(dispatch_inputs, repository, repository_id=repository_id)
```

`load_api` returns API schema 1, `contracts`, `oci`, `evidence`, `mapping`, a captured-byte SHA256 and a
per-file source hash census. The mandatory `expected_source_files` is the exact
finite relative-path/SHA256 map independently derived from accepted Git objects;
the factory compares it before executing any captured module. A post-return hash
comparison alone cannot authorize execution. The captured-byte SHA256 is not a Git commit or
provider approval. Consumer dependencies are a finite four-module closure loaded
under a private source namespace, preserving caller module/path state and other
loaded source versions. The factory refuses aliases, multiple links, oversized or
changed source files. It compiles captured bytes and does not create bytecode
caches in the accepted checkout. Missing old-source APIs remain unavailable;
there is no fallback to another local Std checkout.

The source CLI/context adapters are profile-owned. Std uses its explicit Python
script interface. IaC source modules use `-E -s -B -m` from the verified checkout:
`-I -m` is reserved for its installed image package because isolated Python removes
the source working directory. Neither adapter learns trust from candidate data.

## Candidate evidence

`evidence.create` assembles schema 1 `foundation-executable-image` evidence from
actual retained context, whole OCI graph, whole-platform executable/source-parity
qualification, source version, SBOM and provenance bytes. `evidence.candidate`
requires the independently normalized request, independently authenticated producer
and exact retained artifact bytes. Descriptor paths, media types, byte sizes and
hashes are exact. Producer claims must bind the accepted main commit, owning
workflow, actual run/attempt and Actions App 15368; the JSON cannot authenticate
itself. Promotion additionally binds the semantic candidate JSON hash and both
platform manifests. Partial qualification or archive media cannot satisfy it.

The custom provenance predicate is
`https://bijux.github.io/attestations/foundation-image/v1`; it binds the executable
OCI subject to its source, producer and context hash. Producing that statement is
separate from verifying its maintained signature and provider/source closure.
SBOM syntax and root project licence qualification do not assert third-party
licence compliance or absence of vulnerabilities.

The old ORAS default and executable profiles share `ghcr.io/<repository>`.
Version ownership therefore covers that whole package/tag across media types.
An unresolved archive claim, partial copy or unknown prior image publisher blocks
promotion; a workflow rename never clears history. Product ORAS paths and media
remain unchanged. No mutable `latest` alias, deletion of old supported digests or
candidate-derived publication approval is part of this capability.

## Immutable external mappings

Each released version has its own `foundation-image-VERSION.json` and matching
`.sigstore.json` asset. `mapping.verify` requires the independently selected runtime
reference, stable version, actual publisher identity and a source-owned live
adapter to the maintained `bijux_ci.provenance.attestation.verify` entrypoint.
That adapter supplies independent native attempt/jobs/checks, numeric repository
metadata, source/action closure, trusted roots, parser and fresh reobservation.
A saved verification result or boolean is not a verifier. The signed mapping is
checked against those independent facts before its closed runtime catalogue can
be consumed; it never chooses a different source, platform or digest for callers.
The existing source catalogue and local-candidate mode keep their prior meaning.

The manual root signs inline with the pinned maintained attestation action.
Its explicit `inline-root` verification policy binds the signer URI at
`refs/heads/main` and separately binds the signer/root/context digests to the
independently accepted source SHA. Reusable signers retain their existing exact
SHA URI and separate workflow-node verification. Supporting source hash sidecars
are compared to independent source bytes; they are not described as signed claims.

`promotion.py` combines live IaC controller history with fresh complete registry
facts. A controller dispatch acknowledgment is distinct from a verified successful
image promotion. Existing tags require independently authenticated promotion
completion before a no-op. New copies require current publisher admission, a
durable exclusive package/version claim covering both image and archive routes,
retained intent and a final fresh before-image. The registry does not offer a
generic tag compare-and-swap. Partial copies, lost acknowledgments and interruption
retain uncertainty and cannot trigger an automatic retry. Old supported digests
and per-version mappings remain available.

A version mapping binds a stable publisher source/workflow identity. Its native
signing run and attempt are verified independently from the maintained signature,
rather than changing the immutable JSON during recovery. Signature asset names
include their actual native run and attempt. The separate
`foundation-image-vVERSION` GitHub release tag preserves historical product Git
`vVERSION` tags; the OCI version remains `vVERSION` and still participates in the
shared image/ORAS namespace collision guard.

## Mapping-only recovery

`repair-mapping` preserves the recorded Std 0.1.0 image, original promotion
receipt and exact immutable mapping JSON. The original image source remains the
`accepted_commit` input; the independently accepted current workflow source is a
separate signer context, not a ninth dispatch input. The current source must have
its own successful maintained source family. The live controller authenticates
the original promotion claim and failed final signer, fresh public/version graph,
current repair source and exact active repair run before issuing a mapping-only
claim. The failed signer does not become a successful release origin.

The existing seven-job workflow runs only preparation and release origin for
repair. It performs no image build or registry copy. It observes the public image
against the original source, recreates the same recorded mapping bytes and signs
them in a fresh native execution. The dedicated mapping-only claim lasts at most
600 seconds; ordinary copy claims and each live reader retain their 300-second
bounds. Every asset write requires current native/source and claim checks.

`release_assets.publish` verifies the existing tag and fixed recorded release ID.
It never recreates a missing repair release, replaces an asset or retries a write.
Normal release creation uses its positive provider acknowledgment and bounded
reads of that exact release ID, allowing brief read-after-write visibility delays.
A successful attestation's exact three public origin files are retained even if
later asset publication fails. `mapping.verify` accepts a separately expected
repair signer only for the recorded unchanged mapping; its default image-source
signer requirement remains unchanged.

## Read-only controller adapters

The finite factory also exposes `verification.candidate` and `census.paths` for
independent native/signature and supporting source-input checks. Its
`registry_reader.install_tool(cache)` verifies the approved ORAS archive and
executable; `registry_reader.open(request, executable, private_home, token=...,
actor=...)` returns only `read` and `public_pull`. It exposes no copy method.
Both the adjacent ORAS verifier code and lock bytes are included in
`EXTERNAL_FILES` and checked against the independently derived source hash map
before compilation. Captured lock bytes remain frozen for every executable check;
a later source-file change cannot substitute a different approved executable.

`promotion.verify_receipt(value, request=..., expected_publisher=...,
claim_sha256=..., registry=...)` is a pure binding check. Its caller must first
verify the actual successful physical publisher job/check, provider artifact,
signed controller claim and fresh complete registry graph. Receipt JSON alone
never grants write authority or settles an uncertain intent. Registry 403/404,
failed tag enumeration and incomplete graph reads remain unavailable facts.
The claim hash is the owning controller's compact sorted JSON SHA256 without a
newline, distinct from the physical signed claim file SHA256 in its verified
origin. Candidate evidence retains its separately declared newline-canonical hash.


## Source-owned workflow execution

The seven-job manual root runs native AMD64 and ARM64 candidate builds once and
assembles their tested leaf bytes without rebuilding. Candidate jobs have no
package or release write permission. Both foundation projections explicitly select
manual-only IaC admission; other repositories cannot select this capability.
Promotion and mapping commands repeat the exact closed guard inputs rather than
inheriting a previous step's environment. Whole-package concurrency is
non-cancelling and covers the final signature/mapping work.

An unavailable first namespace is never treated as empty. The explicit `bootstrap`
operation uses the existing eight inputs and a current verified package claim to
upload only the tested content by digest. It never assigns a version or runs the
release-mapping owner. Its terminal `bootstrap.json` reports
`awaiting-public-visibility`, exact claim/request/publisher identities, and fresh
authenticated version-tag absence. It does not claim public visibility or release
the durable package lease.

After that run finishes, the owner can change the package visibility using its
reported settings URL. This pause does not consume a running copy claim's expiry
window. A separate `promote` request must independently verify the exact digest's
complete graph through a fresh credential-free registry reader before assigning
the version. Namespace creation is unavailable in that operation. The controller
must authenticate the prior successful bootstrap and its receipt, verify current
public digest readability and authenticated tag absence, and retain its history
before accounting for the old lease. A saved receipt, dispatch acknowledgment or
expiry grants nothing. Conflicting ORAS or executable bytes refuse, and uncertainty
remains held with no automatic retry. The exact M3 historical pre-copy classifier
is unchanged; it does not classify later bootstrap or promotion failures.

ORAS receives a separate transport layout: the exact tested parent-index bytes
also exist as their digest-addressed blob, referenced by a one-subject wrapper.
Every original blob is copied with its admitted hash, size and physical identity
checked. The approved tool must resolve that exact local subject before any
protected copy starts. This does not rebuild or change the published index.
Downloaded ORAS wrappers are checked against that independent parent and its
platform descriptors before normalization. Only an empty ordinary `ingest`
directory may be removed; extra descriptors, unfinished ingestion and changed
payload bytes remain refusals. The normal complete OCI verifier stays unchanged.

A failed promotion retains two bounded public diagnostic files: a closed copy
operation/stage, whether its protected command started, its finite exception kind
and command status/counts. Raw command streams, credentials and private registry
configuration are excluded. A last-copy `not-attempted` observation does not settle
an earlier operation or authorize a retry.

The independent release job uses a fresh credential-free pull of the final digest,
verifies the complete two-platform graph and runs native AMD64 source parity. This
subset is explicitly partial; native ARM64 candidate execution is separate evidence.
An image restricted to authenticated access cannot qualify public fork CI.
The mapping and each attempt-specific signature are uploaded without replacement;
no mutable latest alias or product Git tag is changed. A new recovery attempt needs
a fresh protected claim and an independently verified terminal outcome, not reuse
of an expired or earlier run-bound claim. Existing-tag recovery still refuses.

The finite `api.recovery.pre_copy_refusal` classifier handles only the exact
accepted source whose canonical parent was not digest-addressable by its locked
ORAS command. It requires independently captured known source/tool/workflow bytes,
the prior claim and failed publisher identities, and the complete unchanged
candidate graph. Its result is a technical impossibility observation, explicitly
neither provider authentication nor lease-release or retry authority. IaC must
authenticate the original execution, signed claim, source and retained candidate,
observe the current registry independently, and own any later settlement decision.
The same finite API exposes the existing bounded `extract_layout` adapter; it does
not introduce another archive format or weaken ordinary-file checks.

The default publication flag and absent accepted controller pin keep writes held.
Source controls, local images and a successful source PR do not establish a new
hosted candidate signature, registry visibility, anonymous pull or cross-repository
artifact download access. Those actual results remain required for release
acceptance after the accepted IaC admission capability is installed.


The protected command keeps one bounded accepted claim-reader process per command.
Its fixed pipe protocol has only `fresh`, `recheck` and `close`; it is not a generic
provider executor. Immutable proof work can be reused, while each actual registry
copy authorization performs full native/source freshness and clock checks. Pure
planning/history callbacks recheck the same request and clock without repeating
signatures. A new process, changed native attempt, expired copy window or uncertain
reader completion cannot inherit authority from a serialized result. The initial
reader waits boundedly for the exact controller claim artifact and successful
issuer, avoiding a race with the target job that the controller just dispatched.


The guard verifies the independently installed controller source and its exact Std
pin before running that source's fixed verifier-only installer. It does not assume
the hosted runner's ambient GitHub CLI is the approved version. The installer uses
its existing source-owned archive/executable lock, receives no token or private
inputs, and returns a no-writer result bound to one physical executable hash. Only
then does the guard qualify the parser and start the maintained claim reader.
Missing accepted installer capability remains unavailable; no ambient fallback or
duplicate verifier lock is introduced.

Each candidate build owns a private `docker-container` Buildx builder from the
immutable BuildKit image in `builder.lock.json`. It never selects or replaces the
host's default builder. Builder metadata stays under the owning output, and only
an acknowledged generated builder name may be removed. Uncertain creation or
cleanup remains recorded rather than authorizing another build.

The original OCI graph remains the tested and published subject. Local loading
preserves that graph on a containerd image store; a classic Docker store receives
a deterministic, tag-free import of the same config and layer bytes. The engine's
manifest or config identity and executable configuration are checked before use.
Qualification and payload records distinguish the physical execution identity
from the OCI subject, without assigning a version tag or accepting a foreign ID.

Failed platform jobs retain only named command/status, builder and build-intent
diagnostics from their owned output. Runtime caches, credential homes and partial
images are excluded. This uses the existing seven jobs and does not make a failed
candidate eligible for publication.
