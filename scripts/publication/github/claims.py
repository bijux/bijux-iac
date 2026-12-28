"""Verify a live source-owned controller claim before image copy or receipt use."""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import selectors
import sys
import time
from urllib.request import ProxyHandler, build_opener

from scripts.governance.transition.qualification.process import Processes
from scripts.governance.transition.providers import InvocationBudget
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json
from scripts.io.source import source_bytes
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.images import claims as contract_claims, publisher, verification
from scripts.publication.images.request import ImageRequest, canonical
from scripts.standards import ci, images
from scripts.standards.runtime import PublicRedirect
from scripts.standards.source import clean_checkout, git

_SESSION = object()


def invocation(request, *, run_id, attempt, purpose, environment):
    require(purpose in {'copy', 'release-receipt'} and all(contract_claims.positive(value) for value in (run_id, attempt)),
            'Exact native claim-use stage, run and attempt required')
    expected = {'GITHUB_REPOSITORY': request['repository'], 'GITHUB_REPOSITORY_ID': str(request['repository_id']),
        'GITHUB_REPOSITORY_OWNER_ID': str(request['owner_id']), 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_SHA': request['source_revision'],
        'GITHUB_RUN_ID': str(run_id), 'GITHUB_RUN_ATTEMPT': str(attempt),
        'GITHUB_JOB': 'promote' if purpose == 'copy' else 'release_origin'}
    require(all(environment.get(key) == value for key, value in expected.items())
            and not any(environment.get(key) for key in ('GITLAB_CI', 'CI_JOB_TOKEN', 'GITLAB_TOKEN')),
            'Claim purpose cannot borrow another target repository, source, attempt or execution stage')


def current_controller(api, revision):
    head = api.request('/commits/main')
    require(head.get('sha') == revision and isinstance(head.get('parents'), list) and len(head['parents']) == 2
            and api.request('/branches/main').get('protected') is True,
            'Installed controller revision is not the current protected accepted normal merge')


def current_target(api, subject, *, contract, run_id, attempt, purpose, frame=None):
    require(api.request('/commits/main').get('sha') == subject['source_revision']
            and api.request('/branches/main').get('protected') is True,
            'Claim target source is no longer its current protected accepted main')
    frame = api.snapshot(run_id) if frame is None else frame
    workflow = api.request('/actions/workflows/release-foundation-image.yml')
    require(workflow.get('id') == frame['run'].get('workflow_id')
            and workflow.get('path') == '.github/workflows/release-foundation-image.yml'
            and workflow.get('state') == 'active', 'Current source-owned publisher numeric workflow differs')
    return publisher.observe(frame, subject, contract=contract, run_id=run_id, attempt=attempt, purpose=purpose)


def await_claim(api, name, revision, budget, *, pause=time.sleep):
    """Wait only for one exact claim and its successful controller, never retry writes."""
    for _ in range(48):
        rows = claim_reads.claim_artifacts(api, name)
        require(len(rows) <= 1, 'Exact controller claim artifact is ambiguous')
        if rows:
            owner = rows[0].get('workflow_run', {})
            require(contract_claims.positive(owner.get('id')) and owner.get('repository_id') == 1223469411
                    and owner.get('head_sha') == revision, 'Pending claim belongs to another source or owner')
            run = api.request('/actions/runs/' + str(owner['id']))
            require(run.get('id') == owner['id'] and contract_claims.positive(run.get('run_attempt'))
                    and run.get('head_sha') == revision and run.get('head_branch') == 'main'
                    and run.get('event') == 'workflow_dispatch'
                    and run.get('path') == contract_claims.CONTROLLER['workflow']
                    and run.get('repository', {}).get('id') == 1223469411
                    and run.get('actor', {}).get('id') == 222414480
                    and run.get('triggering_actor', {}).get('id') == 222414480,
                    'Pending claim controller native identity changed')
            if run.get('status') == 'completed':
                require(run.get('conclusion') == 'success', 'Claim controller did not complete successfully')
                return rows
            require(run.get('status') in {'queued', 'in_progress', 'waiting', 'pending', 'requested'}
                    and run.get('conclusion') is None, 'Claim controller is terminal or contradictory')
        remaining = budget.seconds - (budget.clock() - budget.started)
        require(remaining > 3, 'Shared deadline exhausted while awaiting exact controller claim')
        pause(3)
    raise ValueError('Exact successful controller claim did not become available within its bounded wait')


def inline_policy(root, revision, frame, graph, trusted_root_sha256):
    path = contract_claims.CONTROLLER['workflow']; body = source_bytes(Path(root) / path)
    digest = hashlib.sha256(body).hexdigest()
    roots = [row for row in graph['nodes'] if row.get('kind') == 'root']
    require(len(roots) == 1 and roots[0] == {'kind': 'root', **{
        'repository': contract_claims.CONTROLLER['repository'], 'revision': revision, 'path': path, 'sha256': digest}},
        'Native controller graph differs from independently installed ordinary source bytes')
    return {'repository': contract_claims.CONTROLLER['repository'],
        'repository_id': contract_claims.CONTROLLER['repository_id'], 'owner_id': contract_claims.CONTROLLER['owner_id'],
        'workflow_id': frame['run']['workflow_id'], 'root_path': path, 'root_sha256': digest,
        'role': 'existing-main', 'source_ref': 'refs/heads/main', 'context_source_revision': revision,
        'accepted_policy_revision': revision, 'signer_mode': 'inline-root',
        'signer_repository': contract_claims.CONTROLLER['repository'],
        'signer_repository_id': contract_claims.CONTROLLER['repository_id'],
        'signer_owner_id': contract_claims.CONTROLLER['owner_id'], 'signer_path': path,
        'signer_revision': revision, 'signer_sha256': digest, 'signer_job_name': 'publication / control',
        'tested_source': {'repository': contract_claims.CONTROLLER['repository'],
            'repository_id': contract_claims.CONTROLLER['repository_id'], 'owner_id': contract_claims.CONTROLLER['owner_id'],
            'revision': revision}, 'trusted_root_sha256': trusted_root_sha256, 'closure': graph}


def verify(request, *, controller_revision, publisher_run_id, publisher_attempt, token,
           standard_source, artifacts_root, gh_path, trusted_root, parser=None, purpose='copy', _session=False):
    """Consume maintained proof using fixed installed source, never saved admission.

    The producing workflow supplies only its explicit read token and native
    identity. No candidate, claim or environment field selects the controller
    repository, public trust roots, executable verifier or owning shared API.
    """
    budget = InvocationBudget()
    contract_claims.revision(controller_revision)
    root = clean_checkout(ROOT, controller_revision)
    require(git(root, 'remote', 'get-url', 'origin') in {
        'https://github.com/bijux/bijux-iac', 'https://github.com/bijux/bijux-iac.git'},
        'Claim consumer must execute exact installed official IaC source')
    checkout, api = images.load_api(root, checkout=standard_source)
    identity = api.contracts.request_identity(request)
    image = ImageRequest.bind(identity['repository'], identity['inputs'], contract=api.contracts)
    subject = image.subject(contract=api.contracts)
    require(subject['operation'] == 'promote', 'Only explicit promotion has an issued controller claim')
    invocation(subject, run_id=publisher_run_id, attempt=publisher_attempt, purpose=purpose, environment=os.environ)
    expected_inputs = claim_reads.accepted_inputs(root, controller_revision)
    output = claim_reads.fresh_directory(artifacts_root)
    broker = claim_reads.Broker(root, gh=gh_path, token=token, home=output / 'read-home', budget=budget)
    modules = ci.load_ci(root, checkout=checkout)
    _, attestation, family, artifacts, native = modules
    closure = importlib.import_module(attestation.__package__ + '.closure')
    processes = Processes(broker)
    if parser is None:
        bootstrap = importlib.import_module(attestation.__package__.removesuffix('.provenance') + '.runtime.bootstrap')
        parser = claim_reads.StructuralParser(bootstrap, processes)
    controller_api = claim_reads.Reader(contract_claims.CONTROLLER['repository'],
        broker=broker, native_class=native.NativeAPI, closure=closure)
    target_api = claim_reads.Reader(subject['repository'], broker=broker, native_class=native.NativeAPI, closure=closure)
    expected_publisher = current_target(target_api, subject, contract=api.contracts,
        run_id=publisher_run_id, attempt=publisher_attempt, purpose=purpose)
    current_controller(controller_api, controller_revision)
    name = contract_claims.artifact_name(image, contract=api.contracts)
    listing = await_claim(controller_api, name, controller_revision, broker.execute)
    meta = listing[0]; owner = meta.get('workflow_run', {})
    require(contract_claims.positive(owner.get('id')) and owner.get('repository_id') == 1223469411
            and owner.get('head_sha') == controller_revision, 'Claim artifact owner differs from installed controller source')
    frame = controller_api.snapshot(owner['id'])
    workflow = controller_api.request('/actions/workflows/publication-control.yml')
    require(workflow.get('id') == frame['run'].get('workflow_id')
            and workflow.get('path') == contract_claims.CONTROLLER['workflow'] and workflow.get('state') == 'active',
            'Claim controller root numeric workflow identity changed or is inactive')
    _, raw = controller_api.artifact(meta['id'], run=frame['run'], name=name, observed_metadata=meta)
    members = artifacts.archive_members(raw, allowed_members=set(verification.FILES), reserve=controller_api.reserve_expansion)
    paths = {}
    for member, body in members['files'].items():
        path = output / member
        with path.open('xb') as stream: stream.write(body)
        paths[member] = path
    (output / 'claim-artifact-metadata.json').write_bytes(canonical(meta) + b'\n')
    graph, sources = claim_reads.source_closure(controller_api, parser,
        repository=contract_claims.CONTROLLER['repository'], revision=controller_revision,
        path=contract_claims.CONTROLLER['workflow'])
    trust = Path(trusted_root).absolute()
    require(hashlib.sha256(source_bytes(trust)).hexdigest() == api.trust.ROOT_SHA256,
            'Claim verifier trust roots differ from the accepted owning public roots')
    policy = inline_policy(root, controller_revision, frame, graph, api.trust.ROOT_SHA256)
    def reobserve():
        current_controller(controller_api, controller_revision)
        require(current_target(target_api, subject, contract=api.contracts, run_id=publisher_run_id,
            attempt=publisher_attempt, purpose=purpose) == expected_publisher,
            'Actual current target claim-use stage changed during verification')
        require(claim_reads.claim_artifacts(controller_api, name) == listing,
                'Complete named controller claim artifact population changed during verification')
        return controller_api.snapshot(owner['id'])
    def maintained(*arguments, **keywords):
        return processes.maintained(attestation, *arguments, **keywords)
    # The release-receipt callback is provided by the owning read-only registry
    # and retained promotion APIs. Missing capability remains an explicit hold.
    verify_promotion = None
    if purpose == 'release-receipt':
        verify_promotion = promotion_readback(api, subject, target_api, expected_publisher, output, broker,
                                             artifacts=artifacts, token=token)
    result = verification.verify(image, contract=api.contracts, policy=policy, native=frame, paths=paths,
        expected_source_inputs=expected_inputs, expected_publisher=expected_publisher, population=family.population,
        verify_origin=maintained, source_bytes=sources, metadata=controller_api.metadata, trusted_root=trust,
        reobserve=reobserve, now=lambda: int(time.time()), purpose=purpose,
        verify_promotion=verify_promotion, parser=parser)
    require(claim_reads.accepted_inputs(root, controller_revision) == expected_inputs,
            'Installed controller input bytes changed during verification')
    current_controller(controller_api, controller_revision)
    require(current_target(target_api, subject, contract=api.contracts, run_id=publisher_run_id,
        attempt=publisher_attempt, purpose=purpose) == expected_publisher,
        'Actual target source or execution changed before claim use')
    contract_claims.validate(result['claim'], image=image, contract=api.contracts,
        expected_controller=result['claim']['controller'], expected_publisher=expected_publisher,
        now=int(time.time()), purpose=purpose, verify_promotion=verify_promotion)
    broker.check_environment(); broker.check_binary('github')
    require(broker.execute.clock() - broker.execute.started < broker.execute.seconds,
            'Shared claim verification deadline exhausted')
    result['observation'] = {'controller': controller_api.observation(), 'publisher': target_api.observation(),
                             'processes': processes.calls, 'shared': broker.execute.observation()}
    (output / 'verification.json').write_bytes(canonical(result) + b'\n')
    if _session:
        def bytes_current():
            require(claim_reads.accepted_inputs(root, controller_revision) == expected_inputs
                    and hashlib.sha256(source_bytes(trust)).hexdigest() == api.trust.ROOT_SHA256,
                    'Installed claim source or trust changed within this invocation')
            for member, body in members['files'].items():
                require(source_bytes(paths[member]) == body, 'Retained verified claim bytes changed within this invocation')
            broker.check_environment(); broker.check_binary('github')
        def recheck():
            bytes_current(); current_controller(controller_api, controller_revision)
            require(target_api.request('/commits/main').get('sha') == subject['source_revision']
                    and target_api.request('/branches/main').get('protected') is True,
                    'Publisher current source changed within claim invocation')
            run = target_api.request('/actions/runs/' + str(publisher_run_id))
            workflow = target_api.request('/actions/workflows/release-foundation-image.yml')
            from scripts.publication.credentials import ACTOR_ID
            require(type(run.get('id')) is int and run['id'] == publisher_run_id
                    and type(run.get('run_attempt')) is int and run['run_attempt'] == publisher_attempt
                    and run.get('head_sha') == subject['source_revision'] and run.get('head_branch') == 'main'
                    and run.get('event') == 'workflow_dispatch' and run.get('path') == workflow.get('path')
                    == '.github/workflows/release-foundation-image.yml'
                    and run.get('workflow_id') == workflow.get('id') and workflow.get('state') == 'active'
                    and run.get('repository', {}).get('id') == subject['repository_id']
                    and all(run.get(key, {}).get('id') == ACTOR_ID for key in ('actor', 'triggering_actor'))
                    and run.get('status') == 'in_progress' and run.get('conclusion') is None,
                    'Publisher native source or highest attempt changed within claim invocation')
            observed_now = int(time.time())
            require(contract_claims.positive(observed_now) and observed_now >= result['claim']['issued_at'],
                    'Claim clock moved before its actual issue time')
            if purpose == 'copy':
                contract_claims.validate(result['claim'], image=image, contract=api.contracts,
                    expected_controller=result['claim']['controller'], expected_publisher=expected_publisher,
                    now=observed_now, purpose=purpose)
        def fresh():
            bytes_current()
            require(reobserve() == frame, 'Complete controller or publisher frame changed before protected operation')
            contract_claims.validate(result['claim'], image=image, contract=api.contracts,
                expected_controller=result['claim']['controller'], expected_publisher=expected_publisher,
                now=int(time.time()), purpose=purpose, verify_promotion=verify_promotion)
        return ClaimSession(result, recheck=recheck, fresh=fresh, budget=broker.execute, token=_SESSION)
    return result


class ClaimSession:
    """An owned read-only process retains immutable verification, not saved grants."""
    def __init__(self, value, *, recheck, fresh, budget, token):
        require(token is _SESSION, 'Saved claim verdicts cannot construct a verification session')
        self.value = copy.deepcopy(value); self.recheck = recheck; self.fresh = fresh
        self.budget = budget; self.calls = 0

    def observe(self, operation):
        require(operation in {'fresh', 'recheck'} and self.calls < 32,
                'Claim session accepts only bounded fixed read-only observations')
        require(self.budget.clock() - self.budget.started < self.budget.seconds, 'Claim session deadline exhausted')
        self.calls += 1
        (self.fresh if operation == 'fresh' else self.recheck)()
        require(self.budget.clock() - self.budget.started < self.budget.seconds, 'Claim session deadline exhausted')
        return {**copy.deepcopy(self.value), 'session_operation': operation,
            'freshness': 'native-source-current' if operation == 'fresh' else 'references-clock-current'}


def serve(session, *, input_stream, output_stream):
    """Only the parent-owned pipe selects fresh/recheck/close for this fixed request."""
    require(isinstance(session, ClaimSession), 'Live owned claim session required')
    pending = bytearray(); selector = selectors.DefaultSelector()
    try:
        selector.register(input_stream.fileno(), selectors.EVENT_READ)
        while True:
            remaining = session.budget.seconds - (session.budget.clock() - session.budget.started)
            require(remaining > 0, 'Claim session deadline exhausted while awaiting parent')
            require(selector.select(remaining), 'Claim session parent observation deadline exhausted')
            raw = os.read(input_stream.fileno(), 1024)
            if not raw: return
            pending.extend(raw)
            require(len(pending) <= 128, 'Claim session command exceeds its closed protocol bound')
            while b'\n' in pending:
                line, _, rest = pending.partition(b'\n'); pending = bytearray(rest); line = bytes(line)
                require(line in {b'fresh', b'recheck', b'close'},
                        'Claim session cannot select another request, source or provider operation')
                if line == b'close':
                    output_stream.write('{"status":"closed"}\n'); output_stream.flush(); return
                output_stream.write(canonical(session.observe(line.decode('ascii'))).decode() + '\n')
                output_stream.flush()
    finally:
        selector.close()


def promotion_readback(api, subject, target_api, publisher_identity, output, broker, *, artifacts, token):
    require(hasattr(api, 'registry_reader') and hasattr(api, 'promotion'),
            'Accepted shared source lacks live promotion receipt and registry verification; claim remains held')
    from scripts.publication.credentials import ACTOR
    run_id = publisher_identity['run_id']; attempt = publisher_identity['attempt']
    name = 'foundation-image-promotion-' + str(run_id) + '-' + str(attempt)
    retained = {}; registry = None; observations = 0
    def live(claim):
        nonlocal registry, observations
        observations += 1
        frame = target_api.snapshot(run_id)
        require(current_target(target_api, subject, contract=api.contracts, run_id=run_id,
            attempt=attempt, purpose='release-receipt', frame=frame) == publisher_identity,
            'Actual source-owned promotion/receipt stage changed before registry observation')
        rows = target_api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
        selected = [row for row in rows if row.get('name') == name]
        require(len(selected) == 1, 'Exact successful promotion artifact is missing, expired or ambiguous')
        meta = selected[0]
        if not retained:
            _, body = target_api.artifact(meta['id'], run=frame['run'], name=name, observed_metadata=meta)
            archive = artifacts.archive_members(body, allowed_members={'promotion.json'}, reserve=target_api.reserve_expansion)
            raw = archive['files']['promotion.json']
            value = strict_json(raw)
            require(canonical(value) + b'\n' == raw, 'Promotion receipt must retain canonical newline JSON bytes')
            with (output / 'promotion.json').open('xb') as stream: stream.write(raw)
            (output / 'promotion-artifact-metadata.json').write_bytes(canonical(meta) + b'\n')
            retained.update(metadata=copy.deepcopy(meta), raw=raw, value=value)
        require(meta == retained['metadata'], 'Exact promotion artifact changed during receipt verification')
        def remaining():
            value = broker.execute.seconds - (broker.execute.clock() - broker.execute.started)
            require(value > 0, 'Shared live promotion verification deadline exhausted')
            return value
        def command(argv, *, cwd, env, timeout, input_bytes=None):
            # The owning API exports only read/public_pull methods and verifies
            # approved tool bytes/lock before every call to this transport.
            result = broker.execute(argv, cwd=cwd, env=env, input=input_bytes,
                timeout=min(timeout, remaining()), capture_output=True, check=False)
            require(isinstance(result.stdout, bytes) and isinstance(result.stderr, bytes)
                    and len(result.stdout) + len(result.stderr) <= 32 * 1024 * 1024,
                    'Read-only registry command response exceeds its byte bound')
            return result.stdout, result.stderr, result.returncode
        def version(argv, **keywords):
            require(isinstance(argv, list) and len(argv) == 2 and argv[1] == 'version',
                    'Only the accepted registry executable version may use the qualifier callback')
            keywords['timeout'] = min(keywords.get('timeout', 15), remaining())
            return broker.execute(argv, **keywords)
        def fetch(url, limit):
            require(url == 'https://github.com/oras-project/oras/releases/download/v1.2.3/oras_1.2.3_linux_amd64.tar.gz'
                    and type(limit) is int and 0 < limit <= 32 * 1024 * 1024,
                    'Registry tool acquisition left the fixed approved public release')
            pieces = []; size = 0
            with build_opener(ProxyHandler({}), PublicRedirect()).open(url, timeout=min(30, remaining())) as response:
                require(response.status == 200, 'Approved public registry tool is unavailable')
                while True:
                    seconds = remaining()
                    socket = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                    if socket is not None: socket.settimeout(min(30, seconds))
                    body = getattr(response, 'read1', response.read)(min(65536, limit + 1 - size))
                    if not body: break
                    size += len(body); require(size <= limit, 'Approved registry tool response exceeds its source-owned bound')
                    pieces.append(body)
            broker.execute.bytes += size
            require(broker.execute.bytes <= broker.execute.maximum_bytes,
                    'Shared claim byte budget exhausted during registry tool acquisition')
            remaining()
            return b''.join(pieces)
        if registry is None:
            executable = api.registry_reader.install_tool(output / 'oras-supply', fetch=fetch)
            registry = api.registry_reader.open(subject, executable, output / 'registry-private',
                token=token, actor=ACTOR, run_command=command, execute=version)
        remaining()
        observed = registry.read(output / ('registry-observation-' + str(observations)))
        checked = api.promotion.verify_receipt(retained['value'], request=subject,
            expected_publisher=publisher_identity, claim_sha256=contract_claims.digest(claim), registry=observed)
        require(isinstance(checked, dict) and canonical(checked) == canonical(retained['value']),
                'Owning promotion API did not return the exact verified provider receipt')
        remaining()
        job = next(row for row in frame['jobs']['jobs'] if row['name'] == 'image / promote')
        check = next(row for row in frame['checks']['check_runs'] if row.get('url') == job['check_run_url'])
        return {'status': 'verified', 'request_sha256': api.contracts.request_sha256(subject),
            'claim_sha256': contract_claims.digest(claim), 'publisher': copy.deepcopy(publisher_identity),
            'image_digest': subject['image_digest'], 'promotion_job_id': job['id'], 'promotion_check_id': check['id'],
            'promotion_receipt_sha256': hashlib.sha256(retained['raw']).hexdigest()}
    return live


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('controller-revision', 'publisher-run', 'publisher-attempt', 'standard-source',
                 'request-json', 'artifacts', 'gh', 'trusted-root'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--purpose', choices=('copy', 'release-receipt'), required=True)
    parser.add_argument('--session', action='store_true', help='fixed-request read-only parent-pipe observation session')
    arguments = parser.parse_args(argv)
    try:
        require(all(re.fullmatch(r'[1-9][0-9]{0,19}', value)
                    for value in (arguments.publisher_run, arguments.publisher_attempt)),
                'Canonical current publisher run and attempt required')
        result = verify(strict_json(source_bytes(Path(arguments.request_json))),
            controller_revision=arguments.controller_revision, publisher_run_id=int(arguments.publisher_run),
            publisher_attempt=int(arguments.publisher_attempt), token=os.environ.get('GH_TOKEN', ''),
            standard_source=Path(arguments.standard_source), artifacts_root=Path(arguments.artifacts),
            gh_path=arguments.gh, trusted_root=arguments.trusted_root, purpose=arguments.purpose,
            _session=arguments.session)
        if arguments.session:
            require(isinstance(result, ClaimSession), 'Live maintained claim session was not established')
            print(canonical({**result.value, 'session_operation': 'initial', 'freshness': 'native-source-current'}).decode(), flush=True)
            serve(result, input_stream=sys.stdin.buffer, output_stream=sys.stdout)
            return 0
    except Exception as error:
        print(json.dumps({'status': 'unavailable', 'purpose': arguments.purpose,
                          'error_type': type(error).__name__, 'writer_grants': False}, sort_keys=True), flush=True)
        return 1
    print(canonical(result).decode())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
