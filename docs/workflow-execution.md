# Workflow execution and dependency review

The inventory defines a shared execution policy for the governed family.
`workflow_execution_defaults` requires dependency notifications, verification on
human pull requests, and dependency changes consolidated by repository owners.
Each repository exposes the same `governance.workflow_execution` override object.
Masterclass and Ontology retain `main_verification: existing-events`.
Masterclass owns its existing verification and documentation deployment;
Ontology owns authored Python 3.11/3.13 verification on its existing events.
Ontology has planned packages and no declared publication entrypoints.
Documentation-capable repositories expose the manual `deploy-docs` entrypoint.
The RO-Crate Node workspace instead declares a disabled manual `release-npm`
capability and no documentation publisher.
Documentation ownership is declared separately: Std and IaC currently use Hub
sections and can later adopt owned sites without a different workflow. Genomics
has an owned destination whose first publication requires Pages readiness.

| Event | Execution | Acceptance evidence |
| --- | --- | --- |
| Dependabot pull request | A bounded notification without checkout, installation, or product verification | Owner review is pending; the notification does not satisfy required checks |
| Human pull request | Existing verification and owner approval | Successful required checks on the exact pull request head |
| Accepted merge to main | No duplicate product verification for repositories using `accepted-pull-request` | The verified human pull request bound to the current normal merge |
| Manual documentation or publication dispatch | Explicit workflow admission and its existing execution gates | Separate publication authorization and immutable source evidence |

The dependency classifier uses the original PR author. It includes Dependabot
and the `github-actions[bot]` author only on the exact
`automation/dependency-lock-refresh` proposal branch. An owner's review does not
turn a bot proposal into human verification. Unrelated automation PRs retain
their existing admission behavior.

Dependency proposals remain visible as pull requests. Owners review complete
changes, consolidate accepted proposals into a verified human pull request, and
close superseded proposals after their complete changes are covered by the
accepted revision. Dependency proposals are never automatically merged.

Skipped dependency jobs use distinct `unverified dependency / …` names. GitHub
can accept a skipped required check, so retaining human verification names on
skipped bot jobs would incorrectly allow a notification to establish acceptance.
The notification is a receipt, not verification or approval.

## Evidence for accepted source

IaC binds current main to exactly one closed, merged human pull request. The main
commit must be a normal two-parent merge, its merge SHA must match the pull
request, and its second parent must be that pull request's exact head. Direct
commits, squash commits, unrelated earlier pull requests, ambiguous associations,
and dependency notifications cannot borrow earlier successful verification.

Before using pull request evidence, IaC reads the consumer's canonical workflow
policy at the immutable main commit and requires its adopted policy to match the
inventory. Required check runs must belong to GitHub Actions, match the exact
head, and have a latest completed successful result. The reader enumerates the
complete Actions check-suite population and each suite's checks twice. Each suite
must resolve to one typed workflow run in the declared repository. Fresh run
detail binds the workflow ID, source SHA, source repository, branch, event,
run number and current attempt. A newer run of the same workflow on that event
and branch supersedes an older run even before it emits check results.

Only the contexts assigned to a source role are qualified. Existing-event main
collects its main duties, excluding PR-only approval; its accepted PR collects
only that approval duty. Unrelated optional, manual and publication outcomes
remain diagnostic and do not require a healthy attempt. All suites are still
resolved to detect a newer run of a required workflow before it emits checks.

The selected check must match the exact check URL, name and outcome of one job
in the current attempt's complete jobs collection. The workflow ID, name and
path must agree with the active workflow. For push, schedule and manual dispatch,
the workflow file at the immutable event revision must match accepted main.
This establishes root workflow scope; `reusable_closure: unverified` explicitly
retains the separate reusable workflow qualification obligation. After collecting jobs and
repeating the check census, the reader rereads current run details. A changed,
failed, pending, cancelled, skipped, foreign or incomplete observation cannot
establish verification. A complete initial check population can remain in
`observed_checks` as diagnostics after qualification fails; those records do not
admit any producer. Diagnostic receipts allow only check IDs, names, source SHAs,
status, conclusion, App ID and suite ID. They exclude output text, URLs and
unknown response fields. Known workflow source evidence is retained separately
with only selected source and identity fields.

Accepted-PR verification scopes paths to the adopted manifest's workflow
allowlist and wrappers, including the implicit `bijux-std` and `automerge-pr`
workflows. Existing-event verification also retains repository-authored workflow
files present at exact accepted main. Additional required-check declarations
bind their declared workflow name. These checks establish actual workflow and
job identity within accepted source scope; they do not replace Std's workflow
conformance validation or independently verify the reusable workflow closure.

Pull request evidence requires the exact accepted PR association, head branch,
canonical head repository and `pull_request` event. The run's recorded PR base
and head SHAs, refs and repository IDs must match the accepted merge. However,
the REST run's `head_sha` is not proof of the workflow revision executed on a
PR's synthetic merge. `referenced_workflows` identifies callees; a local callee
uses the caller commit, while an explicit repository/ref call selects its own
revision. A callee record alone cannot prove the root workflow revision or the
complete local and external reusable closure. The reader does not infer that
proof, read the head's workflow file as a substitute, or accept an optional
compatibility path. Native PR qualification remains unavailable pending the
qualified execution-source proof interface owned by
[Std issue 368](https://github.com/bijux/bijux-std/issues/368) and
[IaC issue 48](https://github.com/bijux/bijux-iac/issues/48).

That interface must bind repository and run/attempt/job identities, recorded PR
base/head, event and immutable executed root workflow revision, and distinguish
tested source from workflow source. It must also make local same-commit and
external immutable reusable identities and complete closure explicit. No such
unaccepted attestation input is consumed by this reader. Local source-selection
fixtures at a mocked qualification boundary do not establish that native proof.

Fork or unavailable source identity remains unverified. Masterclass and Ontology retain current-main
verification on `push`, `schedule` or `workflow_dispatch`, with `main` as the
source branch. Missing or failed main results cannot borrow green PR results.
Only `policy / pr approval` retains its explicit PR-only source in those
profiles.

Suite, check, Actions run, attempt jobs and workflow-blob reads share a limit of
40 requests per repository and source SHA. Each paginated collection is limited
to ten pages of 100 members; totals, IDs and page completeness must agree. The
accepted workflow directory is read at an immutable commit and rejected at its
1,000-entry API visibility limit. Exhausting a bound leaves qualification
unavailable rather than accepting a partial population. Manifest and repository
identity reads remain separate bounded requests. Local fixture contracts test
these controls; actual hosted producer qualification still requires live evidence.

GitHub updates its native dependency graph when supported dependency manifests
change on the default branch. This does not require repeating the product test
suite. See [dependency graph data](https://docs.github.com/en/code-security/concepts/supply-chain-security/dependency-graph-data)
for the supported collection mechanisms. Explicit dependency submission, where
present, is separate from product verification.

## Ownership and enforcement

Bijux Std owns canonical event projection, dependency notifications, bot guards,
job names, and workflow conformance. Repository-owned workflows follow that
contract while retaining their human verification steps. IaC owns typed family
defaults, the explicit Masterclass and Ontology exceptions, consumer adoption checks, and evidence used
by governance and publication preflight.

Generated content is refreshed from an exact accepted Bijux Std GitHub source.
Local inventory and producer contracts validate the resulting policy before a
governance plan is reviewed. Live governance application and actual publication
remain separate operations; accepting this policy does not dispatch either.
