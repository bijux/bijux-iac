#!/usr/bin/env bash
set -euo pipefail

source_root="${1:?explicit fetched standard checkout is required}"
expected_sha="${2:?expected full standard SHA is required}"
expected_origin="${BIJUX_STD_GIT_URL:-https://github.com/bijux/bijux-std.git}"
[[ "${expected_sha}" =~ ^[a-f0-9]{40}$ ]] || { echo 'ERROR: expected standard SHA must contain 40 lowercase hexadecimal characters' >&2; exit 1; }
# Refuse aliases before canonicalizing; recognition must not erase source identity.
source_probe="${source_root%/}"
while [[ -n "${source_probe}" && "${source_probe}" != / && "${source_probe}" != . ]]; do
  [[ ! -L "${source_probe}" ]] || { echo 'ERROR: standard source path must not contain a symlink' >&2; exit 1; }
  source_probe="$(dirname "${source_probe}")"
done
source_root="$(cd "${source_root}" && pwd -P)"
actual_root="$(git -C "${source_root}" rev-parse --show-toplevel)"
[[ "${actual_root}" == "${source_root}" ]] || { echo 'ERROR: standard authority must be an explicit repository root' >&2; exit 1; }
# Authentication rewrites select transport only; configured identity stays exact.
configured_origins=()
while IFS= read -r -d '' configured_origin; do
  configured_origins+=("${configured_origin}")
done < <(git -C "${source_root}" config --null --get-all remote.origin.url)
[[ "${#configured_origins[@]}" -eq 1 ]] || { echo 'ERROR: standard source requires one configured origin' >&2; exit 1; }
actual_origin="${configured_origins[0]}"
[[ "${actual_origin}" == "${expected_origin}" ]] || { echo 'ERROR: standard authority origin differs from requested source' >&2; exit 1; }
case "${BIJUX_STD_GIT_URL:-https://github.com/bijux/bijux-std.git}" in
  https://gitlab.com/*|git@gitlab.com:*|ssh://git@gitlab.com/*|ssh://git@gitlab.com:22/*)
    [[ "${BIJUX_STD_HISTORICAL_GITLAB_SOURCE:-0}" == '1' && "${expected_sha}" =~ ^[a-f0-9]{40}$ ]] || {
      echo 'ERROR: GitLab source is historical replay only; require BIJUX_STD_HISTORICAL_GITLAB_SOURCE=1 and an exact BIJUX_STD_REF' >&2; exit 1;
    } ;;
esac
if [[ "${BIJUX_STD_ALLOW_LOCAL_SOURCE:-0}" != '1' ]]; then
  case "${actual_origin}" in
    https://github.com/bijux/bijux-std.git|git@github.com:bijux/bijux-std.git) ;;
    https://gitlab.com/bijux-oss/bijux-std|https://gitlab.com/bijux-oss/bijux-std.git) ;;
    git@gitlab.com:bijux-oss/bijux-std|git@gitlab.com:bijux-oss/bijux-std.git) ;;
    ssh://git@gitlab.com/bijux-oss/bijux-std.git|ssh://git@gitlab.com:22/bijux-oss/bijux-std.git) ;;
    *) echo 'ERROR: source verification requires canonical bijux-std GitHub source or explicitly selected historical GitLab replay; local verification requires BIJUX_STD_ALLOW_LOCAL_SOURCE=1' >&2; exit 1 ;;
  esac
fi
[[ "$(git -C "${source_root}" rev-parse HEAD)" == "${expected_sha}" ]] || { echo 'ERROR: standard authority HEAD differs from requested SHA' >&2; exit 1; }
[[ -z "$(git -C "${source_root}" status --porcelain --untracked-files=all)" ]] || { echo 'ERROR: standard authority has modified or untracked inputs' >&2; exit 1; }
# Fetch the exact object independently; a matching incidental sibling HEAD is insufficient.
git -C "${source_root}" fetch --quiet --depth 1 origin "${expected_sha}"
[[ "$(git -C "${source_root}" rev-parse 'FETCH_HEAD^{commit}')" == "${expected_sha}" ]] || { echo 'ERROR: fetched standard source differs from requested SHA' >&2; exit 1; }
git -C "${source_root}" diff --quiet "${expected_sha}" --
[[ -z "$(git -C "${source_root}" status --porcelain --untracked-files=all)" ]] || { echo 'ERROR: standard authority changed during verification' >&2; exit 1; }
source_identity='GitHub'
case "${actual_origin}" in
  https://gitlab.com/bijux-oss/bijux-std|https://gitlab.com/bijux-oss/bijux-std.git|git@gitlab.com:bijux-oss/bijux-std|git@gitlab.com:bijux-oss/bijux-std.git|ssh://git@gitlab.com/bijux-oss/bijux-std.git|ssh://git@gitlab.com:22/bijux-oss/bijux-std.git)
    source_identity='GitLab bijux-oss/bijux-std project 88948041' ;;
esac
if [[ "${BIJUX_STD_ALLOW_LOCAL_SOURCE:-0}" == '1' ]]; then source_identity='local-verification-only'; fi
printf 'Verified %s source %s from %s\n' "${source_identity}" "${expected_sha}" "${actual_origin}"
