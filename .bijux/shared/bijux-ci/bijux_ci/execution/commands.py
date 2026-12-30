"""Select source-owned standards operations without provider administration."""
from __future__ import annotations
from ..contracts.discovery import require
from ..contracts.partitioning import configured_partitions


def operation_commands(root, contract, *, artifact_root, node_executable, catalogue_python=None, provider_commands=None):
    operation, args = contract['operation'], contract['args']
    if operation == 'plan':
        code = ("import json,subprocess;from pathlib import Path; "
                "p=Path('artifacts/ci/input-plan.json');p.parent.mkdir(parents=True,exist_ok=True); "
                "p.write_text(json.dumps({'source_head':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),"
                "'selection':'standards-current-execution'})+'\\n')")
        return [['python3', '-B', '-c', code]]
    if operation in {'standard', 'policy'}:
        selected = (provider_commands or {}).get(operation)
        require(isinstance(selected, list) and selected, 'Provider policy commands are unavailable')
        return selected
    if operation == 'contracts':
        count = configured_partitions()
        require(isinstance(args, list) and len(args) == 1 and type(args[0]) is int and 0 <= args[0] < count,
                'Contract operation requires its source-owned partition index')
        require(isinstance(artifact_root, str) and artifact_root.startswith('artifacts/')
                and not any(part in {'', '.', '..'} for part in artifact_root.split('/')),
                'Contract artifacts require a bounded native owner path')
        return [['make', 'contract-tests' if args[0] == 0 else 'contract-unit-tests',
                 'CONTRACT_UNIT_PARTITION=' + str(args[0]),
                 'CONTRACT_UNIT_PARTITION_COUNT=' + str(count),
                 'CONTRACT_ARTIFACT_ROOT=' + artifact_root]]
    if operation == 'report':
        return [['bash', 'shared/bijux-checks/scripts/run-bijux-check-suite.sh',
                 '--consumer', '.bijux/checks.consumer.json', '--artifacts-dir', 'artifacts/bijux-checks']]
    raise ValueError('Unsupported CI operation; UI execution moved to bijux-ui and legacy operations require a historical Std pin')
