#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
bash "${script_dir}/scripts/assert-index-visibility.sh" "${repo_root}"
source "${script_dir}/scripts/standard-source-layout.sh"
in_bijux_std_repo=0
if is_standard_source_checkout "${repo_root}"; then in_bijux_std_repo=1; fi
ui_pin="${repo_root}/.github/standards/bijux-ui.sha"
ui_source_sha=""
if [[ "${in_bijux_std_repo}" == 0 && ( -e "${ui_pin}" || -L "${ui_pin}" ) ]]; then
  [[ -f "${ui_pin}" && ! -L "${ui_pin}" && ! -L "${repo_root}/.github" && ! -L "${repo_root}/.github/standards" ]] || {
    echo 'ERROR: UI source selection requires a regular tracked pin' >&2; exit 1;
  }
  git -C "${repo_root}" ls-files --error-unmatch .github/standards/bijux-ui.sha >/dev/null || {
    echo 'ERROR: UI source selection requires a regular tracked pin' >&2; exit 1;
  }
  ui_source_sha="$(cat "${ui_pin}")"
  [[ "${ui_source_sha}" =~ ^[a-f0-9]{40}$ ]] || { echo 'ERROR: UI source selection requires a full lowercase SHA' >&2; exit 1; }
fi
if [[ "${in_bijux_std_repo}" == 0 && -z "${ui_source_sha}" ]] && {
  [[ -e "${repo_root}/.bijux/shared/bijux-docs" || -L "${repo_root}/.bijux/shared/bijux-docs" ]] ||
  [[ -e "${repo_root}/shared/bijux-docs" || -L "${repo_root}/shared/bijux-docs" ]];
}; then
  echo 'ERROR: documentation moved to bijux-ui; select a pinned bijux-ui source or retain your historical bijux-std pin' >&2
  exit 1
fi
ui_default_selection=0
if [[ -n "${ui_source_sha}" && "${BIJUX_STD_CAPABILITIES+x}" != x ]]; then ui_default_selection=1; fi
bijux_std_artifact_root="${repo_root}/artifacts/bijux-std"
mkdir -p "${bijux_std_artifact_root}"
default_config_path="${repo_root}/.bijux/shared/bijux-checks/bijux-std-checks.yml"
if [[ ! -f "${default_config_path}" ]]; then
  default_config_path="${repo_root}/shared/bijux-checks/bijux-std-checks.yml"
fi
config_path="${BIJUX_STD_CONFIG:-${default_config_path}}"

if [[ ! -f "${config_path}" ]]; then
  echo "ERROR: missing config ${config_path}" >&2
  exit 1
fi

directory_resolver="${script_dir}/scripts/resolve-shared-directories.sh"
if [[ ! -x "${directory_resolver}" ]]; then
  echo "ERROR: shared directory resolver is unavailable: ${directory_resolver}" >&2
  exit 1
fi

read_scalar() {
  local key="$1"
  awk -F': ' -v key="${key}" '$1 == key {print $2; exit}' "${config_path}" | tr -d '"'
}

read_directories() {
  "${directory_resolver}" --all "${config_path}"
}

read_selected_directories() {
  if [[ "${BIJUX_STD_CAPABILITIES+x}" == x ]]; then
    "${directory_resolver}" --select "${config_path}" "${BIJUX_STD_CAPABILITIES}"
  else
    "${directory_resolver}" --all "${config_path}"
  fi
}

resolve_local_rel() {
  local rel="$1"
  if [[ "${rel}" == shared/* && -d "${repo_root}/.bijux/shared" && "${in_bijux_std_repo}" != "1" ]]; then
    printf '.bijux/%s\n' "${rel}"
    return
  fi
  printf '%s\n' "${rel}"
}

manifest_rel="$(read_scalar manifest)"
git_url_default="$(read_scalar '  git_url')"
default_ref="$(read_scalar '  default_ref')"
tag_pattern_default="$(read_scalar '  tag_pattern')"

std_git_url="${BIJUX_STD_GIT_URL:-${git_url_default}}"
update_channel="${BIJUX_STD_UPDATE_CHANNEL:-branch}"
std_ref="${BIJUX_STD_REF:-${default_ref}}"
tag_pattern="${BIJUX_STD_TAG_PATTERN:-${tag_pattern_default}}"
allow_missing_dirs="${BIJUX_STD_UPDATE_ALLOW_MISSING_DIRS:-0}"
self_repo_mode="${BIJUX_STD_SELF_REPO_MODE:-auto}"
preserve_unselected="${BIJUX_STD_UPDATE_PRESERVE_UNSELECTED:-0}"
[[ "${preserve_unselected}" == 0 || "${preserve_unselected}" == 1 ]] || { echo "ERROR: preserve-unselected must be 0 or 1" >&2; exit 1; }
all_directories="$(read_directories)"
selected_directories="$(read_selected_directories)"

case "${std_git_url}" in
  https://gitlab.com/*|git@gitlab.com:*|ssh://git@gitlab.com/*|ssh://git@gitlab.com:22/*)
    [[ "${update_channel}" == 'branch' ]] || {
      echo 'ERROR: historical GitLab replay requires the branch update channel with an exact commit SHA; tag selection is unavailable' >&2; exit 1;
    }
    [[ "${BIJUX_STD_HISTORICAL_GITLAB_SOURCE:-0}" == '1' && "${std_ref}" =~ ^[a-f0-9]{40}$ ]] || {
      echo 'ERROR: GitLab source is historical replay only; require BIJUX_STD_HISTORICAL_GITLAB_SOURCE=1 and an exact BIJUX_STD_REF' >&2; exit 1;
    } ;;
esac

resolve_ref() {
  if [[ "${update_channel}" == "tag" ]]; then
    local latest_tag
    latest_tag="$(git ls-remote --tags --refs "${std_git_url}" "${tag_pattern}" | awk '{print $2}' | sed 's#refs/tags/##' | sort -V | tail -n 1)"
    if [[ -z "${latest_tag}" ]]; then
      echo "ERROR: no tags found matching pattern '${tag_pattern}' in ${std_git_url}" >&2
      exit 1
    fi
    echo "${latest_tag}"
    return
  fi

  echo "${std_ref}"
}

resolved_ref="$(resolve_ref)"
tmp_dir="$(mktemp -d "${bijux_std_artifact_root}/update-source.XXXXXX")"
staging_dir="$(mktemp -d "${bijux_std_artifact_root}/update-stage.XXXXXX")"
cleanup() {
  rm -rf "${tmp_dir}"
  rm -rf "${staging_dir}"
}
trap cleanup EXIT

clone_from_ref() {
  local ref_name="$1"
  local destination="${tmp_dir}/bijux-std"
  git init --quiet "${destination}"
  git -C "${destination}" remote add origin "${std_git_url}"
  git -C "${destination}" fetch --quiet --depth 1 origin "${ref_name}"
  git -C "${destination}" checkout --quiet --detach FETCH_HEAD
}

directory_tree_sha256() {
  local target_dir="$1"
  "${script_dir}/scripts/directory-tree-sha256.sh" "${target_dir}"
}

set_manifest_sha_for_dir() {
  local manifest_path="$1"
  local dir_rel="$2"
  local sha="$3"
  local tmp_manifest="${manifest_path}.tmp"

  awk -v dir_rel="${dir_rel}" -v sha="${sha}" '
    BEGIN {updated=0}
    $2 == dir_rel {print sha " " dir_rel; updated=1; next}
    {print}
    END {
      if (!updated) {
        print sha " " dir_rel
      }
    }
  ' "${manifest_path}" > "${tmp_manifest}"
  mv "${tmp_manifest}" "${manifest_path}"
}

rewrite_manifest_for_directories() {
  local manifest_path="$1"
  local directories="$2"
  local ordered_manifest="${manifest_path}.ordered"
  : >"${ordered_manifest}"

  while IFS= read -r dir_rel; do
    entry="$(awk -v dir_rel="${dir_rel}" '$2 == dir_rel {print; exit}' "${manifest_path}")"
    if [[ -z "${entry}" ]]; then
      echo "ERROR: shared manifest entry is unavailable after refresh: ${dir_rel}" >&2
      exit 1
    fi
    printf '%s\n' "${entry}" >>"${ordered_manifest}"
  done <<<"${directories}"

  mv "${ordered_manifest}" "${manifest_path}"
}

manifest_local_rel="$(resolve_local_rel "${manifest_rel}")"
manifest_path="${repo_root}/${manifest_local_rel}"
if [[ ! -f "${manifest_path}" ]]; then
  echo "ERROR: missing local manifest ${manifest_path}" >&2
  exit 1
fi

declare -a missing_dirs=()
declare -a update_dirs=()
declare -a skipped_dirs=()

should_use_self_repo_mode=0
if [[ "${self_repo_mode}" == "on" ]]; then
  should_use_self_repo_mode=1
elif [[ "${self_repo_mode}" == "auto" && "${in_bijux_std_repo}" == "1" ]]; then
  should_use_self_repo_mode=1
fi

if [[ "${preserve_unselected}" == "1" && ( "${in_bijux_std_repo}" == "1" || "${should_use_self_repo_mode}" == "1" || -z "${BIJUX_STD_CAPABILITIES:-}" || "${allow_missing_dirs}" != "0" ) ]]; then
  echo "ERROR: additive refresh requires explicit consumer capabilities and all required source directories" >&2
  exit 1
fi

if [[ "${should_use_self_repo_mode}" == "1" ]]; then
  while IFS= read -r remote_dir_rel; do
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    local_dir="${repo_root}/${local_dir_rel}"
    if [[ ! -d "${local_dir}" ]]; then
      if [[ "${allow_missing_dirs}" == "1" ]]; then
        skipped_dirs+=("${remote_dir_rel}")
        echo "⚠ missing local directory in bijux-std: ${local_dir_rel}; skipping because BIJUX_STD_UPDATE_ALLOW_MISSING_DIRS=1"
        continue
      fi
      missing_dirs+=("${local_dir_rel}")
      continue
    fi
    update_dirs+=("${remote_dir_rel}")
  done <<<"${all_directories}"

  if (( ${#missing_dirs[@]} > 0 )); then
    echo "ERROR: local refresh aborted; required directory missing in bijux-std:" >&2
    for dir_rel in "${missing_dirs[@]}"; do
      echo "  - ${dir_rel}" >&2
    done
    echo "Hint: rerun with BIJUX_STD_UPDATE_ALLOW_MISSING_DIRS=1 to skip missing directories." >&2
    exit 1
  fi

  for remote_dir_rel in "${update_dirs[@]}"; do
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    dir_sha="$(directory_tree_sha256 "${repo_root}/${local_dir_rel}")"
    set_manifest_sha_for_dir "${manifest_path}" "${remote_dir_rel}" "${dir_sha}"
    echo "→ refreshed manifest hash for ${local_dir_rel}"
  done
  rewrite_manifest_for_directories "${manifest_path}" "${all_directories}"

  if (( ${#skipped_dirs[@]} > 0 )); then
    for dir_rel in "${skipped_dirs[@]}"; do
      echo "→ kept local ${dir_rel}"
    done
  fi

  echo "→ refreshed ${manifest_rel}"
  echo "✔ bijux-std local shared manifest refresh complete"
  exit 0
fi

if [[ "${BIJUX_STD_ALLOW_LOCAL_SOURCE:-0}" != "1" ]]; then
  case "${std_git_url}" in
    https://github.com/bijux/bijux-std.git|git@github.com:bijux/bijux-std.git) ;;
    https://gitlab.com/bijux-oss/bijux-std|https://gitlab.com/bijux-oss/bijux-std.git) ;;
    git@gitlab.com:bijux-oss/bijux-std|git@gitlab.com:bijux-oss/bijux-std.git) ;;
    ssh://git@gitlab.com/bijux-oss/bijux-std.git|ssh://git@gitlab.com:22/bijux-oss/bijux-std.git) ;;
    *) echo "ERROR: source verification requires canonical bijux-std GitHub source or explicitly selected historical GitLab replay; local verification must be explicit" >&2; exit 1 ;;
  esac
fi
expected_sha=""
if [[ "${resolved_ref}" =~ ^[a-f0-9]{40}$ ]]; then
  expected_sha="${resolved_ref}"
else
  if [[ "${resolved_ref}" == refs/* ]]; then
    remote_matches="$(git ls-remote "${std_git_url}" "${resolved_ref}" "${resolved_ref}^{}")"
  else
    remote_matches="$(git ls-remote "${std_git_url}" "refs/heads/${resolved_ref}" "refs/tags/${resolved_ref}" "refs/tags/${resolved_ref}^{}")"
  fi
  [[ -n "${remote_matches}" ]] || { echo "ERROR: requested standard ref is unavailable: ${resolved_ref}" >&2; exit 1; }
  if [[ "$(printf '%s\n' "${remote_matches}" | awk '$2 !~ /\^\{\}$/ {n++} END {print n}')" != "1" ]]; then
    echo "ERROR: ambiguous standard ref; use a full commit SHA" >&2; exit 1
  fi
  expected_sha="$(printf '%s\n' "${remote_matches}" | awk 'END {print $1}')"
fi
if ! clone_from_ref "${resolved_ref}"; then
  echo "ERROR: unable to fetch exact requested standard ref ${resolved_ref}; no fallback is permitted" >&2
  exit 1
fi
fetched_sha="$(git -C "${tmp_dir}/bijux-std" rev-parse HEAD)"
[[ "${fetched_sha}" == "${expected_sha}" ]] || { echo "ERROR: requested and fetched standard SHA differ" >&2; exit 1; }
BIJUX_STD_GIT_URL="${std_git_url}" bash "${script_dir}/scripts/verify-accepted-source.sh" "${tmp_dir}/bijux-std" "${fetched_sha}"

# Select the accepted source's capability closure, including newly introduced
# common dependencies. Retain the old inventory for local user-work guards.
remote_config="${tmp_dir}/bijux-std/shared/bijux-checks/bijux-std-checks.yml"
[[ -f "${remote_config}" && ! -L "${remote_config}" ]] || { echo "ERROR: accepted source capability inventory is unavailable" >&2; exit 1; }
remote_all_directories="$("${directory_resolver}" --all "${remote_config}")"
python3 - "${remote_all_directories}" <<'PY_INVENTORY'
import re,sys
rows=sys.argv[1].splitlines()
if not rows or len(set(rows))!=len(rows) or any(not re.fullmatch(r'shared/bijux-[a-z]+(?:-[a-z]+)*',row) for row in rows):
    raise SystemExit('ERROR: accepted source requires a finite canonical capability inventory')
PY_INVENTORY
if [[ "${BIJUX_STD_CAPABILITIES+x}" == x ]]; then
  selected_directories="$("${directory_resolver}" --select "${remote_config}" "${BIJUX_STD_CAPABILITIES}")"
else
  selected_directories="${remote_all_directories}"
  if [[ "${ui_default_selection}" == 1 ]]; then
    common_directories="$("${directory_resolver}" --select "${remote_config}" common)"
    selected_directories=""
    while IFS= read -r remote_dir_rel; do
      [[ "${remote_dir_rel}" != "shared/bijux-docs" ]] || continue
      local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
      if grep -Fxq "${remote_dir_rel}" <<<"${common_directories}" || [[ -e "${repo_root}/${local_dir_rel}" || -L "${repo_root}/${local_dir_rel}" || -e "${repo_root}/${remote_dir_rel}" || -L "${repo_root}/${remote_dir_rel}" ]]; then
        selected_directories="${selected_directories}${selected_directories:+$'\n'}${remote_dir_rel}"
      fi
    done <<<"${remote_all_directories}"
  fi
fi
while IFS= read -r selected_directory; do
  grep -Fxq "${selected_directory}" <<<"${remote_all_directories}" || { echo "ERROR: accepted capability references an unowned directory" >&2; exit 1; }
done <<<"${selected_directories}"
all_directories="$(printf '%s\n%s\n' "${all_directories}" "${remote_all_directories}" | awk 'NF && !seen[$0]++')"

while IFS= read -r remote_dir_rel; do
  src="${tmp_dir}/bijux-std/${remote_dir_rel}"
  if [[ ! -d "${src}" ]]; then
    if [[ "${allow_missing_dirs}" == "1" ]]; then
      skipped_dirs+=("${remote_dir_rel}")
      echo "⚠ missing source directory in bijux-std: ${remote_dir_rel}; skipping because BIJUX_STD_UPDATE_ALLOW_MISSING_DIRS=1"
      continue
    fi
    missing_dirs+=("${remote_dir_rel}")
    continue
  fi
  update_dirs+=("${remote_dir_rel}")
done <<<"${selected_directories}"

if (( ${#missing_dirs[@]} > 0 )); then
  echo "ERROR: update aborted before applying changes; source directory missing in bijux-std:" >&2
  for dir_rel in "${missing_dirs[@]}"; do
    echo "  - ${dir_rel}" >&2
  done
  echo "Hint: rerun with BIJUX_STD_UPDATE_ALLOW_MISSING_DIRS=1 to skip missing directories." >&2
  exit 1
fi

for remote_dir_rel in "${update_dirs[@]}"; do
  src="${tmp_dir}/bijux-std/${remote_dir_rel}"
  "${script_dir}/scripts/directory-tree-sha256.sh" --structure "${src}" >/dev/null
  local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
  stage="${staging_dir}/${local_dir_rel}"
  mkdir -p "$(dirname "${stage}")"
  cp -R "${src}" "${stage}"
  [[ "$("${script_dir}/scripts/directory-tree-sha256.sh" --structure "${src}")" == "$("${script_dir}/scripts/directory-tree-sha256.sh" --structure "${stage}")" ]] || { echo "ERROR: staged source structure differs from pinned input" >&2; exit 1; }
done

BIJUX_STD_GIT_URL="${std_git_url}" bash "${script_dir}/scripts/verify-accepted-source.sh" "${tmp_dir}/bijux-std" "${fetched_sha}"

# Both installed and legacy managed trees may contain user work.
assert_managed_pristine() {
  local managed_rel="$1"
  if [[ -d "${repo_root}/${managed_rel}" || -L "${repo_root}/${managed_rel}" ]]; then
    "${script_dir}/scripts/directory-tree-sha256.sh" --structure "${repo_root}/${managed_rel}" >/dev/null
  fi
  if git -C "${repo_root}" rev-parse --verify HEAD >/dev/null 2>&1 && [[ -n "$(git -C "${repo_root}" ls-files --others -- "${managed_rel}")" ]]; then
    echo "ERROR: preserve untracked managed input before refresh; only tracked inputs may be replaced: ${managed_rel}" >&2; exit 1
  fi
  if ! git -C "${repo_root}" diff --quiet -- "${managed_rel}" || ! git -C "${repo_root}" diff --cached --quiet -- "${managed_rel}"; then
    echo "ERROR: preserve local managed changes before refresh: ${managed_rel}" >&2; exit 1
  fi
}
while IFS= read -r remote_dir_rel; do
  local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
  assert_managed_pristine "${local_dir_rel}"
  if [[ "${local_dir_rel}" != "${remote_dir_rel}" ]]; then
    assert_managed_pristine "${remote_dir_rel}"
  fi
done <<<"${all_directories}"
if ! git -C "${repo_root}" diff --quiet -- "${manifest_local_rel}" || ! git -C "${repo_root}" diff --cached --quiet -- "${manifest_local_rel}"; then
  echo "ERROR: preserve local manifest changes before refresh" >&2; exit 1
fi
# An additive refresh retains only installed components proven against their
# previously accepted authority; a matching local checksum alone grants no trust.
preserved_directories=""
preserved_records="${tmp_dir}/preserved-components.tsv"
: > "${preserved_records}"
validate_preserved_components() {
  python3 - "${manifest_path}" "${all_directories}" <<'PY_MANIFEST'
import re, sys
from pathlib import Path
known = set(sys.argv[2].splitlines())
seen = set()
for line in Path(sys.argv[1]).read_text().splitlines():
    fields = line.split()
    if len(fields) != 2 or not re.fullmatch(r"[0-9a-f]{64}", fields[0]) or fields[1] not in known or fields[1] in seen:
        raise SystemExit("ERROR: additive refresh requires unique canonical shared manifest rows")
    seen.add(fields[1])
PY_MANIFEST
  while IFS= read -r remote_dir_rel; do
    if grep -Fxq "${remote_dir_rel}" <<<"${selected_directories}"; then continue; fi
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    row="$(awk -v rel="${remote_dir_rel}" '$2 == rel {print $1}' "${manifest_path}")"
    if [[ ! -e "${repo_root}/${local_dir_rel}" && -z "${row}" ]]; then continue; fi
    [[ -d "${repo_root}/${local_dir_rel}" && ! -L "${repo_root}/${local_dir_rel}" && -n "${row}" ]] || { echo "ERROR: retained component or manifest row is missing: ${remote_dir_rel}" >&2; exit 1; }
    [[ -n "$(git -C "${repo_root}" ls-files -- "${local_dir_rel}")" && -z "$(git -C "${repo_root}" ls-files --others -- "${local_dir_rel}")" ]] || { echo "ERROR: retained component must contain only tracked inputs: ${remote_dir_rel}" >&2; exit 1; }
    pin_rel=".github/standards/bijux-std.sha"
    if [[ "${remote_dir_rel}" == "shared/bijux-docs" ]]; then pin_rel=".github/standards/bijux-docs.sha"; fi
    pin_path="${repo_root}/${pin_rel}"
    [[ -f "${pin_path}" && ! -L "${pin_path}" ]] || { echo "ERROR: retained component requires its exact tracked source pin: ${pin_rel}" >&2; exit 1; }
    git -C "${repo_root}" ls-files --error-unmatch "${pin_rel}" >/dev/null
    assert_managed_pristine "${pin_rel}"
    retained_sha="$(cat "${pin_path}")"
    [[ "${retained_sha}" =~ ^[a-f0-9]{40}$ ]] || { echo "ERROR: retained component pin requires full lowercase SHA" >&2; exit 1; }
    prior="${tmp_dir}/retained-source-${retained_sha}"
    if [[ ! -d "${prior}" ]]; then
      git init --quiet "${prior}"
      git -C "${prior}" remote add origin "${std_git_url}"
      git -C "${prior}" fetch --quiet --depth 1 origin "${retained_sha}"
      git -C "${prior}" checkout --quiet --detach FETCH_HEAD
    fi
    BIJUX_STD_GIT_URL="${std_git_url}" bash "${script_dir}/scripts/verify-accepted-source.sh" "${prior}" "${retained_sha}" >/dev/null
    [[ "$(cat "${pin_path}")" == "${retained_sha}" ]] || { echo "ERROR: retained component source pin changed during verification" >&2; exit 1; }
    python3 - "${repo_root}/${local_dir_rel}" <<'PY_COMPONENT'
import os, stat, sys
from pathlib import Path
root = Path(sys.argv[1])
for directory, folders, files in os.walk(root, followlinks=False):
    for name in folders + files:
        path = Path(directory) / name
        mode = path.lstat()
        if path.is_symlink() or not (stat.S_ISDIR(mode.st_mode) or stat.S_ISREG(mode.st_mode)) or (stat.S_ISREG(mode.st_mode) and mode.st_nlink != 1):
            raise SystemExit("ERROR: retained component requires regular source paths: " + str(path))
PY_COMPONENT
    expected="$(awk -v rel="${remote_dir_rel}" '$2 == rel {print $1}' "${prior}/${manifest_rel}")"
    actual="$(directory_tree_sha256 "${repo_root}/${local_dir_rel}")"
    [[ "${expected}" =~ ^[a-f0-9]{64}$ && "${row}" == "${expected}" && "${actual}" == "${expected}" ]] || { echo "ERROR: retained component differs from its accepted source: ${remote_dir_rel}" >&2; exit 1; }
    [[ "$("${script_dir}/scripts/directory-tree-sha256.sh" --structure "${repo_root}/${local_dir_rel}")" == "$("${script_dir}/scripts/directory-tree-sha256.sh" --structure "${prior}/${remote_dir_rel}")" ]] || { echo "ERROR: retained component structure differs from its accepted source: ${remote_dir_rel}" >&2; exit 1; }
    if [[ "${remote_dir_rel}" != "shared/bijux-docs" ]]; then
      newer="$(awk -v rel="${remote_dir_rel}" '$2 == rel {print $1}' "${tmp_dir}/bijux-std/${manifest_rel}")"
      [[ "${newer}" == "${expected}" ]] || { echo "ERROR: retained runtime component differs from new source; select its capability: ${remote_dir_rel}" >&2; exit 1; }
    fi
    printf '%s\t%s\t%s\n' "${remote_dir_rel}" "${retained_sha}" "${actual}" >> "${preserved_records}"
    preserved_directories="${preserved_directories}${preserved_directories:+$'\n'}${remote_dir_rel}"
  done <<<"${all_directories}"
}
if [[ "${preserve_unselected}" == "1" ]]; then
  [[ ! -L "${manifest_path}" && -n "$(git -C "${repo_root}" ls-files -- "${manifest_local_rel}")" ]] || { echo "ERROR: additive refresh requires a tracked regular manifest" >&2; exit 1; }
  validate_preserved_components
fi
python3 - "${bijux_std_artifact_root}/source-provenance.json" "${std_git_url}" "${resolved_ref}" "${fetched_sha}" "${BIJUX_STD_ALLOW_LOCAL_SOURCE:-0}" "${BIJUX_STD_UPDATE_DRY_RUN:-0}" <<'PY_RECEIPT'
import json,sys
from pathlib import Path
record = dict(result="planned",origin=sys.argv[2],requested_ref=sys.argv[3],resolved_sha=sys.argv[4],verification_only=sys.argv[5]=='1',dry_run=sys.argv[6]=='1')
if sys.argv[2] in {
    "https://gitlab.com/bijux-oss/bijux-std", "https://gitlab.com/bijux-oss/bijux-std.git",
    "git@gitlab.com:bijux-oss/bijux-std", "git@gitlab.com:bijux-oss/bijux-std.git",
    "ssh://git@gitlab.com/bijux-oss/bijux-std.git", "ssh://git@gitlab.com:22/bijux-oss/bijux-std.git",
}:
    # Project identity names the configured canonical origin; acceptance is separate.
    record["historical_replay"] = True
    record["source_project"] = dict(host="gitlab.com", path="bijux-oss/bijux-std", id=88948041,
                                    identity_basis="configured-canonical-origin")
Path(sys.argv[1]).write_text(json.dumps(record,indent=2)+'\n')
PY_RECEIPT
if [[ "${BIJUX_STD_UPDATE_DRY_RUN:-0}" == "1" ]]; then
  for remote_dir_rel in "${update_dirs[@]}"; do
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    if [[ -d "${repo_root}/${local_dir_rel}" ]]; then
      diff -ru "${repo_root}/${local_dir_rel}" "${staging_dir}/${local_dir_rel}" || [[ "$?" == "1" ]]
    else
      printf 'Add managed directory %s\n' "${local_dir_rel}"
    fi
  done
  while IFS= read -r remote_dir_rel; do
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    if [[ "${in_bijux_std_repo}" == "0" ]] && { [[ -n "${BIJUX_STD_CAPABILITIES:-}" ]] || [[ "${ui_default_selection}" == 1 ]]; } && ! grep -Fxq "${remote_dir_rel}" <<<"${selected_directories}" && [[ "${preserve_unselected}" == "0" && -d "${repo_root}/${local_dir_rel}" ]]; then
      printf 'Remove unselected managed directory %s\n' "${local_dir_rel}"
    fi
    if [[ "${local_dir_rel}" != "${remote_dir_rel}" && -d "${repo_root}/${remote_dir_rel}" ]] && grep -Fxq "${remote_dir_rel}" <<<"${selected_directories}"; then
      printf 'Remove legacy managed directory %s\n' "${remote_dir_rel}"
    fi
  done <<<"${all_directories}"
  echo "Verified standard refresh plan; managed consumer paths were not changed"
  exit 0
fi
if [[ "${ui_default_selection}" == 1 ]]; then
  [[ -f "${ui_pin}" && ! -L "${ui_pin}" && "$(cat "${ui_pin}")" == "${ui_source_sha}" ]] || {
    echo 'ERROR: UI source pin changed during standard refresh planning' >&2; exit 1;
  }
fi
recovery_dir="$(mktemp -d "${bijux_std_artifact_root}/recovery-source.XXXXXX")"
cp "${manifest_path}" "${recovery_dir}/shared-dir-sha256.txt"
while IFS= read -r remote_dir_rel; do
  local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
  if [[ -d "${repo_root}/${local_dir_rel}" ]]; then
    mkdir -p "${recovery_dir}/$(dirname "${local_dir_rel}")"
    cp -R "${repo_root}/${local_dir_rel}" "${recovery_dir}/${local_dir_rel}"
  fi
  if [[ "${local_dir_rel}" != "${remote_dir_rel}" && -d "${repo_root}/${remote_dir_rel}" ]]; then
    mkdir -p "${recovery_dir}/$(dirname "${remote_dir_rel}")"
    cp -R "${repo_root}/${remote_dir_rel}" "${recovery_dir}/${remote_dir_rel}"
  fi
done <<<"${all_directories}"
python3 - "${bijux_std_artifact_root}/source-provenance.json" "${recovery_dir}" "${repo_root}/.github/standards/bijux-std.sha" <<'PY_RECOVERY'
import json,sys
from pathlib import Path
path=Path(sys.argv[1]);record=json.loads(path.read_text());pin=Path(sys.argv[3])
record.update(recovery_directory=sys.argv[2],previous_standard_sha=pin.read_text().strip() if pin.is_file() else None)
path.write_text(json.dumps(record,indent=2)+'\n')
PY_RECOVERY
for remote_dir_rel in "${update_dirs[@]}"; do
  local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
  stage="${staging_dir}/${local_dir_rel}"
  dst="${repo_root}/${local_dir_rel}"

  preserve_children=0
  if (( ${#skipped_dirs[@]} > 0 )); then
    for skipped_dir in "${skipped_dirs[@]}"; do
      if [[ "${skipped_dir}" == "${remote_dir_rel}/"* ]]; then
        preserve_children=1
        break
      fi
    done
  fi

  if [[ "${preserve_children}" == "1" ]]; then
    mkdir -p "${dst}"
    cp -R "${stage}/." "${dst}/"
    echo "→ updated ${local_dir_rel} (preserved skipped nested directories)"
  else
    rm -rf "${dst}"
    mkdir -p "$(dirname "${dst}")"
    cp -R "${stage}" "${dst}"
    echo "→ updated ${local_dir_rel}"
  fi

  dir_sha="$(directory_tree_sha256 "${dst}")"
  set_manifest_sha_for_dir "${manifest_path}" "${remote_dir_rel}" "${dir_sha}"

  if [[ "${local_dir_rel}" != "${remote_dir_rel}" && -d "${repo_root}/${remote_dir_rel}" ]]; then
    rm -rf "${repo_root:?}/${remote_dir_rel}"
    echo "→ removed legacy ${remote_dir_rel}"
  fi
done

if [[ "${preserve_unselected}" == "0" && "${in_bijux_std_repo}" == "0" ]] && { [[ -n "${BIJUX_STD_CAPABILITIES:-}" ]] || [[ "${ui_default_selection}" == 1 ]]; }; then
  while IFS= read -r remote_dir_rel; do
    if grep -Fxq "${remote_dir_rel}" <<<"${selected_directories}"; then
      continue
    fi
    local_dir_rel="$(resolve_local_rel "${remote_dir_rel}")"
    local_dir="${repo_root}/${local_dir_rel}"
    if [[ -d "${local_dir}" ]]; then
      rm -rf "${local_dir}"
      echo "→ removed unselected ${local_dir_rel}"
    fi
  done <<<"${all_directories}"
fi
if [[ "${preserve_unselected}" == "1" ]]; then
  # Retain each existing row and add only newly selected installed components.
  installed_directories="$(awk '{print $2}' "${manifest_path}")"
  rewrite_manifest_for_directories "${manifest_path}" "${installed_directories}"
  original_preserved="$(cat "${preserved_records}")"
  preserved_directories=""
  : > "${preserved_records}"
  validate_preserved_components
  [[ "$(cat "${preserved_records}")" == "${original_preserved}" ]] || { echo "ERROR: retained components changed during additive refresh" >&2; exit 1; }
else
  rewrite_manifest_for_directories "${manifest_path}" "${selected_directories}"
fi

if [[ -d "${repo_root}/.bijux/shared" && "${in_bijux_std_repo}" != "1" ]]; then
  if [[ -d "${repo_root}/shared" ]]; then
    if [[ -z "$(find "${repo_root}/shared" -mindepth 1 -print -quit 2>/dev/null)" ]]; then
      rmdir "${repo_root}/shared"
      echo "→ removed legacy shared/"
    fi
  fi
fi

if (( ${#skipped_dirs[@]} > 0 )); then
  for dir_rel in "${skipped_dirs[@]}"; do
    echo "→ kept local ${dir_rel}"
  done
fi

python3 - "${bijux_std_artifact_root}/source-provenance.json" "${preserve_unselected}" "${preserved_records}" <<'PY_FINISH'
import json,sys
from pathlib import Path
path=Path(sys.argv[1]);record=json.loads(path.read_text());record['result']='refreshed'
record['preserve_unselected'] = sys.argv[2] == '1'
record['retained_components'] = [dict(directory=row[0],source_sha=row[1],tree_sha256=row[2]) for line in Path(sys.argv[3]).read_text().splitlines() if (row := line.split('\t'))]
path.write_text(json.dumps(record,indent=2)+'\n')
PY_FINISH
echo "→ refreshed ${manifest_rel}"
echo "✔ bijux-std shared directories updated from ${std_git_url}@${resolved_ref}"
