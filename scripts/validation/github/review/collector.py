"""Observe complete current review inputs through the maintained review evaluator."""
from scripts.standards.source import require
from scripts.validation.github import execution
from scripts.validation.github.review.contracts import OWNERS, SIGNER, validate


def reader(api, module):
    class ObservedReview(module.API):
        def request(self, path, query=None):
            api.reserve(); previous = self.bytes
            value = super().request(path, query)
            api.reserve_expansion(self.bytes - previous)
            return value
    return ObservedReview(api.repository, api.token)


def collect(api, environment, config, *, event=None, population, reviews_module):
    validate(config)
    require(environment.get('GITHUB_JOB') == 'origin', 'Only the actual review signer may collect')
    event = execution.event_document(environment) if event is None else event
    observed, before = execution.observe(environment, api, event, config)
    expected = {**OWNERS, SIGNER: {'frontend': False, 'timeout_seconds': 300}}
    owners = population(expected, before, active_report=SIGNER)
    signer = next(row for row in owners if row['owner'] == SIGNER)
    require(signer['status'] == 'pending', 'Review signer is not its actual current running execution')
    source = reader(api, reviews_module)
    decision = reviews_module.observe(source, observed['source']['pull_request'],
                                      config['execution']['repository_id'])
    require(decision.get('status') == 'passed'
            and decision.get('head_sha') == observed['source']['head'] == before['run']['head_sha'],
            'Maintained review decision does not bind the actual current PR head')
    refreshed, after = execution.observe(environment, api, event, config)
    require(execution.same(refreshed, observed) and execution.same(after, before)
            and execution.same(population(expected, after, active_report=SIGNER), owners)
            and reviews_module.pull_projection(source.rest('/pulls/' + str(observed['source']['pull_request'])))
            == decision.get('pull_request'), 'Review inputs or execution changed during collection')
    return {'schema_version': 1, 'role': 'infrastructure-review', 'producer': 'trusted-native-collector',
            'validation': 'passed', 'report_completion': 'verified-success',
            'origin_verification': 'unavailable', 'signer_completion': 'pending',
            'native': observed, 'native_owners': [row for row in owners if row['owner'] != SIGNER],
            'signer': signer, 'decision': decision, 'application_ready': False,
            'remote_writes': False, 'writer_grants': False, 'publication_authorization': False}


if __name__ == '__main__':
    from scripts.validation.github.producers.source import signed_main
    try: signed_main('review')
    except Exception: raise SystemExit('Complete current review evidence is unavailable; no subject admitted') from None
