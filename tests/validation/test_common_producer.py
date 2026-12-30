"""Represented common families retain manual policy and authenticated source bounds."""
import copy
import hashlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from scripts.inventory.repositories import ROOT
from scripts.standards.source import git as source_git
from scripts.validation.github.common import cli, collector, completion, contracts, verification, workflow, identity
from tests.validation.fixtures import modules
from tests.validation.test_producer_execution import ProducerFixture


class CommonProducerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProducerFixture(); self.family = modules()[2].population

    def collect(self):
        with patch.object(collector.source_inputs, 'observe', return_value={'Makefile': 'a' * 64}) as observe:
            result = collector.collect(self.fixture, self.fixture.environment, self.fixture.config,
                                       event=self.fixture.event, population=self.family)
        self.assertEqual(observe.call_args.kwargs, {'authentication': 'native-job-token-public-read'})
        return result

    def origin(self, body, value):
        return {'status': 'verified', 'closure': {'status': 'verified'},
            'subject_sha256': hashlib.sha256(body).hexdigest(), 'repository_id': 1223469411, 'owner_id': 222414480,
            'execution': {'run_id': 9, 'attempt': 1, 'native_head_sha': self.fixture.frame['run']['head_sha']},
            'context_source': {'revision': self.fixture.environment['GITHUB_SHA']},
            'tested_source': {**value['native']['tested_source'], 'relationship': 'accepted-executed-root-checkout-contract'},
            'signer': {key: value['signer'][key] for key in ('job_id', 'check_run_url')}}

    def test_complete_pr_source_and_final_signer_are_validation_only(self):
        value = self.collect(); body = json.dumps(value).encode()
        result = completion.completed(body, self.fixture.completed(), self.origin(body, value),
                                      self.fixture.config, population=self.family)
        self.assertEqual(len(result['native_owners']), 4); self.assertTrue(result['merge_policy_qualified'])
        self.assertFalse(result['writer_grants']); self.assertEqual(result['scope'], 'production-qualification-only')

    def test_manual_policy_is_explicit_actual_skip_and_never_merge_qualification(self):
        self.fixture = ProducerFixture(event='workflow_dispatch')
        value = self.collect(); self.assertEqual(value['inapplicable'][0]['owner'], 'policy / github')
        body = json.dumps(value).encode()
        result = completion.completed(body, self.fixture.completed(), self.origin(body, value),
                                      self.fixture.config, population=self.family)
        self.assertFalse(result['merge_policy_qualified'])
        self.fixture.frame['checks']['check_runs'][0]['app']['id'] = 1
        with self.assertRaises(ValueError): self.collect()

    def test_missing_failed_extra_or_skipped_pr_policy_cannot_be_ignored(self):
        for mutation in ('missing', 'failed', 'skipped', 'extra'):
            self.fixture = ProducerFixture()
            if mutation == 'missing': self.fixture.frame['jobs']['jobs'].pop(0)
            elif mutation == 'extra': self.fixture.frame['jobs']['jobs'].append(copy.deepcopy(self.fixture.frame['jobs']['jobs'][0]))
            else: self.fixture.frame['jobs']['jobs'][0]['conclusion'] = mutation
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): self.collect()

    def test_incomplete_origin_closure_wrong_namespace_or_final_signer_refuses(self):
        value = self.collect(); body = json.dumps(value).encode(); original = self.origin(body, value)
        for field in ('closure', 'repository_id', 'subject_sha256', 'signer'):
            origin = copy.deepcopy(original)
            origin[field] = {'status': 'unavailable'} if field == 'closure' else 1
            with self.subTest(field=field), self.assertRaises((ValueError, AttributeError)):
                completion.completed(body, self.fixture.completed(), origin, self.fixture.config, population=self.family)

    def test_authentication_has_no_implicit_anonymous_fallback(self):
        with patch.object(collector.source_inputs, 'observe', side_effect=TypeError('old API')) as observe:
            with self.assertRaises(TypeError):
                collector.collect(self.fixture, self.fixture.environment, self.fixture.config,
                                  event=self.fixture.event, population=self.family)
            self.assertEqual(observe.call_count, 1)

    def test_source_bound_standard_transition_and_mixed_inputs(self):
        from scripts.validation.github.contracts import SCOPE_TRANSITIONS
        baseline, accepted, refreshed = SCOPE_TRANSITIONS
        config = contracts.signer_configuration(baseline['standard'], mode='production-qualification-only')
        for row in (baseline, accepted, refreshed):
            self.assertEqual(contracts.signer_configuration(
                row['standard'], mode='production-qualification-only')['standard'], row['standard'])
        with self.assertRaises(ValueError):
            contracts.signer_configuration('0' * 40, mode='production-qualification-only')
        def inputs(row):
            return {'.github/standards/bijux-std.sha': row['standard_pin_sha256'],
                    'inventory/repositories.json': row['inventory_sha256']}
        for row in (baseline, accepted, refreshed):
            with self.subTest(standard=row['standard']):
                with patch.object(collector.source_inputs, 'observe', return_value=inputs(row)):
                    value = collector.collect(self.fixture, self.fixture.environment, config,
                                              event=self.fixture.event, population=self.family)
                self.assertEqual(value['native']['standard'], row['standard'])
                body = json.dumps(value).encode()
                selected = contracts.configuration(row['standard'], mode='production-qualification-only')
                result = completion.completed(body, self.fixture.completed(), self.origin(body, value),
                                              selected, population=self.family)
                self.assertTrue(result['merge_policy_qualified'])
        for data in ({**inputs(baseline), 'inventory/repositories.json': accepted['inventory_sha256']},
                     {**inputs(accepted), '.github/standards/bijux-std.sha': baseline['standard_pin_sha256']},
                     {**inputs(refreshed), 'inventory/repositories.json': baseline['inventory_sha256']},
                     {**inputs(accepted), 'inventory/repositories.json': '0' * 64},
                     {'inventory/repositories.json': accepted['inventory_sha256']}):
            with self.subTest(inputs=data), patch.object(collector.source_inputs, 'observe', return_value=data):
                with self.assertRaises(ValueError):
                    collector.collect(self.fixture, self.fixture.environment, config,
                                      event=self.fixture.event, population=self.family)
        tampered = copy.deepcopy(config)
        tampered['standard_transitions'][1]['standard'] = baseline['standard']
        with self.assertRaises(ValueError): contracts.validate(tampered)

    def test_real_skipped_job_identity_is_exact_and_keeps_original_failed_family_failed(self):
        path = ROOT / 'tests/validation/common/observations/skipped-policy.json'
        observed = json.loads(path.read_bytes())
        self.assertEqual(observed['source_run_id'], 52191666643)
        self.assertEqual(observed['policy_job']['name'], identity.SKIPPED_POLICY_NAME)
        self.assertEqual(observed['policy_job']['conclusion'], 'skipped')
        self.assertEqual(observed['original_family_conclusion'], 'failure')
        self.assertEqual(contracts.configuration('c' * 40, mode='production-qualification-only')['policy_identity'], identity.binding())
        self.assertNotEqual(identity.SKIPPED_POLICY_NAME, identity.PROJECTED_POLICY_NAME)

    def test_changed_skipped_expression_prefix_duplicate_and_pr_skip_refuse(self):
        for mutation in ('expression', 'prefix', 'literal', 'check-only', 'duplicate', 'event'):
            self.fixture = ProducerFixture(event='workflow_dispatch')
            job = next(row for row in self.fixture.frame['jobs']['jobs'] if row['name'] == identity.SKIPPED_POLICY_NAME)
            check = next(row for row in self.fixture.frame['checks']['check_runs'] if row['url'] == job['check_run_url'])
            if mutation == 'expression': job['name'] = check['name'] = identity.SKIPPED_POLICY_NAME.replace(' == ', ' != ', 1)
            elif mutation == 'prefix': job['name'] = check['name'] = 'unverified dependency / policy / github'
            elif mutation == 'literal': job['name'] = check['name'] = 'policy / github'
            elif mutation == 'check-only': check['name'] = 'policy / github'
            elif mutation == 'duplicate':
                self.fixture.frame['jobs']['jobs'].append(copy.deepcopy(job)); self.fixture.frame['jobs']['total_count'] += 1
            else: self.fixture.frame['run']['event'] = 'pull_request'
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                collector.observe_population(self.fixture.frame, self.family)

    def test_manual_name_binding_is_closed_and_not_interpolated_by_workflow_env(self):
        config = contracts.configuration('c' * 40, mode='production-qualification-only')
        config['policy_identity']['skipped_name_sha256'] = '0' * 64
        with self.assertRaises(ValueError): contracts.validate(config)
        with self.assertRaises(ValueError): identity.require_projection(identity.SKIPPED_POLICY_NAME)
        rendered = workflow.render('a' * 40)
        self.assertNotIn('${{', rendered['jobs']['standard']['env']['BIJUX_PRODUCER_CONFIG'])

    def test_isolated_completion_never_claims_actual_production_merge_policy(self):
        self.fixture = ProducerFixture(mode='isolated-qualification-only')
        value = self.collect(); body = json.dumps(value).encode(); origin = self.origin(body, value)
        origin['repository_id'] = 1513781654
        result = completion.completed(body, self.fixture.completed(), origin, self.fixture.config, population=self.family)
        self.assertFalse(result['merge_policy_qualified']); self.assertFalse(result['writer_grants'])

    def test_real_rendered_root_retains_explicit_contexts_namespace_and_inapplicable_policy(self):
        for mode in ('production-qualification-only', 'isolated-qualification-only'):
            value = workflow.render('a' * 40, mode=mode,
                                    tested_revision='d' * 40 if mode.startswith('isolated') else None)
            self.assertEqual(set(value['jobs']), {'standard', 'policy', 'report', 'origin'})
            self.assertEqual(value['jobs']['policy']['name'], identity.PROJECTED_POLICY_NAME)
            self.assertIn("dependabot[bot]", value['jobs']['policy']['if'])
            self.assertIn('automation/dependency-lock-refresh', value['jobs']['policy']['if'])
            self.assertIn("github.event_name == 'pull_request'", value['jobs']['policy']['if'])
            self.assertIn('policy.result', value['jobs']['origin']['if'])
            self.assertIn('skipped', value['jobs']['origin']['if'])
            self.assertEqual(value['jobs']['origin']['uses'].split('@')[1], 'a' * 40)
            checkout = value['jobs']['standard']['steps'][0]['with']
            self.assertEqual(checkout['repository'], 'bijux/bijux-iac'); self.assertFalse(checkout['persist-credentials'])
            self.assertEqual(value['jobs']['report']['steps'][0]['with'], checkout)
            closure = importlib.import_module(modules()[1].__package__ + '.closure')
            revision = 'd' * 40 if mode.startswith('isolated') else 'b' * 40
            source = {'repository': 'bijux/bijux-iac', 'repository_id': 1223469411,
                      'owner_id': 222414480, 'revision': revision}
            checked = closure.checkout_contract(value, source, context_repository='bijux/bijux-iac',
                                                context_revision=revision)
            self.assertEqual(checked['checkout_owners'], ['policy', 'report', 'standard'])
            missing = copy.deepcopy(value); missing['jobs']['report']['steps'].pop(0)
            with self.assertRaisesRegex(ValueError, 'explicit accepted checkout'):
                closure.checkout_contract(missing, source, context_repository='bijux/bijux-iac',
                                          context_revision=revision)
            self.assertEqual(value['jobs']['standard']['env']['BIJUX_REPOSITORY_PATH_BIJUX_IAC'],
                             '${{ github.workspace }}/tested-source')


class CommonVerificationEntryTests(unittest.TestCase):
    collect = CommonProducerTests.collect
    origin = CommonProducerTests.origin

    def setUp(self):
        CommonProducerTests.setUp(self)
        value = self.collect(); self.sidecar = b'{"accepted-contract.json":"' + b'a' * 64 + b'"}\n'
        value['source_inputs'] = json.loads(self.sidecar)
        value['source_inputs_sha256'] = hashlib.sha256(self.sidecar).hexdigest()
        self.body = json.dumps(value).encode(); self.authenticated = self.origin(self.body, value)
        self.fixture.frame = self.fixture.completed(); self.calls = []
        self.metadata = {'id': 99, 'name': 'iac-common-origin-9-1'}
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('subject.json', self.body); archive.writestr('source-inputs.json', self.sidecar)
            archive.writestr('attestation.sigstore.json', b'{"controlled":"bundle"}')
        self.archive = stream.getvalue()
        def pages(path, member):
            if member == 'workflow_runs': return {'workflow_runs': [copy.deepcopy(self.fixture.frame['run'])]}
            if member == 'artifacts': return {'artifacts': [self.metadata]}
            raise AssertionError(path)
        self.fixture.pages = pages
        self.fixture.artifact = lambda *args, **kwargs: (self.metadata, self.archive)
        directory = ROOT / 'artifacts/protected-rehearsal/producer-verification'; directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name); trust = self.root / 'trusted-root.json'; trust.write_text('{"fixture":true}')
        self.profile = {'admission': 'production-qualification-only', 'trusted_root': str(trust), 'policy': {
            'root_path': contracts.ROOT_PATH, 'repository': 'bijux/bijux-iac', 'repository_id': 1223469411,
            'owner_id': 222414480, 'signer_job_name': contracts.SIGNER, 'signer_repository': 'bijux/bijux-iac',
            'signer_path': contracts.CALLEE_PATH, 'signer_revision': 'f' * 40, 'role': 'accepted-pull-request',
            'workflow_id': 7, 'source_ref': 'refs/pull/1/merge', 'context_source_revision': 'a' * 40}}
        real = modules(); self.modules = (real[0], SimpleNamespace(verify=self.maintained), real[2], real[3], real[4])

    def maintained(self, *args, **kwargs):
        self.calls.append((args, kwargs)); expected = {key: self.fixture.frame[key] for key in ('run', 'jobs', 'checks')}
        self.assertEqual(kwargs['reobserve'](), expected); self.assertEqual(kwargs['reobserve'](), expected)
        return self.authenticated

    def observe(self, attempt=1):
        return verification.observe(self.root, self.profile, 9, attempt, api=self.fixture,
            source_bytes=lambda *args: b'independently admitted controlled source', metadata=lambda name: {},
            config=self.fixture.config, modules=self.modules)

    def test_entrypoint_invokes_maintained_signature_and_complete_final_family(self):
        value = self.observe(); self.assertEqual(value['status'], 'verified'); self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0][0][0].is_file()); self.assertFalse(value['writer_grants'])

    def test_wrong_attempt_namespace_or_callee_refuses_before_signature(self):
        with self.assertRaises(ValueError): self.observe(2)
        self.assertEqual(self.calls, [])
        for key, changed in [('repository_id', 1513781654), ('signer_path', '.github/workflows/other.yml')]:
            saved = copy.deepcopy(self.profile); self.profile['policy'][key] = changed
            with self.subTest(key=key), self.assertRaises(ValueError): self.observe()
            self.assertEqual(self.calls, []); self.profile = saved

    def test_signature_refusal_never_falls_back_to_green_jobs(self):
        def refuse(*args, **kwargs): raise ValueError('controlled maintained rejection')
        self.modules = (self.modules[0], SimpleNamespace(verify=refuse), *self.modules[2:])
        with self.assertRaises(ValueError): self.observe()

    def test_retained_proof_cannot_follow_a_broken_leaf_link_or_replace_prior_bytes(self):
        self.observe()
        subject = self.root / 'artifacts/native-producers/common/verification/9-1/subject.json'
        original = subject.read_bytes(); subject.write_bytes(b'changed retained proof')
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(subject.read_bytes(), b'changed retained proof')
        subject.unlink(); target = self.root / 'outside-proof'; subject.symlink_to(target)
        with self.assertRaises(ValueError): self.observe()
        self.assertFalse(target.exists()); subject.unlink(); subject.write_bytes(original)
        self.assertEqual(self.observe()['status'], 'verified')


class CommonWorkloadCheckoutTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / 'artifacts/protected-rehearsal/producer-workload'; directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        files = {'.gitignore': 'artifacts/\n', '.github/standards/bijux-std.sha': '8f0e4a8a49d89c2a5b2130e2d9965a412cd33528\n',
            'Makefile': 'bijux-std-checks:\n\t@mkdir -p artifacts\n\t@test -z "$$BIJUX_NATIVE_READ_TOKEN"\n\t@test "$(BIJUX_STD_REF)" = "8f0e4a8a49d89c2a5b2130e2d9965a412cd33528"\n\t@env > artifacts/actual-make.env\n\t@printf passed > artifacts/actual-make\n',
            '.bijux/shared/bijux-checks/scripts/validate-shared-contracts.sh':
                'set -eu\ntest -z "${BIJUX_NATIVE_READ_TOKEN:-}"\ntest "$BIJUX_REPOSITORY_PATH_BIJUX_IAC" = "$PWD"\nenv > artifacts/actual-shared.env\nprintf passed > artifacts/actual-shared\n'}
        for name, body in files.items():
            target = self.root / name; target.parent.mkdir(parents=True, exist_ok=True); target.write_text(body)
        def git(*args):
            return source_git(self.root, *args)
        git('init', '--quiet'); git('add', *files)
        git('-c', 'user.name=bijux', '-c', 'user.email=bijux@example.invalid', 'commit', '--quiet', '-m', 'test fixture')
        self.fixture = ProducerFixture()
        self.fixture.frame['jobs']['jobs'][1].update(status='in_progress', conclusion=None, completed_at=None)
        self.fixture.frame['checks']['check_runs'][1].update(status='in_progress', conclusion=None)
        self.environment = {**self.fixture.environment, 'GITHUB_JOB': 'standard',
            'GITHUB_SHA': git('rev-parse', 'HEAD'),
            'BIJUX_TESTED_SOURCE_REVISION': git('rev-parse', 'HEAD'),
            'BIJUX_REPOSITORY_PATH_BIJUX_IAC': str(self.root),
            'BIJUX_PRODUCER_CONFIG': json.dumps(self.fixture.config)}
        self.acquisitions = []

    def execute(self):
        import contextlib
        native = SimpleNamespace(NativeAPI=lambda *args: self.fixture)
        real = modules()
        def acquire(root):
            self.acquisitions.append(root); return (*real[:4], native)
        record = {'tools': {'python': {'executable': sys.executable}, 'ruby': {
            'executable': '/usr/bin/ruby', 'environment': {'RUBYLIB': str(self.root / 'artifacts/approved-ruby'),
            'LD_LIBRARY_PATH': str(self.root / 'artifacts/approved-libraries'), 'RUBYOPT': '--disable-gems'}}}}
        with contextlib.chdir(self.root), patch.object(cli, 'ROOT', self.root), \
             patch.object(cli, 'load_ci', side_effect=acquire), \
             patch.object(cli.runtime, 'neutral_runtime', return_value=record), \
             patch.object(cli.execution, 'event_document', return_value=self.fixture.event):
            return cli.run('standard', self.environment)

    def test_real_make_and_shell_use_the_exact_physical_checkout_selector(self):
        self.assertEqual(self.execute()['status'], 'passed')
        self.assertEqual((self.root / 'artifacts/actual-make').read_text(), 'passed')
        self.assertEqual((self.root / 'artifacts/actual-shared').read_text(), 'passed')

    def test_explicit_gitlab_identity_refuses_the_native_workload(self):
        self.environment['GITLAB_CI'] = 'true'
        with self.assertRaisesRegex(ValueError, 'Actual native execution'):
            self.execute()
        self.assertFalse((self.root / 'artifacts/actual-make').exists())
        self.assertFalse((self.root / 'artifacts/actual-shared').exists())

    def test_wrong_checkout_selector_refuses_before_workload_or_acquisition(self):
        self.environment['BIJUX_REPOSITORY_PATH_BIJUX_IAC'] = str(self.root.parent)
        with self.assertRaises(ValueError): self.execute()
        self.assertEqual(self.acquisitions, [])
        self.assertFalse((self.root / 'artifacts/actual-make').exists())

    def test_changed_physical_source_refuses_before_workload_or_acquisition(self):
        (self.root / 'Makefile').write_text('altered source\n')
        with self.assertRaises(ValueError): self.execute()
        self.assertEqual(self.acquisitions, [])
        self.assertFalse((self.root / 'artifacts/actual-make').exists())

    def test_workloads_do_not_receive_parent_identity_tokens_or_execution_controls(self):
        excluded = ('BIJUX_NATIVE_READ_TOKEN', 'GITHUB_TOKEN', 'GH_TOKEN', 'ACTIONS_RUNTIME_TOKEN',
                    'GITHUB_ENV', 'GITHUB_OUTPUT', 'GITHUB_REPOSITORY', 'GITHUB_ACTIONS',
                    'ACTIONS_ID_TOKEN_REQUEST_TOKEN', 'SSH_AUTH_SOCK', 'AWS_SECRET_ACCESS_KEY',
                    'GIT_DIR', 'GIT_CONFIG_COUNT', 'PYTHONPATH', 'BASH_ENV', 'MAKEFLAGS',
                    'HTTP_PROXY', 'BIJUX_PRODUCER_CONFIG')
        for key in excluded:
            if key not in self.fixture.environment and key != 'BIJUX_PRODUCER_CONFIG':
                self.environment[key] = 'controlled-parent-only-identity'
        self.assertEqual(self.execute()['status'], 'passed')
        for member in ('actual-make.env', 'actual-shared.env'):
            child = dict(line.split('=', 1) for line in (self.root / 'artifacts' / member).read_text().splitlines())
            self.assertTrue(all(key not in child for key in excluded if key != 'MAKEFLAGS'))
            self.assertNotIn('controlled-parent-only-identity', child.values())
            self.assertTrue(Path(child['HOME']).is_relative_to(self.root / 'artifacts'))
            self.assertTrue(Path(child['TMPDIR']).is_relative_to(self.root / 'artifacts'))
            self.assertEqual(child['RUBYLIB'], str(self.root / 'artifacts/approved-ruby'))
            self.assertEqual(child['RUBYOPT'], '--disable-gems')
