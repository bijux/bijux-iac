# Native infrastructure validation

The GitHub producer is a validation route. GitLab remains the accepted foundation
controller, and `inventory/publication-source-proofs.json` keeps the IaC production
GitHub proof profile unavailable. These workflows grant no infrastructure,
publication, installation-management or environment authority. Qualification does
not install a production signer policy or change required checks.

The root `.github/workflows/github-governance-plan.yml` executes five duties:

| Duty | Physical check | Existing command owner |
| --- | --- | --- |
| Contracts | `iac / contracts` | `make contract-tests` |
| Terraform formatting | `iac / terraform format` | `make terraform-format-check` |
| Read-only provider initialization and validation | `iac / terraform validation` | `make terraform-validate` |
| Exact accepted standards | `iac / pinned standards` | `make bijux-std-checks` |
| Read-only public eleven-repository planning | `iac / plan` | `scripts.execution.application plan` |

Every duty uses the same reviewed Terraform installer and immutable neutral runtime
as the existing validation route. Archive and executable identities are verified
before use. The owned checkout and HOME avoid ambient Git trust or credentials.
Subprocess environments contain only reviewed runtime paths and credential-free
planner configuration; repository, App and provider tokens are excluded. The
native parent uses the job's existing read-only token for fixed GitHub API GETs
through the public read gateway. The explicit `native-job-token-public-read`
mode has a version-2 receipt and cannot borrow an anonymous receipt. This does
not add an App grant or an authenticated fallback. Metadata must still identify
the admitted public repository. Both Python and Terraform children use the same
bounded loopback snapshot without receiving its token; mutating methods and
caller-supplied credentials are refused. The existing eleven-repository inventory,
nonprivileged plan interpretation and application prohibition are unchanged.
Hidden fields remain unavailable. Only successful sanitized JSON
receipts are admitted; command logs, state and credentials are not uploaded.

Public read receipts include sanitized dispositions for each upstream attempt
and separate local refusals. Numeric pagination is normalized before cache
lookup. Quota headers are typed under `response_headers`; refusal bodies and
credentials are never retained. Shutdown stops accepting work, waits for active
handlers within a fixed bound, and marks the snapshot incomplete if any handler
or upstream attempt remains. Incomplete snapshots increment the failure count
and cannot qualify a new plan; a late handler cannot change the sealed receipt.

Legacy GitLab planning retains its exact anonymous default and version-1 receipt.
Missing native tokens, authorization refusals or exhausted service quotas fail
the selected mode; neither mode silently switches credentials. The native
collector embeds a schema-2 contract that binds its expected authentication and
rejects cross-mode proof. Historical schema-1 contracts retain anonymous meaning.
Both modes retain the gateway's validated retry boundaries and bounded deferred
outcomes described in [GitLab validation](gitlab-validation.md).
Immutable public source API reads use the same native read-only token when that
contract selects it. No token follows a redirect or reaches the separate public
codeload storage origin. Existing request, elapsed-time and byte limits remain.

The `iac / governance` job runs after all prerequisites, including when they fail
or are cancelled. It independently reads native jobs, checks and original receipt
artifacts. A successful unsigned report still says origin unavailable and report
completion pending. It cannot substitute dependency-result strings for complete
successful physical owners. A blocked future signer may be absent from the jobs
API; it must be present and successful in final consumption.

The separate `infrastructure-origin.yml` reusable workflow has only one input:
`tested-source-revision`. It does not check out or import tested candidate code.
Its bounded, hashed source transport contains the reviewed collector and accepted
Std library bytes. Native GitHub environment values remain untouched. It rereads
the full duty population and immutable public source tree, checks each selected
archive byte against its independent Git blob identity, then signs the verified
subject through maintained attestation tooling. ID-token and attestation writes
are confined to this job; all repository API access is read-only.

PR execution binds the actual synthetic merge separately from the attached PR
head, with independently read base/head commit parents. An empty Actions
`pull_requests` array is not treated as absent PR identity. Manual execution
requires the actual owner, current `main`, matching source ref and highest attempt.
Merge-group execution remains unavailable until admitted by the upstream profile.
The isolated qualification namespace is explicitly distinguished from production;
its tested IaC revision is separate from the caller workflow revision.

`scripts.validation.github.verification.verify` calls the accepted Std maintained
verifier, checks the immutable root/reusable/action closure, current ownership,
source relationship and exact complete run attempt, then admits the final
seven-owner infrastructure family. It never admits a saved verifier result or
self-reported claims. `census.observe` separately reads the complete filter-all
check population, validates each required context against its independently
verified producer, and rejects newer failed runs or attempts. The generic native
reader enforces bounded pages, stable totals, duplicate detection, elapsed time,
request and byte budgets. Missing visibility is unavailable rather than absence.

The PR qualification census includes the three proposed IaC contexts and the four
applicable common contexts: `policy / github`, `policy / pr approval`,
`std / standard`, and `std / report`. The common workflows retain their own event
and source contracts; a manual infrastructure run cannot invent PR-policy checks.
Names alone do not establish a qualified producer. Copied workflow checksums,
protected-file policy and managed action-pin validation remain necessary.

The durable generators are:

```sh
python3 -B -m scripts.validation.github.origin --output artifacts/native-infrastructure/infrastructure-origin.yml
python3 -B -m scripts.validation.github.workflow --callee-revision "$accepted_signer_revision" --output artifacts/native-infrastructure/github-governance-plan.yml
```

For isolated qualification, the root generator additionally requires the admitted
isolated callee repository and the exact separately reviewed tested IaC revision.
Admitted numeric identities, trust-root bytes and source/closure hashes come from
the trusted qualification contract, never from candidate artifacts. Complete PR
qualification precedes normal caller merge; manual qualification runs from that
actual accepted caller main after default-branch workflow registration.

Keep historical GitLab receipts and accepted source revisions. A failed or stale
candidate does not replace them. Recovery restores the previously reviewed root
and callee pins with a normal reviewed change, retains failed evidence, and repeats
the affected qualification. Production policy installation and authority changes
remain separate reviewed operations.
