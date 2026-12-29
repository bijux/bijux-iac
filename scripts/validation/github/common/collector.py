"""Collect the complete read-only common family without candidate execution."""
from __future__ import annotations

import copy
from scripts.standards.source import require
from scripts.validation.github import execution, source_inputs
from scripts.validation.github.common.contracts import OWNERS, SIGNER, validate
from scripts.validation.github.common.identity import SKIPPED_POLICY_NAME


def observe_population(native, family, *, active_report=SIGNER):
    expected = {**OWNERS, SIGNER: {'frontend': False, 'timeout_seconds': 300}}
    inapplicable = []
    if native['run']['event'] == 'workflow_dispatch':
        jobs = native['jobs']['jobs']; run = native['run']
        skipped = [row for row in jobs if row.get('name') == SKIPPED_POLICY_NAME]
        require(native['jobs']['total_count'] == len(jobs) and len(skipped) == 1
                and len({row.get('id') for row in jobs}) == len(jobs)
                and len({row.get('name') for row in jobs}) == len(jobs),
                'Manual common family must retain its exact inapplicable policy row')
        job = skipped[0]
        checks = [row for row in native['checks']['check_runs'] if row.get('url') == job.get('check_run_url')]
        prefix = 'https://api.github.com/repos/' + native['repository']['full_name'] + '/check-runs/'
        require(type(job.get('id')) is int and job['id'] > 0 and job.get('run_id') == run['id']
                and job.get('run_attempt') == run['run_attempt'] and job.get('head_sha') == run['head_sha']
                and job.get('status') == 'completed' and job.get('conclusion') == 'skipped'
                and len(checks) == 1 and checks[0].get('name') == SKIPPED_POLICY_NAME
                and type(checks[0].get('id')) is int and checks[0]['id'] > 0
                and job.get('check_run_url') == prefix + str(checks[0]['id'])
                and checks[0].get('status') == 'completed' and checks[0].get('conclusion') == 'skipped'
                and checks[0].get('head_sha') == run['head_sha']
                and checks[0].get('check_suite', {}).get('id') == run['check_suite_id']
                and checks[0].get('app', {}).get('id') == 15368
                and checks[0].get('app', {}).get('slug') == 'github-actions',
                'Manual policy skip must be the actual current native job and check')
        inapplicable = [{'owner': 'policy / github', 'native_name': SKIPPED_POLICY_NAME, 'job_id': job['id'],
                         'check_run_url': job['check_run_url'], 'run_id': run['id'],
                         'attempt': run['run_attempt'], 'status': 'skipped'}]
        remaining = [row for row in jobs if row['name'] != SKIPPED_POLICY_NAME]
        native = {**native, 'jobs': {'total_count': len(remaining), 'jobs': remaining}}
        expected.pop('policy / github')
    return family(expected, native, active_report=active_report), inapplicable


def collect(api, environment, config, *, event=None, population):
    validate(config)
    require(environment.get('GITHUB_JOB') == 'origin', 'Only the actual common signer may collect')
    event = execution.event_document(environment) if event is None else event
    observed, before = execution.observe(environment, api, event, config)
    owners, inapplicable = observe_population(before, population)
    signer = next(row for row in owners if row['owner'] == SIGNER)
    require(signer['status'] == 'pending', 'Common signer is not the actual current running execution')
    inputs = source_inputs.observe(api, observed['tested_source']['revision'],
                                   authentication=config['public_read_authentication'])
    require(isinstance(inputs, dict) and inputs, 'Complete immutable tested-source inputs are unavailable')
    selected = config
    if config['schema'] == 2:
        matches = [row for row in config['standard_transitions']
                   if inputs.get('.github/standards/bijux-std.sha') == row['standard_pin_sha256']
                   and inputs.get('inventory/repositories.json') == row['inventory_sha256']]
        require(len(matches) == 1, 'Common signer requires one exact independently observed standard and inventory')
        selected = copy.deepcopy(config)
        selected['standard'] = matches[0]['standard']
    refreshed, after = execution.observe(environment, api, event, selected)
    if config['schema'] == 2:
        observed['standard'] = selected['standard']
    require(execution.same(observed, refreshed) and execution.same(before, after)
            and execution.same((owners, inapplicable), observe_population(after, population)),
            'Common source or complete physical family changed during collection')
    return {'schema_version': 1, 'role': 'infrastructure-common', 'producer': 'trusted-native-collector',
            'validation': 'passed', 'report_completion': 'verified-success',
            'origin_verification': 'unavailable', 'signer_completion': 'pending',
            'native': observed, 'native_owners': [row for row in owners if row['owner'] != SIGNER],
            'signer': signer, 'input_digests': inputs, 'inapplicable': inapplicable,
            'application_ready': False, 'remote_writes': False, 'writer_grants': False,
            'publication_authorization': False}


if __name__ == '__main__':
    from scripts.validation.github.producers.source import signed_main
    try: signed_main('common')
    except Exception: raise SystemExit('Complete common producer evidence is unavailable; no subject admitted') from None
