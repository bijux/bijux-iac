# Repository authority

`inventory/repositories.json` covers the thirteen governed capability profiles,
including Ontology. The standalone RO-Crate product is outside this inventory. Its required checks,
workflow execution and publication capabilities must match the exact accepted
Bijux Std manifest. A local checkout or an unaccepted standards candidate cannot
satisfy that dependency.

Each inventory or publication-request validation captures one bounded copy of
the projected manifest and reuses it across its authority, workflow and
publication checks. Duplicate JSON members, unsupported versions, aliases and
changes during the read fail validation. Separate validations read fresh data;
this snapshot does not replace source-pin or managed-checksum verification.

Capability class, stack and documentation/package delivery facts are edited only
in `inventory/repositories.json`. The compatible `FAMILY_REPOSITORIES` view
derives its tuple values lazily from that inventory. Its ordered membership is
independently fixed in source, and numeric provider identities remain separately
approved in the authority validator. Editing delivery facts cannot admit an
unknown repository or replace an immutable identity. Importing the shared root
path and membership needs no inventory file, preserving checkout-free producer
source packets. A delivery declaration is not live publication evidence.

Every current row retains `settings: {}`. Per-repository settings overrides are
unsupported because the complete family policy owns all setting values through
`repository_settings_defaults`; equal and different overrides both refuse with
that explicit policy reason. Canonical inventory roundtrips preserve the
effective settings for all thirteen members.

`inventory/repository-authority.json` records source ownership independently.
Std and IaC now have GitHub development and integration authority, native
verification, and synchronization disabled in both directions. Their exact
canonical and personal GitLab identities remain nonexecuting historical records.
The other eleven repositories retain GitHub development authority. The two hubs retain their
existing publication backend and have no mirror routes. Nine other products have
planned GitLab targets, which do not change their current development authority.

## Declared roles

| Field | Contract |
| --- | --- |
| `current` | Current canonical source identity and execution provider |
| `target` | Intended canonical host/path, stable ID where verified, and provider |
| `status` | `active` native authority for std/iac, `planned` for nine product routes, `retained` for both hubs |
| `mirrors` | Nonexecuting GitLab history identities for native foundations; intended publication destinations for other planned routes |
| `mirror_publication` | Completely disabled for both native foundations; planned product publication remains separate |

Five planned product routes target `bijux-oss`: core, atlas, canon, ontology
and GNSS. Four target `bijux-edu`: pollenomics, genomics,
proteomics and phylogenetics. The documentation and Masterclass hubs retain
GitHub, their Actions provider, protections and publication backend.

The canonical GitLab IDs are `88948041` for std and `88949971` for iac.
Personal mirror IDs are `88949531` and `88950131`. Other undiscovered GitLab
IDs remain null. Unknown keys, duplicate or missing roles, executing mirrors,
changed hub routes, wildcard branches and inconsistent activation claims fail validation.
A desired route never substitutes for live API readback or accepted source.

## Governance by role

The complete thirteen-member family remains available to capability and product
publication validation. The legacy GitHub development projection contains only
eleven repositories. Terraform rendering, ruleset discovery and imports,
repository settings plans, legacy audits and check-producer collection all use
that projection. Each plan rebuilds artifact-owned local Terraform state from
fresh discovery, so removing the two mirror addresses does not plan destruction
of their existing protections. No historical shared state is adopted.

Standalone repository settings writes are unsupported for every member; legacy
ruleset writers also refuse std/iac. Saved Terraform plans
also refuse their resource addresses or repository values, even if a caller
supplies a permissive address allowlist. Privileged historical GitHub entrypoints
remain blocked for std/iac even after their native GitHub transfer.
An authority status edit cannot reactivate that legacy path. Hub publication keeps its
existing independent admission boundary.

`inventory/authority-governance.json` retains the separate legacy publisher
contract with `publication_enabled: false` for both foundations. Its historical
identities and complete before-image parameters remain available for evidence
and explicitly reviewed recovery; they do not describe an active publisher:

| Surface | Desired contract |
| --- | --- |
| Canonical GitLab `main` | No direct push, Maintainer merge level `40`, no force push |
| Canonical `publication` environment | Maintainer deployment level `40` |
| GitHub admission ruleset | Restrict updates, preserve pull-request policy, require `gitlab / validation` from App `5768636`, bypass only that App |
| GitHub history guard | Separate active deletion and non-fast-forward rules, no bypass actors |
| GitHub mirror execution | Actions disabled |
| Personal GitLab mirror | CI, shared/group runners and Auto DevOps disabled; only the exact declared deploy key may push `main`, no ordinary merge or force push |

The policy binds stable project, repository, ruleset, App and deploy-key IDs.
It declares `claim: desired`; both legacy publication flags and both source
synchronization routes are now disabled. The exact retained protection profiles
remain immutable historical inputs, and the two inventories must agree about
publication disablement. Native foundation protection comes from the versioned
foundation contract, rather than replacing these old IDs in recovery records.
Neither validation nor a matching readback authorizes infrastructure application.
Plan input receipts bind the capability, authority and desired-policy digests.
See [accepted mirror publication](mirror-publication.md) for the protected child,
runtime readiness, credential ownership and independent destination receipts.
IaC's initial native child qualified commit
`a757460ee36e1fb4dca344f9b84678a118dea3ad` with both destination
acknowledgements and equal canonical/mirror refs; the linked publication guide
records its native pipeline and GitHub PR evidence. Each later publication
requires fresh source-bound admission and its own retained receipts.

## Read-only reconciliation

Retain provider responses under the active repository's `artifacts/` directory.
A snapshot contains `github.repository`, `github.actions`,
`github.history_guard`, `github.admission`, `canonical.project`,
`canonical.main`, `canonical.environment`, `personal.project` and
`personal.main`, using the corresponding GitHub and GitLab API response shapes.
Do not include credentials or CI variable responses.

```bash
python3 -B -m scripts.governance.reconciliation \
  --repository bijux-std \
  --snapshot artifacts/authority-governance/bijux-std-observations.json
```

The command writes a sanitized comparison to
`artifacts/authority-governance/bijux-std-reconciliation.json`. Missing
administrative fields, hidden bypass actors or anonymous GitLab projections are
`unavailable`, not proof of disabled CI or absent bypass. Observed contradictions
are `drift`; a complete matching observation is `matched`. All outcomes retain
`remote_writes: false` and `application_ready: false`. This command does not
fetch credentials, change settings or activate publication.

## Ontology ownership

Ontology is a Python library with adapters and reasoning code. Its profile uses
`common` and `python`, planned packages, no owned documentation publication,
and `python / 3.11` and `python / 3.13` product checks. It explicitly retains
`main_verification: existing-events`, as does Masterclass. No other repository
may claim that exception. Authored push, pull-request, merge-group and manual
verification remain intact.

Ontology owns any future product publication entrypoint; IaC owns the manual
controller. The current entrypoint map is empty and publication is disabled.
This declares ownership without inventing a release workflow or changing the
existing hub publisher.

Managed standards must be refreshed from the accepted immutable GitHub source,
with source receipts and both shared checksum manifests validated. Inventory,
generated Terraform inputs and repository contracts must then pass together.
Canonical read-only planning has separate native admission described in
[GitLab validation](gitlab-validation.md); historical GitHub application
admission cannot admit GitLab jobs.

## Staged GitHub foundation declarations

`inventory/foundation-transition.json` binds both foundations to the full accepted
Std revision and canonical source-owned contract digests. Its generation, exact
project identities, desired profile, declared observation and declared activation
are separate fields. A declaration is prospective: even a recorded matching
observation does not authenticate provider state or grant application authority.
The committed generation declares both foundations GitHub-owned after live
writer-state readback. Std retains native ruleset `30693258` and independent
history guard `27309240`; IaC retains native ruleset `30692989` and history guard
`27309246`. Native checks are bound to GitHub Actions App `15368`, with six Std
contexts and ten IaC contexts. Legacy publisher admission is absent; the retained
GitLab projects have CI and ordinary merge disabled and personal deploy keys are
read-only. Complete administrative reconciliation and historical recovery remain
separate unfinished acceptance, so the declared full observation stays
`unavailable` rather than claiming an unsupported complete match.

The staged development sets are the eleven product and hub repositories, those
eleven plus Std, and all thirteen after IaC follows Std. Both hubs and every
unaffected product retain their complete existing payload. Qualification keeps
current ownership. A frozen foundation has neither integration nor publication
writer; freezing a previous GitHub owner retains its ruleset custody without
allowing update or destruction. Retained canonical and personal GitLab projects
must become nonexecuting historical records after a qualified handover.

Prepare an explicit read-only candidate through the owning command:

```bash
python3 -B -m scripts.inventory.foundation_transition \
  --std-profile github-owned \
  --output artifacts/authority-governance/std-github.json
python3 -B -m scripts.terraform.render \
  --transition artifacts/authority-governance/std-github.json
python3 -B -m scripts.terraform.workspace prepare \
  --transition artifacts/authority-governance/std-github.json
```

Use both `--std-profile github-owned --iac-profile github-owned` for the
thirteen-member preview. Output files must be new ordinary files under
`artifacts/`; generation never edits current authority or committed Terraform
inputs. Fresh staged workspaces retain the exact source declaration and rendered
input hashes; changed source, generation or scope refuses replay. The independent
saved-plan census must cover the same complete roster, including unchanged
resources omitted from explicit operations. Caller allowlists cannot add an
excluded foundation.

Use `scripts.governance.reconciliation --transition DECLARATION` with the ordinary
snapshot arguments to compare a staged provider readback. GitHub-owned readback
requires native Actions check bindings and a complete bounded `github.ruleset_pages`
population proving the old publisher admission is absent. It also requires actual
nonexecuting GitLab projects, zero ordinary/deploy-key grants, disabled publication,
and preserved history guards. Frozen readback requires an active update guard with
no bypass. Before transfer, frozen and `github-validation` rehearsal states preserve the
personal mirror's dormant branch grant while the retained key has `can_push: false`.
After activation, frozen/read-only custody preserves the positively retained native
policy ID and the already-retired personal branch grant. Its complete census must
prove the old legacy admission absent; it cannot recreate that ID or grant. Final
GitHub-owned history separately requires removal of the personal branch grant. Canonical
protected environments retain their actual pre-disable grant IDs and supported
roles, together with the reviewed drained queue. Once CI is disabled, their live
surface is recorded as unavailable, never as an invented zero-role grant.

`github-validation` enables only source-bound read-only roots behind the surviving
zero-bypass update fence. Its readback requires read-default job tokens, no native
review approval, a complete source/workflow census and every historical writer
quarantined. Candidate contexts are separate from required admission contexts;
this profile grants no development, integration or publication writer. Hidden
administrative fields remain unavailable. A matching comparison
still returns `application_ready: false`; it does not qualify producers, authorize
a transition or establish continuous protection.

Historical direct writers continue to refuse both foundations, including no-op
operations. Neither profile selection, a matching declaration, a local fixture
nor a generation increment enables a replacement writer. Native validation,
exclusive controller ownership and protected handover require their own accepted
evidence before activation. Rollback also passes through a fresh zero-writer
interval and preserves any GitHub-only commit.

When adopting a later accepted Std revision, first refresh through the Std owners
and verify both managed checksum contracts. Then run
`python3 -B -m scripts.inventory.foundation_transition --refresh-source` to refresh
only these exact source bindings. Review the resulting inventory change and rerun
repository contracts. This command preserves desired/observed/activated profiles;
it cannot combine source refresh with a profile selection or activation.

A later source authority change may declare a foundation's current and target
identity as its exact GitHub repository only after its transition record has a
positive `github-owned` activation generation. The source validator then requires
both exact canonical and personal GitLab identities as nonexecuting historical
records, with synchronization disabled completely: no publisher, branches or
tags in `mirror_publication`. This is a source consistency check, not provider
proof or permission to apply settings. Desired state alone cannot select this
shape. A post-transfer frozen/read-only state retains GitHub ownership and the
same historical records; it cannot re-enroll the old writer. The other eleven
repository roles retain their current independent contracts.

The narrow authority PR must also regenerate `authority-governance.json` with
both foundation publication flags disabled, update contributor routing and attach
the actual activation, no-reverse-publication and historical-restoration receipts.
The current committed inventories remain on the existing route until those
operations and their source review are complete. No active GitHub-to-GitLab
synchronization is implied by retained historical identities.
