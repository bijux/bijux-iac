# Executed workflow origin

The public `attestation.verify` entry point invokes maintained GitHub CLI 2.107.0
with exact issuer, subject, source ref/digest, signer workflow/digest, hosted-runner
and accepted trust-root restrictions. It does not authenticate a saved verifier
JSON, decoded bearer claim, predicate field or head-file substitute. The internal
policy interpreter exists for tests; its output alone authenticates nothing.

Field mappings were inspected in real GitHub/Sigstore verification results from
isolated manual, PR and review jobs. The certificate authenticates immutable
source repository/owner identifiers, root build-config URI/digest, signer
URI/digest, event, source ref/digest and run/attempt invocation. It does **not**
carry a signed `check_run_id`; the implementation correlates its exact run/attempt
with one accepted signer job in a complete attempt-job population and an
independent complete `filter=all` check population, including App 15368, suite,
physical URL and native head. Signer and covered case-job identities are distinct.

Native run/check attachment, authenticated executed root revision, authenticated
context source and actual tested checkout are separate identities. Real PR and
review probes authenticated a synthetic merge context while REST attached the
check to the PR head. Source readers fetch the root at the authenticated
build-config revision, then compare its bytes with the separately accepted policy
projection. No equality of those SHA roles is inferred.

Trusted callbacks must independently observe current numeric ownership, the
highest role run/attempt and complete native populations before and after
verification. They use fixed origins, reject aliases/nonregular Git source
objects, cache identical immutable source reads and share one bounded observation
budget. A missing page, changed retry/head, inaccessible proof/source or exhausted
budget is unavailable evidence. Caller-supplied saved dictionaries do not replace
those readers. Both root and signer repository ownership are rechecked to detect
name reuse when bundles are verified offline.

`closure.verify_closure` requires a bounded complete accepted graph and reads
every root, transitive reusable, action definition and declared implementation
at its exact source revision. It parses data with the existing locked structural
Ruby YAML parser; it never imports or executes candidate source. Mutable external
pins, unresolved expressions, missing nested evidence, unknown action runtimes,
cycles, unreachable owners and native/parsed graph disagreements refuse. Local
reusables resolve at their actual caller revision. Node actions require hashed
implementation entrypoints. Additional runtime kinds need explicit qualification.

Origin verification is separate from complete case coverage, runtime admission,
review decisions, report completion and provider activation. The sandbox source
and numeric identities cannot qualify either foundation. Real foundation
qualification must also retain the effective public-repository event-policy
readback: Actions being enabled does not itself admit `pull_request_target`.
Candidate jobs remain read-only and lack signing identity. Trusted producers
never execute candidate checkout code or restore candidate caches; authentic
origin does not establish scientific validity of arbitrary candidate behavior.

For a standards family, the trusted caller also supplies an immutable tested-source
repository/owner/revision contract. The verifier compares every candidate owner's
checkout repository/ref in the authenticated accepted root bytes, requires
credentials to be unpersisted and separately rechecks the tested repository's
numeric ownership. Foundation defaults bind their authenticated context source.
An isolated root instead checks out the actual Std candidate at its explicit SHA
while retaining the actual sandbox root/context and native identity. The tested
checkout relationship is an accepted root configuration contract, not an extra
certificate extension or a claim that arbitrary candidate code cannot lie.
