# Execution source identities

Local duties, governance plans and the checkout-free immutable reader use the
same source selector in `scripts/execution/inputs.py`. The map attributes SHA-256
bytes to canonical repository-relative paths. It supplements the exact source
commit and independent standards pins; it does not replace their trust decisions.

| Validation route | Directly hashed inputs |
| --- | --- |
| Make entrypoints | `Makefile`, every `makes/` fragment and the invoked `.bijux/shared/` Make/check libraries |
| Standards validation | `.bijux/checks.consumer.json`, all installed `.bijux/shared/` bytes and its directory manifest, plus `.github/` pins, projection manifests, scripts and workflow configuration |
| Governance and Terraform | `scripts/`, `inventory/`, the complete `infra/github/repository-rulesets/` source module including its provider lock, and `.github/` execution configuration |
| Contract tests | `tests/` implementation and fixture files, together with the route inputs above |

The selected installed projection is hashed directly. A standards pin or digest
row alone cannot explain away missing or changed executable bytes. The standards
duty separately verifies that projection against its immutable accepted source.
Mandatory entrypoints and manifests must exist; selected symbolic links, hard
links, special files and directory aliases refuse rather than disappear from the
population. Source reads are bounded and reject a changed file during capture.

The generated `infra/github/repository-rulesets/.terraform/` tree is excluded:
executions create fresh isolated
provider/state directories and use the committed module and provider lock.
Python `.pyc`/`.pyo` files below `__pycache__/` are also excluded consistently from
local and immutable archive observations. Warming an interpreter cache does not
change source identity. An unexpected `.py` in that directory, or bytecode outside
the cache boundary, remains selected rather than being hidden. Cache exclusion is
not permission to trust arbitrary cached executable bytes.

Root `artifacts/`, unrelated `docs/` pages and the repository README are outside
this execution population. The source commit still identifies them. This scope
does not claim that local file hashes establish a live run, producer approval,
provider authenticity or an atomic snapshot of an arbitrarily changing checkout.

## Reported Terraform tools

Before planning, the installer release metadata must agree with the module's
exact Terraform requirement. The exact GitHub provider requirement must agree
with both the selected version and constraint in its committed lock. These
repository-owned HCL files have a deliberately closed pin-only grammar; unknown
or additional structure refuses instead of being partially interpreted.

The CLI reports its actual version before initialization. After read-only
initialization of the isolated module, `terraform version -json` must report
that same CLI and exactly the declared GitHub provider selection. Only those
observed values populate the planned receipt's tool map. Missing or conflicting
provider metadata cannot become a literal successful tool claim. Terraform's
locked provider acquisition remains responsible for executable verification;
version agreement alone is not a provider signature or source approval.
