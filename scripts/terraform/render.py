#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.inventory.roles import github_development_inventory
from scripts.inventory.repositories import ROOT, validated_inventory


TFVARS_PATH = ROOT / "infra/github/repository-rulesets/terraform.auto.tfvars.json"


def render_payload(inventory: dict | None = None, *, transition=None) -> dict:
    inventory = github_development_inventory(validated_inventory() if inventory is None else inventory, transition=transition)
    repositories = {repository["name"]: repository for repository in inventory["repositories"]}
    return {
        "ruleset_repositories": sorted(repositories),
        "ruleset_required_approving_review_count": 0,
        "ruleset_required_status_checks": {
            name: repositories[name]["governance"]["branch_protection"]["required_status_checks"]
            for name in sorted(repositories)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--write", action="store_true", help="write the tfvars file")
    modes.add_argument(
        "--check",
        action="store_true",
        help="fail if the committed tfvars file does not match the rendered payload",
    )
    parser.add_argument("--transition", type=Path, help="preview an explicit staged declaration")
    args = parser.parse_args()
    transition = None
    if args.transition:
        from scripts.inventory.foundation_transition import load_transition, transition_view
        transition = transition_view(load_transition(args.transition))
        if args.write:
            parser.error("prospective authority cannot replace current committed Terraform inputs")

    payload = render_payload(transition=transition)
    rendered = json.dumps(payload, indent=2, sort_keys=False) + "\n"

    if args.write:
        TFVARS_PATH.write_text(rendered, encoding="utf-8")
        print(f"wrote {TFVARS_PATH}")
        return

    if args.check:
        current = TFVARS_PATH.read_text(encoding="utf-8")
        if current != rendered:
            raise SystemExit(
                "generated tfvars drift: run python3 -m scripts.terraform.render --write"
            )
        print("tfvars: OK")
        return

    print(rendered, end="")


if __name__ == "__main__":
    main()
