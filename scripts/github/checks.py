"""Verify and retain the accepted GitHub Actions producers before enforcement."""
from __future__ import annotations

import base64
import binascii
import hashlib
import copy
import json
import re
import subprocess
import time

from scripts.github.api import GH_TIMEOUT_SECONDS, gh_api_json
from scripts.github.audit import STATUS_APP_ID
from scripts.inventory.repositories import ROOT, validated_inventory
from scripts.inventory.roles import github_development_inventory
from scripts.inventory.workflows import merged_workflow_execution
from scripts.io.json import strict_json
from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.github.identity import require_repository_identity
from scripts.github.workflow_producers import outcome_identity, qualify_workflow_producers, recheck_workflow_runs
from scripts.github.workflow_sources import accepted_workflow_scope, require_accepted_producer_source

PR_ONLY_CHECKS = {"policy / pr approval"}
MAX_CHECK_PAGES = 10
CHECK_PAGE_SIZE = 100


def check_identities(rows):
    return [{**{key: row[key] for key in ('id', 'name', 'head_sha') if key in row}, **outcome_identity(row),
             **{key: {'id': row[key]['id']} for key in ('app', 'check_suite')
                if isinstance(row.get(key), dict) and 'id' in row[key]}}
            for row in rows]


class CheckObservationUnavailable(ValueError):
    """Retain the complete observed population without admitting its producers."""
    def __init__(self, message, checks, *, source_evidence=None):
        super().__init__(message)
        self.checks = check_identities(checks)
        self.source_evidence = source_evidence


class CheckObservation:
    """Enumerate suites and their runs under one shared request budget."""
    def __init__(self, repository: str, commit: str):
        self.repository, self.commit, self.requests = repository, commit, 0

    def read(self, path):
        if self.requests >= 40:
            raise ValueError('accepted check observation exhausted its request budget')
        self.requests += 1
        return gh_api_json(path)

    def collection(self, path, member):
        result, identifiers, total = [], set(), None
        for number in range(1, MAX_CHECK_PAGES + 1):
            separator = '&' if '?' in path else '?'
            response = self.read(f'{path}{separator}per_page={CHECK_PAGE_SIZE}&page={number}')
            if (not isinstance(response, dict) or type(response.get('total_count')) is not int
                    or not isinstance(response.get(member), list)):
                raise ValueError('malformed accepted check population response')
            observed_total, rows = response['total_count'], response[member]
            if observed_total < 0 or observed_total > MAX_CHECK_PAGES * CHECK_PAGE_SIZE:
                raise ValueError('accepted check population exceeds its page budget')
            if total is None:
                total = observed_total
            if observed_total != total or len(rows) > CHECK_PAGE_SIZE:
                raise ValueError('accepted check population changed during pagination')
            for row in rows:
                if not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] <= 0:
                    raise ValueError('malformed accepted check population member')
                if row['id'] in identifiers:
                    raise ValueError('duplicate accepted check population member')
                identifiers.add(row['id'])
                result.append(row)
            if len(result) == total:
                return result
            if len(result) > total or len(rows) < CHECK_PAGE_SIZE:
                raise ValueError('incomplete accepted check population')
        raise ValueError('accepted check population exhausted its page budget')

    def source(self, row):
        if (row.get('head_sha') != self.commit or not isinstance(row.get('app'), dict)
                or type(row['app'].get('id')) is not int or row['app']['id'] != STATUS_APP_ID):
            raise ValueError('malformed accepted check source identity')

    def snapshot(self):
        base = f'repos/bijux/{self.repository}'
        suites = self.collection(f'{base}/commits/{self.commit}/check-suites?app_id={STATUS_APP_ID}', 'check_suites')
        runs, identifiers = [], set()
        for suite in suites:
            self.source(suite)
            for run in self.collection(f"{base}/check-suites/{suite['id']}/check-runs?filter=all", 'check_runs'):
                self.source(run)
                if (not isinstance(run.get('name'), str) or not run['name']
                        or not isinstance(run.get('check_suite'), dict)
                        or type(run['check_suite'].get('id')) is not int
                        or run['check_suite']['id'] != suite['id']):
                    raise ValueError('malformed accepted check run or suite identity')
                if run['id'] in identifiers:
                    raise ValueError('duplicate check run across suites')
                identifiers.add(run['id'])
                runs.append(run)
        return {'suites': sorted(suites, key=lambda row: row['id']),
                'runs': sorted(runs, key=lambda row: row['id'])}


def check_runs(repository: str, commit: str, *, required_contexts: set[str] | None = None,
               accepted_pr: dict | None = None) -> list[dict]:
    if not isinstance(repository, str) or repository not in GITHUB_IDENTITIES or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('check observation requires an exact declared repository and commit')
    observation = CheckObservation(repository, commit)
    before = observation.snapshot()
    qualified = copy.deepcopy(before['runs'])
    try:
        details = qualify_workflow_producers(observation, qualified, before['suites'], required_contexts, accepted_pr)
        after = observation.snapshot()
        if before != after:
            raise ValueError('accepted suite or run population changed during observation')
        recheck_workflow_runs(observation, details)
    except (KeyError, TypeError, ValueError, subprocess.CalledProcessError) as error:
        raise CheckObservationUnavailable(str(error), before['runs'],
                                          source_evidence=getattr(error, 'source_evidence', None)) from error
    return qualified


def latest_producers(commit: str, runs: list[dict]) -> dict[str, dict]:
    latest = {}
    for run in runs:
        if run["head_sha"] != commit or run["app"]["id"] != STATUS_APP_ID:
            continue
        if run["id"] > latest.get(run["name"], {}).get("id", -1):
            latest[run["name"]] = run
    return latest


def associated_pulls(repository: str, commit: str) -> list[dict]:
    """Enumerate the full bounded association before choosing a unique merge."""
    deadline = time.monotonic() + 90
    rows, numbers = [], set()
    for page in range(1, MAX_CHECK_PAGES + 1):
        # A new read must have time for its own bounded transport to finish.
        if deadline - time.monotonic() <= GH_TIMEOUT_SECONDS:
            raise ValueError('accepted PR association exceeded its time budget')
        response = gh_api_json(f'repos/bijux/{repository}/commits/{commit}/pulls?per_page=100&page={page}')
        if time.monotonic() >= deadline:
            raise ValueError('accepted PR association exceeded its time budget')
        if not isinstance(response, list) or len(response) > 100:
            raise ValueError('malformed accepted PR association page')
        for pr in response:
            if not isinstance(pr, dict) or type(pr.get('number')) is not int or pr['number'] <= 0 or pr['number'] in numbers:
                raise ValueError('malformed or duplicate accepted PR association')
            numbers.add(pr['number']); rows.append(pr)
        if len(response) < 100:
            return rows
    raise ValueError('accepted PR association exceeded its page budget')


def accepted_merge(repository: str, main: dict, prs: list[dict]) -> dict:
    """Bind PR evidence to this exact main merge, never an older accepted head."""
    matches = [pr for pr in prs if pr.get("merged_at") and pr.get("merge_commit_sha") == main["sha"]]
    if len(matches) != 1:
        raise ValueError("current main must identify exactly one accepted pull request")
    pr = matches[0]
    parents = main.get("parents", [])
    head = pr.get("head", {}).get("sha") if isinstance(pr.get("head"), dict) else None
    if (not isinstance(parents, list) or len(parents) != 2
            or not all(isinstance(parent, dict) and isinstance(parent.get("sha"), str)
                       and re.fullmatch(r"[0-9a-f]{40}", parent["sha"]) for parent in parents)
            or parents[1].get("sha") != head
            or not isinstance(pr.get("base"), dict) or pr["base"].get("ref") != "main"
            or pr["base"].get("sha") != parents[0].get("sha")
            or not isinstance(pr["base"].get("repo"), dict)
            or pr["base"]["repo"].get("full_name") != f"bijux/{repository}"
            or pr.get("state") != "closed" or type(pr.get("number")) is not int
            or not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}", head)):
        raise ValueError("accepted verification requires an exact ancestry-preserving main merge")
    if not isinstance(pr.get("user"), dict) or not isinstance(pr["user"].get("login"), str):
        raise ValueError("accepted pull request must identify its original author")
    require_repository_identity(repository, pr['base']['repo'])
    if (pr["user"]["login"] == "dependabot[bot]"
            or (pr["user"]["login"] == "github-actions[bot]"
                and pr["head"].get("ref") == "automation/dependency-lock-refresh")):
        raise ValueError("a dependency notification cannot establish accepted verification")
    return pr


def verify_remote_execution(repository: str, commit: str, expected: dict) -> dict:
    path = '.github/standards/repo-config.manifest.json'
    if not re.fullmatch(r'[a-f0-9]{40}', commit):
        raise ValueError('accepted consumer revision is not immutable')
    response = gh_api_json(f"repos/bijux/{repository}/contents/{path}?ref={commit}")
    prefix = f'https://api.github.com/repos/bijux/{repository}'
    if (not isinstance(response, dict) or response.get('type') != 'file'
            or response.get('path') != path or response.get('name') != 'repo-config.manifest.json'
            or response.get('url') != f'{prefix}/contents/{path}?ref={commit}'
            or not isinstance(response.get('sha'), str) or not re.fullmatch(r'[a-f0-9]{40}', response['sha'])
            or response.get('git_url') != f'{prefix}/git/blobs/{response["sha"]}'
            or type(response.get('size')) is not int or not 0 <= response['size'] <= 1024 * 1024
            or response.get('encoding') != 'base64' or not isinstance(response.get('content'), str)
            or not re.fullmatch(r'[A-Za-z0-9+/=\r\n]*', response['content'])):
        raise ValueError("accepted consumer workflow declaration is unavailable")
    try:
        raw = base64.b64decode(response['content'].replace('\n', '').replace('\r', ''), validate=True)
    except (ValueError, binascii.Error):
        raise ValueError('accepted consumer workflow declaration encoding differs') from None
    if len(raw) != response['size'] or hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest() != response['sha']:
        raise ValueError('accepted consumer workflow declaration content identity differs')
    manifest = strict_json(raw)
    if (not isinstance(manifest, dict) or not isinstance(manifest.get("repositories"), list)
            or not all(isinstance(entry, dict) for entry in manifest["repositories"])):
        raise ValueError("accepted consumer workflow declaration is malformed")
    entries = [entry for entry in manifest["repositories"] if entry.get("name") == repository]
    if len(entries) != 1 or not isinstance(entries[0].get("workflow_execution_policy"), dict):
        raise ValueError("accepted consumer workflow declaration is malformed")
    if any(entries[0]["workflow_execution_policy"].get(key) != value for key, value in expected.items()):
        raise ValueError("accepted consumer has not adopted the declared workflow execution policy")
    return entries[0]


def producer_evidence(inventory: dict, *, transition=None) -> dict:
    receipt = {"remote_writes": False, "repositories": [], "errors": []}
    for repository in github_development_inventory(inventory, transition=transition)["repositories"]:
        name = repository["name"]
        observation = {"repository": name, "checks": [], "errors": []}
        receipt["repositories"].append(observation)
        try:
            identity = require_repository_identity(name, gh_api_json(f'repos/bijux/{name}'))
            observation['repository_identity'] = identity
            main_commit = gh_api_json(f"repos/bijux/{name}/commits/main")
            commit = main_commit["sha"]
            if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError("main must resolve to an immutable accepted commit")
            observation["main_commit"] = commit
            execution = merged_workflow_execution(inventory, repository)
            if execution["main_verification"] not in {"accepted-pull-request", "existing-events"}:
                raise ValueError("unknown main verification policy")
            accepted_only = execution["main_verification"] == "accepted-pull-request"
            contexts = repository['governance']['branch_protection']['required_status_checks']
            main_runs = [] if accepted_only else check_runs(name, commit, required_contexts=set(contexts) - PR_ONLY_CHECKS)
            main = latest_producers(commit, main_runs)
            observation['observed_checks'] = check_identities(main_runs)
            prs = associated_pulls(name, commit)
            merged = accepted_merge(name, main_commit, prs)
            declaration = verify_remote_execution(name, commit, execution)
            directory = gh_api_json(f'repos/bijux/{name}/contents/.github/workflows?ref={commit}')
            scope = accepted_workflow_scope(declaration, directory, existing_events=not accepted_only)
            pr_sha = merged["head"]["sha"]
            observation["verification_source"] = "accepted-pull-request" if accepted_only else "existing-events"
            observation["accepted_pr"] = {"number": merged["number"], "commit": pr_sha, "merge_commit": commit}
            pr_contexts = set(contexts) if accepted_only else set(contexts) & PR_ONLY_CHECKS
            pr_runs = check_runs(name, pr_sha, required_contexts=pr_contexts, accepted_pr=merged)
            accepted_pr = latest_producers(pr_sha, pr_runs)
            observation['observed_checks'].extend(check_identities(pr_runs))
            for context in contexts:
                # PR-only verification requires exact accepted merge ancestry and
                # adoption of that execution policy. Existing-event repositories
                # retain their current-main result, including failed retries.
                run = accepted_pr.get(context) if accepted_only or context in PR_ONLY_CHECKS else main.get(context)
                if run is None or run.get("status") != "completed" or run.get("conclusion") != "success":
                    observation["errors"].append(f"no healthy accepted GitHub Actions producer for {context!r}")
                    continue
                try:
                    require_accepted_producer_source(name, run, scope, merged,
                                                    main_source=not accepted_only and context not in PR_ONLY_CHECKS)
                except ValueError as error:
                    observation['errors'].append(f'no healthy accepted GitHub Actions producer for {context!r}: {error}')
                    continue
                observation["checks"].append({"context": context, "commit": run["head_sha"],
                                              "check_run_id": run["id"], "app_id": run["app"]["id"],
                                              "producer": run['producer']})
            current = gh_api_json(f"repos/bijux/{name}/commits/main")
            if not isinstance(current, dict) or current.get("sha") != commit:
                raise ValueError("main changed while accepted verification evidence was collected")
            require_repository_identity(name, gh_api_json(f'repos/bijux/{name}'))
        except (KeyError, TypeError, ValueError, subprocess.CalledProcessError) as error:
            if isinstance(error, CheckObservationUnavailable):
                observation.setdefault('observed_checks', []).extend(error.checks)
                if error.source_evidence is not None:
                    observation['source_evidence'] = error.source_evidence
            observation["errors"].append(f"producer discovery unavailable: {error}")
        receipt["errors"].extend(f"{name}: {error}" for error in observation["errors"])
    receipt["status"] = "producers-unverified" if receipt["errors"] else "producers-verified"
    return receipt


def require_producers(inventory: dict) -> dict:
    receipt = producer_evidence(inventory)
    path = ROOT / "artifacts/governance/producers.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(receipt, indent=2) + "\n")
    if receipt["errors"]:
        raise ValueError("\n".join(receipt["errors"]))
    return receipt


if __name__ == "__main__":
    inventory = validated_inventory()
    require_producers(inventory)
    print(f"accepted check producers: OK ({len(github_development_inventory(inventory)['repositories'])} GitHub development repositories)")
