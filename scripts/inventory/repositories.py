from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "inventory/repositories.json"

# Membership requires an independently reviewed source change. Capability facts
# remain editable only in repositories.json, not in this admission roster.
APPROVED_REPOSITORY_NAMES = (
    "bijux-iac", "bijux-std", "bijux.github.io", "bijux-masterclass",
    "bijux-genomics", "bijux-core", "bijux-atlas", "bijux-gnss",
    "bijux-canon", "bijux-pollenomics", "bijux-proteomics",
    "bijux-phylogenetics", "bijux-ontology", "bijux-ro-crate-node",
)

BASELINE_REQUIRED_STATUS_CHECKS = {
    "policy / github",
    "policy / pr approval",
    "std / standard",
    "std / report",
}


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate inventory key: {key}")
        result[key] = value
    return result


def load_inventory(path: Path | None = None) -> dict[str, Any]:
    path = INVENTORY_PATH if path is None else path
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def family_facts(inventory: dict[str, Any]) -> dict[str, tuple[str, str, str, str]]:
    rows = inventory.get("repositories")
    if (not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in rows)
            or len(rows) != len(APPROVED_REPOSITORY_NAMES)
            or {row["name"] for row in rows} != set(APPROVED_REPOSITORY_NAMES)):
        raise ValueError("capability facts must cover exactly the independently approved family")
    selected = {row["name"]: row for row in rows}
    facts = {}
    for name in APPROVED_REPOSITORY_NAMES:
        row = selected[name]
        delivery = row.get("delivery")
        if (not isinstance(row.get("class"), str) or not isinstance(row.get("stack"), str)
                or not isinstance(delivery, dict) or set(delivery) != {"documentation", "packages"}
                or not all(isinstance(value, str) for value in delivery.values())):
            raise ValueError(name + ": capability facts are incomplete")
        facts[name] = (row["class"], row["stack"], delivery["documentation"], delivery["packages"])
    return facts


class _FamilyRepositories(Mapping):
    """Keep ROOT imports checkout-free and derive tuple facts only on lookup."""

    def __iter__(self):
        return iter(APPROVED_REPOSITORY_NAMES)

    def __len__(self):
        return len(APPROVED_REPOSITORY_NAMES)

    def __contains__(self, name):
        return name in APPROVED_REPOSITORY_NAMES

    def __getitem__(self, name):
        if name not in self:
            raise KeyError(name)
        return family_facts(load_inventory())[name]


FAMILY_REPOSITORIES = _FamilyRepositories()


def canonical_inventory(inventory: dict[str, Any]) -> str:
    family_facts(inventory)
    repositories = {repo["name"]: repo for repo in inventory["repositories"]}
    class_order = ("foundation", "hubs", "rust", "python", "node")
    repository_keys = ("name", "class", "stack", "delivery", "settings", "governance")
    normalized = {
        "version": inventory["version"],
        "classes": {name: inventory["classes"][name] for name in class_order},
        "repository_settings_defaults": inventory["repository_settings_defaults"],
        "workflow_execution_defaults": inventory["workflow_execution_defaults"],
        "repositories": [{key: repositories[name][key] for key in repository_keys} for name in FAMILY_REPOSITORIES],
    }
    return json.dumps(normalized, indent=2) + "\n"


def merged_repository_settings(
    inventory: dict[str, Any],
    repository: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(repository.get("settings"), dict) or repository["settings"]:
        raise ValueError("repository settings overrides are unsupported; family defaults own the complete policy")
    return dict(inventory["repository_settings_defaults"])


def validated_inventory() -> dict[str, Any]:
    from scripts.inventory.validate import validate_inventory

    inventory = load_inventory()
    validate_inventory(inventory)
    return inventory


def validate_owner(owner: str) -> None:
    if owner != "bijux":
        raise SystemExit("governance owner must be bijux")
