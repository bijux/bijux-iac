# Terraform CLI installation trust

`bash scripts/terraform/install.sh` installs Terraform **1.16.5** under
`artifacts/tools`. The repository-reviewed
[`cli-release.json`](../scripts/terraform/cli-release.json) is the installer trust
root: it binds the complete supported platform population, archive SHA256 and
executable SHA256. Approval comes from review and acceptance of that source
change. A checksum list fetched during installation cannot approve itself, and
installation never retrieves or trusts a replacement checksum list.

Supported targets are Linux x86_64 (`linux_amd64`), Linux AArch64
(`linux_arm64`) and macOS Apple Silicon (`darwin_arm64`). Other targets, including
Intel macOS, refuse. The installer selects the actual host; there is no command
line version, platform, URL, digest or trust-root override.

The pinned archive identities originate from HashiCorp's
[Terraform 1.16.5 release](https://releases.hashicorp.com/terraform/1.16.5/) and
[checksum manifest](https://releases.hashicorp.com/terraform/1.16.5/terraform_1.16.5_SHA256SUMS).
The committed manifest also records the checksum-list digest for provenance.
This is reviewed digest pinning; the installer does not claim vendor-signature
verification. Terraform provider dependencies retain their separate committed
`.terraform.lock.hcl`; neither provider locks nor the offline profile validator
in [#52](https://github.com/bijux/bijux-iac/issues/52) establish CLI identity.

Before opening a ZIP or extracting anything, installation checks the complete
archive against its selected reviewed hash. ZIPs must contain exactly the
ordinary `terraform` and `LICENSE.txt` members, with bounded sizes and supported
compression. Only the selected executable bytes are written, after their own
reviewed hash matches. Download redirects and incomplete or unsupported release
metadata refuse. Downloads and installation staging stay under `artifacts/tools`;
verified files and receipts are published by atomic replacement.

Every invocation rechecks any cached archive, executable and installation
receipt. A matching executable can be admitted without a network request even
when its old receipt is absent, because its bytes are checked directly against
the reviewed executable hash. A receipt never substitutes for that check. A
present receipt must bind exactly the selected version, platform, archive,
executable and canonical release metadata digest. The installer verifies the
CLI's JSON version and platform only **after** approving its bytes. It disables
Terraform checkpoint requests for this probe. A wrong cached identity refuses;
it is never silently overwritten or executed.

## Version and trust-root changes

1. Select a specific vendor release and retain its official checksum manifest
   and all three supported archives under `artifacts/`. Compare each archive's
   SHA256 with its exact unique entry in that manifest before inspecting its
   contents. Retain the source URLs, manifest hash and observed executable
   hashes for review. Never generate approval from an arbitrary download URL or
   a cached executable's self-reported version.
2. Change `VERSION` and the complete `cli-release.json` together. Update the
   application version pin and prerequisite documentation in the same reviewed
   change. Adding a platform requires its explicit host mapping, reviewed
   identities and qualification; incomplete metadata is not a fallback.
3. Review the source digest changes and their vendor provenance. Exercise all
   supported target archives and the installer refusal/reuse controls. Execute
   the release on available native supported hosts and record any execution
   limitations honestly. Run the repository gates before accepting the change.
4. Merge through the normal canonical review and publication route. Only the
   accepted repository revision becomes the new installer trust root. Updating
   release metadata grants no infrastructure application or publication rights.

## Refusal and recovery

Keep the error and relevant file hashes under `artifacts/` before recovery.
Compare the accepted release file with the selected version/platform and inspect
`artifacts/tools/terraform-installation.json`. Do not bypass digest checks, edit
a receipt to force acceptance, or trust a fresh checksum list as a remedy.

For a corrupt or mismatched cache, move only the identified archive,
`artifacts/tools/terraform` and its installation receipt to a named quarantine
under `artifacts/terraform-installer/`, after checking that no local validation
process uses them. Retry the unchanged accepted installer to download and verify
a fresh archive. Preserve unrelated tools and caches. Network or vendor
unavailability can be recovered with a previously approved matching executable
or archive; an unavailable trust file always refuses. A vendor identity change
requires the reviewed source procedure above.
