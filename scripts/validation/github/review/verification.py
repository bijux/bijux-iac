"""Reobserve complete current review inputs after maintained native origin verification."""
import importlib.util
from scripts.standards.ci import load_ci
from scripts.standards.source import ordinary, require
from scripts.validation.github import execution
from scripts.validation.github.producers.verification import verify
from scripts.validation.github.review import collector
from scripts.validation.github.review.contracts import validate
from scripts.validation.github.review.completion import completed


def maintained(checkout):
    path = ordinary(checkout / 'shared/bijux-gh/policy/reviews.py')
    spec = importlib.util.spec_from_file_location('bijux_owned_review_inputs', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def observe(root, profile, run_id, attempt, *, api, source_bytes, metadata, config,
            modules=None, parser=None, reviews_module=None):
    validate(config); modules = modules or load_ci(root)
    result = verify(root, profile, run_id, attempt, api=api, source_bytes=source_bytes,
        metadata=metadata, config=config, modules=modules, complete=completed, parser=parser)
    reviews_module = reviews_module or maintained(modules[0])
    fresh = reviews_module.observe(collector.reader(api, reviews_module), profile['pull_request'],
                                   config['execution']['repository_id'])
    require(execution.same(fresh, result['decision']), 'Current complete review inputs changed after signature verification')
    return result
