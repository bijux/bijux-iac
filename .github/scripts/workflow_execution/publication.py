"""Manual publication API selection and local reusable caller admission."""
from __future__ import annotations

import copy
from .events import normalize_workflow_events
from .schema import PUBLICATION_ENTRYPOINTS, WorkflowExecutionPolicy
from .refs import project_publication_refs


def manual_publication_entrypoints(policy: WorkflowExecutionPolicy | None) -> set[str]:
    if policy is None:
        return set()
    return {identity for identity, definition in policy.get("publication_entrypoints", {}).items()
            if definition["mode"] == "manual-only"}


def requires_publication_projection(policy: WorkflowExecutionPolicy | None) -> bool:
    return bool(manual_publication_entrypoints(policy)) or (policy is not None and policy.get("publication_entrypoints") == {})


def project_publication_entrypoints(workflow_id: str, document: dict, policy: WorkflowExecutionPolicy | None) -> dict:
    projected = copy.deepcopy(document)
    if workflow_id not in manual_publication_entrypoints(policy):
        return projected
    events = normalize_workflow_events(workflow_id, document)
    if "workflow_dispatch" not in events or set(events) - {"workflow_dispatch", "workflow_call"}:
        raise ValueError(f"{workflow_id} must expose its canonical dispatch/call publication API")
    # Dispatch input/help/default identity and every job remain source-owned.
    events.pop("workflow_call", None)
    projected["on"] = events
    controlled = (policy or {}).get("publication_entrypoints", {}).get(workflow_id, {}).get("controller") == "iac"
    jobs = projected.get("jobs", {})
    ui_wrapper = workflow_id == "deploy-docs" and isinstance(jobs, dict) and set(jobs) == {"publication_admission", "publish"}
    if not controlled or "publication_admission" not in jobs or ui_wrapper:
        projected = project_publication_refs(workflow_id, projected, policy)
    return project_controller(workflow_id, projected) if controlled else projected


def validate_publication_calls(documents: dict[str, dict], policy: WorkflowExecutionPolicy | None) -> None:
    manual = manual_publication_entrypoints(policy)
    no_publishers = policy is not None and policy.get("publication_entrypoints") == {}
    if not manual and not no_publishers:
        return
    forbidden_entrypoints = PUBLICATION_ENTRYPOINTS if no_publishers else manual
    # Filename extensions are transport spelling, never a second publisher identity.
    canonical_names = {f"{identity}.{extension}": identity
                       for identity in forbidden_entrypoints for extension in ("yml", "yaml")}
    publisher_names = {f"{identity}.{extension}" for identity in manual for extension in ("yml", "yaml")}
    declared = set()
    for path in documents:
        identity = canonical_names.get(path.rsplit("/", 1)[-1])
        if identity is not None:
            if identity in declared:
                raise ValueError(f"duplicate canonical publication workflow identity: {identity}")
            declared.add(identity)
    for path, document in documents.items():
        jobs = document.get("jobs")
        if not isinstance(jobs, dict):
            raise ValueError(f"{path} caller jobs must be an object")
        for identity, job in jobs.items():
            if not isinstance(job, dict):
                raise ValueError(f"{path} caller job {identity} must be an object")
            target = job.get("uses")
            if "uses" in job and (not isinstance(target, str) or not target.strip()):
                raise ValueError(f"{path} caller job {identity} uses must be a workflow reference")
            if isinstance(target, str):
                reference = target.strip().split("@", 1)[0]
                if reference.rsplit("/", 1)[-1] in canonical_names:
                    raise ValueError(f"{path} job {identity} calls manual-only publication entrypoint {target}")
            controlled = no_publishers or any(entry.get("controller") == "iac" for entry in (policy or {}).get("publication_entrypoints", {}).values())
            basename = path.rsplit("/", 1)[-1]
            if controlled and external_publisher(job) and basename not in publisher_names:
                raise ValueError(f"{path} contains a renamed publisher outside canonical manual entrypoints")


def controller_admission_job(workflow_id: str) -> dict:
    return {
        "name": "publication / admission", "runs-on": "ubuntu-latest",
        "permissions": {"contents": "read", "checks": "read"},
        "steps": [
            {"name": "Checkout immutable workflow input", "uses": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "with": {"ref": "${{ github.sha }}", "persist-credentials": False}},
            {"name": "Authorize authenticated exact-commit publication", "env": {
                "GH_TOKEN": "${{ github.token }}", "PUBLICATION_REPOSITORY": "${{ github.repository }}",
                "PUBLICATION_EVENT": "${{ github.event_name }}", "PUBLICATION_REF": "${{ github.ref }}",
                "PUBLICATION_ACTOR": "${{ github.actor }}", "PUBLICATION_ACTOR_ID": "${{ github.actor_id }}",
                "PUBLICATION_TRIGGERING_ACTOR": "${{ github.triggering_actor }}",
                "PUBLICATION_CONTROLLER_ACTOR_ID": "${{ vars.BIJUX_PUBLICATION_ACTOR_ID }}",
                "PUBLICATION_COMMIT": "${{ inputs.accepted_commit }}", "PUBLICATION_RUN_SHA": "${{ github.sha }}",
                "PUBLICATION_WORKFLOW": workflow_id, "PUBLICATION_TAG": "" if workflow_id == "deploy-docs" else "${{ inputs.release_tag }}",
                "PYTHONPYCACHEPREFIX": "${{ github.workspace }}/artifacts/python/pycache",
            }, "run": "python3 .bijux/shared/bijux-gh/scripts/publication_admission.py"},
        ],
    }


def project_controller(workflow_id: str, document: dict) -> dict:
    projected = copy.deepcopy(document)
    if workflow_id == "release-foundation-image":
        return project_foundation_controller(projected)
    admission = controller_admission_job(workflow_id)
    jobs = projected.get("jobs", {})
    if "publication_admission" in jobs:
        if jobs["publication_admission"] != admission:
            raise ValueError("publication admission differs from its canonical definition")
        return projected
    dispatch = projected["on"].get("workflow_dispatch") or {}
    if not isinstance(dispatch, dict):
        raise ValueError("controller publication dispatch must be an object")
    inputs = dispatch.setdefault("inputs", {})
    inputs["accepted_commit"] = {"description": "Immutable accepted main commit selected by bijux-iac", "type": "string", "required": True}
    if workflow_id != "deploy-docs":
        if "release_tag" not in inputs:
            raise ValueError("controller releases require the canonical release_tag input")
        inputs["release_tag"]["required"] = True
    projected["on"]["workflow_dispatch"] = dispatch
    for name, job in jobs.items():
        if not isinstance(job, dict):
            raise ValueError(f"{name}: malformed publisher job")
        needs = job.get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        if not isinstance(needs, list) or "publication_admission" in needs:
            raise ValueError(f"{name}: ambiguous publication admission dependency")
        job["needs"] = ["publication_admission", *needs]
        condition = job.get("if", "success()")
        if not isinstance(condition, str):
            raise ValueError(f"{name}: malformed publication condition")
        expression = condition.strip()
        if expression.startswith("${{") and expression.endswith("}}"):
            expression = expression[3:-2].strip()
        job["if"] = "${{ needs.publication_admission.result == 'success' && (" + expression + ") }}"
    projected["jobs"] = {"publication_admission": admission, **jobs}
    return projected


def project_foundation_controller(document: dict) -> dict:
    """Admit the source-owned per-promotion guard without blocking candidate builds."""
    if document.get("concurrency") != {"group": "foundation-publication-${{ github.repository }}", "cancel-in-progress": False}:
        raise ValueError("foundation image publication requires non-cancelling whole-package concurrency")
    jobs = document.get("jobs")
    names = {"prepare", "build_amd64", "build_arm64", "assemble", "candidate_origin", "promote", "release_origin"}
    if not isinstance(jobs, dict) or set(jobs) != names or any(not isinstance(job, dict) for job in jobs.values()):
        raise ValueError("foundation image publisher must retain its seven owned jobs")
    for name, job in jobs.items():
        permissions = job.get("permissions")
        if not isinstance(permissions, dict):
            raise ValueError(f"{name}: foundation image permissions must be explicit")
        writable = {key for key, value in permissions.items() if value == "write"}
        allowed = ({"packages"} if name == "promote" else
                   {"contents", "id-token", "attestations"} if name == "release_origin" else
                   {"id-token", "attestations"} if name == "candidate_origin" else set())
        if writable - allowed or any(not isinstance(value, str) or value not in {"read", "write", "none"} for value in permissions.values()):
            raise ValueError(f"{name}: foundation image job has unexpected write permissions")
        steps = job.get("steps")
        if not isinstance(steps, list) or not steps or any(not isinstance(step, dict) for step in steps):
            raise ValueError(f"{name}: foundation image job requires explicit steps")
        checkout = steps[0]
        checkouts = [step for step in steps if str(step.get("uses", "")).split("@", 1)[0] == "actions/checkout"]
        if (len(checkouts) != 1 or checkout is not checkouts[0]
                or checkout.get("uses") != "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
                or set(checkout) - {"name", "uses", "with"} or not isinstance(checkout.get("with"), dict)
                or set(checkout["with"]) - {"ref", "persist-credentials", "fetch-depth"}
                or checkout["with"].get("ref") != "${{ github.sha }}"
                or checkout["with"].get("persist-credentials") is not False
                or ("fetch-depth" in checkout["with"] and checkout["with"]["fetch-depth"] not in (0, 1))):
            raise ValueError(f"{name}: foundation image admission requires the exact immutable checkout")
    if jobs["promote"]["permissions"].get("packages") != "write" or jobs["release_origin"]["permissions"].get("contents") != "write":
        raise ValueError("foundation image writers require their explicit scoped permissions")
    predicates = {
        "promote": ("${{ (inputs.operation == 'bootstrap' || inputs.operation == 'promote') && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}", ["prepare"]),
        "release_origin": ("${{ !cancelled() && needs.prepare.result == 'success' && (inputs.operation == 'repair-mapping' || (inputs.operation == 'promote' && needs.promote.result == 'success')) && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}", ["prepare", "promote"]),
    }
    for name, (condition, needs) in predicates.items():
        if jobs[name].get("if") != condition or jobs[name].get("needs") != needs:
            raise ValueError(f"{name}: foundation image writer condition or dependencies changed")
    for name, stage in (("promote", "promotion"), ("release_origin", "release-mapping")):
        job = jobs[name]
        steps = job.get("steps")
        if not isinstance(steps, list) or len(steps) < 2 or any(not isinstance(step, dict) for step in steps):
            raise ValueError(f"{name}: foundation image publisher steps are unavailable")
        guard = steps[1]
        expected_env = {
            "GH_TOKEN": "${{ github.token }}",
            "FOUNDATION_INPUTS_JSON": "${{ toJSON(inputs) }}",
            "FOUNDATION_PUBLICATION_ENABLED": "${{ vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED || '' }}",
            "FOUNDATION_CONTROLLER_REVISION": "${{ vars.BIJUX_FOUNDATION_CONTROLLER_REVISION || '' }}",
            "FOUNDATION_PUBLICATION_STAGE": stage,
            "PUBLICATION_REPOSITORY": "${{ github.repository }}", "PUBLICATION_EVENT": "${{ github.event_name }}",
            "PUBLICATION_REF": "${{ github.ref }}", "PUBLICATION_ACTOR": "${{ github.actor }}",
            "PUBLICATION_ACTOR_ID": "${{ github.actor_id }}", "PUBLICATION_TRIGGERING_ACTOR": "${{ github.triggering_actor }}",
            "PUBLICATION_CONTROLLER_ACTOR_ID": "${{ vars.BIJUX_PUBLICATION_ACTOR_ID || '' }}",
            "PUBLICATION_COMMIT": "${{ github.sha }}" if name == "release_origin" else "${{ inputs.accepted_commit }}", "PUBLICATION_RUN_SHA": "${{ github.sha }}",
            "PUBLICATION_WORKFLOW": "release-foundation-image", "PUBLICATION_TAG": "${{ inputs.release_tag }}",
        }
        if (set(guard) - {"name", "run", "env", "shell"} or guard.get("name") != "Authorize current admitted image promotion"
                or guard.get("run") != 'python3 -B "${FOUNDATION_SHARED_ROOT}/bijux-gh/scripts/foundation_image/cli.py" promotion-admission'
                or guard.get("shell", "bash") != "bash" or guard.get("env") != expected_env):
            raise ValueError(f"{name}: foundation image promotion guard differs from its owned contract")
        job_env, workflow_env = job.get("env", {}), document.get("env", {})
        if not isinstance(job_env, dict) or not isinstance(workflow_env, dict):
            raise ValueError(f"{name}: foundation image environment is malformed")
        root = job_env.get("FOUNDATION_SHARED_ROOT", workflow_env.get("FOUNDATION_SHARED_ROOT"))
        if root != "${{ github.repository == 'bijux/bijux-std' && 'shared' || '.bijux/shared' }}":
            raise ValueError(f"{name}: foundation image guard must use its owned shared source")
    return document


def external_publisher(job: dict) -> bool:
    import re
    for step in job.get("steps", []):
        if not isinstance(step, dict):
            raise ValueError("publisher steps must be objects")
        action = step.get("uses", "").split("@", 1)[0]
        if action in {"actions/deploy-pages", "pypa/gh-action-pypi-publish", "softprops/action-gh-release"}:
            return True
        if action == "docker/build-push-action" and step.get("with", {}).get("push") not in {None, False, "false"}:
            return True
        for line in str(step.get("run", "")).splitlines():
            if line.lstrip().startswith("#"):
                continue
            if re.search(r"foundation_image/cli\.py['\"]?\s+(?:promote|publish-mapping)(?:\s|$)", line):
                return True
            # A dry-run command cannot hide a later real publisher on the same line.
            for command in re.split(r"&&|\|\||[;|]", line):
                publisher = re.search(r"(?:^|\s)(?:cargo\s+publish|uv\s+publish|twine\s+upload|docker\s+push|gh\s+release\s+(?:create|upload)|(?:npm|pnpm)\s+(?:stage\s+)?publish|yarn\s+(?:npm\s+)?publish|\S*npm_release\.py\s+publish)\b", command)
                if publisher and not re.search(r"(?:^|\s)--dry-run(?:\s|$)", command):
                    return True
    return False
