#!/usr/bin/env bash
# Install only the repository-reviewed Terraform release into owned artifacts.
set -euo pipefail
repo_root="$(git rev-parse --show-toplevel)"
cd "${repo_root}"
exec python3 -B -m scripts.terraform.installer
