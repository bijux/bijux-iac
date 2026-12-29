#!/usr/bin/env bash
# Materialize the consumer's pinned UI source without modifying existing checkouts.
set -euo pipefail

[[ "$#" == 0 ]] || { echo 'ERROR: UI source materialization takes no arguments' >&2; exit 2; }
repo_root="$(git rev-parse --show-toplevel)"
cd "${repo_root}"
pin=.github/standards/bijux-ui.sha
[[ -f "${pin}" && ! -L "${pin}" && ! -L .github && ! -L .github/standards ]] || { echo 'ERROR: UI source requires a regular tracked pin' >&2; exit 1; }
git ls-files --error-unmatch "${pin}" >/dev/null
ui_sha="$(cat "${pin}")"
[[ "${ui_sha}" =~ ^[0-9a-f]{40}$ && "${BIJUX_UI_REF:-}" == "${ui_sha}" ]] || { echo 'ERROR: UI reference must match the full tracked pin' >&2; exit 1; }
ui_root="${BIJUX_UI_ROOT:-}"
[[ "${ui_root}" == /* && "${ui_root}" != */../* && "${ui_root}" != */./* && "${ui_root}" != */ ]] || { echo 'ERROR: UI source root must be an absolute normalized path' >&2; exit 1; }

if [[ ! -e "${ui_root}" && ! -L "${ui_root}" ]]; then
  # New checkouts belong to the consumer's artifacts tree; never replace a checkout.
  cache="${repo_root}/artifacts/accepted-ui"
  [[ "${ui_root}" == "${cache}/${ui_sha}" && ! -L "${repo_root}/artifacts" && ! -L "${cache}" ]] || { echo 'ERROR: new UI sources must use the pinned artifacts cache' >&2; exit 1; }
  mkdir -p "${cache}"
  mkdir "${ui_root}"
  trap 'rm -rf -- "${ui_root}"' EXIT
  if ! (git -C "${ui_root}" init --quiet &&
        git -C "${ui_root}" remote add origin https://github.com/bijux/bijux-ui.git &&
        git -C "${ui_root}" fetch --quiet origin +refs/heads/main:refs/remotes/origin/main &&
        git -C "${ui_root}" merge-base --is-ancestor "${ui_sha}" refs/remotes/origin/main &&
        git -C "${ui_root}" checkout --quiet --detach "${ui_sha}"); then
    echo 'ERROR: could not materialize the pinned UI source from accepted main' >&2
    exit 1
  fi
  trap - EXIT
fi
[[ -d "${ui_root}/.git" && ! -L "${ui_root}" && ! -L "${ui_root}/.git" ]] || { echo 'ERROR: UI source requires a physical Git checkout' >&2; exit 1; }
[[ "$(git -C "${ui_root}" rev-parse --show-toplevel)" == "${ui_root}" && "$(git -C "${ui_root}" rev-parse HEAD)" == "${ui_sha}" ]] || { echo 'ERROR: UI checkout differs from its pin' >&2; exit 1; }
case "$(git -C "${ui_root}" remote get-url origin)" in
  https://github.com/bijux/bijux-ui.git|git@github.com:bijux/bijux-ui.git) ;;
  *) echo 'ERROR: UI checkout requires the official GitHub origin' >&2; exit 1 ;;
esac
[[ -z "$(git -C "${ui_root}" status --porcelain --untracked-files=all)" ]] || { echo 'ERROR: UI checkout contains modified or untracked inputs' >&2; exit 1; }
if [[ "$(git -C "${ui_root}" rev-parse --is-shallow-repository)" == true ]]; then
  git -C "${ui_root}" fetch --quiet --unshallow origin +refs/heads/main:refs/remotes/origin/main
else
  git -C "${ui_root}" fetch --quiet origin +refs/heads/main:refs/remotes/origin/main
fi
git -C "${ui_root}" merge-base --is-ancestor "${ui_sha}" refs/remotes/origin/main || { echo 'ERROR: UI pin must be in accepted main history' >&2; exit 1; }
[[ "$(cat "${pin}")" == "${ui_sha}" ]] || { echo 'ERROR: UI pin changed during materialization' >&2; exit 1; }
echo 'Pinned UI source is ready'
