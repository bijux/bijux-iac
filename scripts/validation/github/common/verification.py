"""Verify common evidence through the maintained origin and complete native family."""
from scripts.standards.ci import load_ci
from scripts.validation.github.producers.verification import verify
from scripts.validation.github.common.contracts import validate
from scripts.validation.github.common.completion import completed


def observe(root, profile, run_id, attempt, *, api, source_bytes, metadata, config, modules=None, parser=None):
    validate(config)
    return verify(root, profile, run_id, attempt, api=api, source_bytes=source_bytes,
        metadata=metadata, config=config, modules=modules or load_ci(root), complete=completed, parser=parser)
