"""Describe the physical owners of the native standards workload."""
from __future__ import annotations
from pathlib import Path
from ..contracts.partitioning import configured_partitions

ROOT = Path(__file__).resolve().parents[4]


def owners(root: Path = ROOT, *, standards_only: bool = True) -> dict:
    if not standards_only:
        raise ValueError('UI execution is owned by bijux-ui; use a historical Std pin for the legacy graph')
    jobs = {}

    def add(name, operation, *, stage='validation', args=(), paths=(), needs=None):
        jobs[name] = dict(operation=operation, stage=stage, frontend=False,
                          args=list(args), paths=list(paths), needs=needs,
                          timeout_seconds=1800 if operation == 'contracts' else 1200)

    add('std / input plan', 'plan', stage='planning', paths=['artifacts/ci/input-plan.json'])
    add('std / standard', 'standard', needs=[])
    add('std / contracts', 'contracts', args=[0], needs=[])
    for index in range(1, configured_partitions()):
        add(f'std / contracts / partition {index + 1}', 'contracts', args=[index], needs=[])
    add('policy / canonical review', 'policy', needs=[])
    add('std / report', 'report', stage='acceptance', paths=['artifacts/ci/report', 'artifacts/bijux-checks'])
    return jobs
