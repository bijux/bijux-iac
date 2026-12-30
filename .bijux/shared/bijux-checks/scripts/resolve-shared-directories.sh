#!/usr/bin/env bash
set -euo pipefail

mode="${1:-}"
config_path="${2:-}"
requested_capabilities="${3:-}"

if [[ "${mode}" != "--all" && "${mode}" != "--select" ]]; then
  echo "usage: resolve-shared-directories.sh <--all|--select> <config> [capabilities]" >&2
  exit 2
fi
if [[ ! -f "${config_path}" ]]; then
  echo "shared standards config is unavailable: ${config_path}" >&2
  exit 1
fi

all_directories() {
  awk '
    /^directories:/ {active=1; next}
    /^(capabilities|remote):/ {active=0}
    active && /^  - / {
      sub(/^  - /, "")
      print
    }
  ' "${config_path}"
}

capability_names() {
  awk '
    /^capabilities:/ {active=1; next}
    /^remote:/ {active=0}
    active && /^  [a-z0-9-]+:$/ {
      name=$0
      sub(/^  /, "", name)
      sub(/:$/, "", name)
      print name
    }
  ' "${config_path}"
}

selected_directories() {
  local capabilities="common"
  local known_capabilities
  known_capabilities="$(capability_names)"

  # Use one whitespace-normalized, distinct token set for admission and selection.
  local tokens
  tokens="$(printf '%s' "${requested_capabilities}" | awk '{for (i=1; i<=NF; i++) if (!seen[$i]++) print $i}')"
  if [[ -z "${tokens}" ]]; then
    echo "explicit shared standards capabilities must not be blank" >&2
    exit 2
  fi
  while IFS= read -r capability; do
    if [[ "${capability}" == docs ]]; then
      echo 'documentation moved to bijux-ui; use a pinned bijux-ui source, or retain your historical bijux-std pin' >&2
      exit 2
    fi
    if ! grep -Fxq "${capability}" <<<"${known_capabilities}"; then
      echo "unknown shared standards capability: ${capability}" >&2
      exit 2
    fi
    if [[ "${capability}" != common ]]; then capabilities+=" ${capability}"; fi
  done <<<"${tokens}"

  awk -v requested=" ${capabilities} " '
    /^capabilities:/ {active=1; next}
    /^remote:/ {active=0; capability=""; next}
    active && /^  [a-z0-9-]+:$/ {
      capability=$0
      sub(/^  /, "", capability)
      sub(/:$/, "", capability)
      next
    }
    active && /^    - / && index(requested, " " capability " ") {
      value=$0
      sub(/^    - /, "", value)
      if (!seen[value]++) {
        print value
      }
    }
  ' "${config_path}"
}

if [[ "${mode}" == "--all" || ( "$#" -lt 3 && -z "${requested_capabilities}" ) ]]; then
  all_directories
else
  selected_directories
fi
