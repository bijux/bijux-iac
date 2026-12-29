"""Authenticate the requested candidate before issuing a package publication claim."""
from __future__ import annotations

import copy
import hashlib

from scripts.io.source import source_bytes as physical_bytes
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.images import source
from scripts.publication.images.request import canonical
from scripts.standards.source import clean_checkout, git

_VERIFIED = object()
EVIDENCE_FILES = {'candidate.json', 'context.tar', 'graph.json', 'qualification.json',
                  'source_version.json', 'sbom.json', 'provenance.json'}
ORIGIN_FILES = {'candidate.json', 'candidate.sigstore.json', 'source-inputs.json'}


def census(capability, root, subject):
    clean_checkout(root, subject['source_revision'])
    return capability.census.observe(root, subject['repository'], subject['source_revision'],
        git=lambda root, *args: git(root, *args, binary=True),
        capture=lambda path: (physical_bytes(path), None))['files']


def prepare(image, *, capability, api, binary, source_root, sources, parser, modules,
            processes, trusted_root, output):
    """The accepted API owns evidence interpretation and maintained origin checks."""
    subject = image.subject(contract=capability.contracts)
    require(subject['operation'] in {'bootstrap', 'promote'}, 'A signed candidate is required for digest bootstrap or promotion')
    source.current(api, subject['repository'], subject['source_revision'])
    require(git(source_root, 'remote', 'get-url', 'origin') in {
        'https://github.com/' + subject['repository'], 'https://github.com/' + subject['repository'] + '.git'},
        'Candidate supporting census must use its exact ordinary official source checkout')
    path = capability.contracts.profile(subject['repository'])['workflow']
    workflow_id = source.workflow(api, path)
    run_id, attempt = subject['candidate_run'], subject['candidate_attempt']
    frame = source.frame(api, subject['repository'], subject['source_revision'], run_id, attempt,
                         path, workflow_id, {'workflow_dispatch'}, image_candidate=True)
    output = claim_reads.fresh_directory(output)
    rows = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
    name = capability.contracts.artifact_names(run_id, attempt)['evidence']
    origin_name = 'foundation-image-origin-' + str(run_id) + '-' + str(attempt)
    selected = {}
    for owned_name in (name, origin_name):
        matches = [row for row in rows if row.get('name') == owned_name]
        require(len(matches) == 1, 'Exact candidate evidence or origin artifact is missing or ambiguous')
        selected[owned_name] = matches[0]
    files = binary.read(selected[name], frame['run'], name, names=EVIDENCE_FILES, output=output / 'evidence')
    _, raw = api.artifact(selected[origin_name]['id'], run=frame['run'], name=origin_name,
                          observed_metadata=selected[origin_name])
    archive = modules[3].archive_members(raw, allowed_members=ORIGIN_FILES, reserve=api.reserve_expansion)
    origin_dir = claim_reads.fresh_directory(output / 'origin'); paths = {}
    for name, body in archive['files'].items():
        path_name = origin_dir / name
        with path_name.open('xb') as stream: stream.write(body)
        paths[name] = path_name
    expected_inputs = census(capability, source_root, subject)
    graph, closure_sources = claim_reads.source_closure(api, parser, repository=subject['repository'],
        revision=subject['source_revision'], path=path)
    root_body = sources(subject['repository'], subject['source_revision'], path)
    require(root_body == physical_bytes(source_root / path),
            'Candidate workflow bytes differ from independently installed accepted source')
    digest = hashlib.sha256(root_body).hexdigest()
    policy = {'repository': subject['repository'], 'repository_id': subject['repository_id'],
        'owner_id': subject['owner_id'], 'workflow_id': workflow_id, 'root_path': path, 'root_sha256': digest,
        'role': 'existing-main', 'source_ref': 'refs/heads/main', 'context_source_revision': subject['source_revision'],
        'accepted_policy_revision': subject['source_revision'], 'signer_mode': 'inline-root',
        'signer_repository': subject['repository'], 'signer_repository_id': subject['repository_id'],
        'signer_owner_id': subject['owner_id'], 'signer_path': path, 'signer_revision': subject['source_revision'],
        'signer_sha256': digest, 'signer_job_name': 'image / candidate origin',
        'trusted_root_sha256': capability.trust.ROOT_SHA256, 'closure': graph,
        'tested_source': {'repository': subject['repository'], 'repository_id': subject['repository_id'],
                         'owner_id': subject['owner_id'], 'revision': subject['source_revision']}}
    def fresh():
        source.current(api, subject['repository'], subject['source_revision'])
        require(source.workflow(api, path) == workflow_id, 'Candidate owning workflow changed')
        require(census(capability, source_root, subject) == expected_inputs,
                'Candidate supporting accepted-source bytes changed')
        require(api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts'] == rows,
                'Complete candidate artifact population changed')
        return source.frame(api, subject['repository'], subject['source_revision'], run_id, attempt,
                             path, workflow_id, {'workflow_dispatch'}, image_candidate=True)
    result = capability.verification.candidate(subject, policy=policy, native=frame,
        evidence_files=files, origin_paths=paths, expected_source_inputs=expected_inputs,
        verify_origin=lambda *args, **kwargs: processes.maintained(modules[1], *args, **kwargs),
        source_bytes=closure_sources, metadata=api.metadata, trusted_root=trusted_root, reobserve=fresh, parser=parser)
    require(result.get('status') == 'verified-candidate' and result.get('publication_authorization') is False
            and result.get('request_sha256') == image.identity(contract=capability.contracts)['sha256'],
            'Owning maintained candidate verification did not bind this exact typed request')
    require(fresh() == frame, 'Candidate current native frame changed after origin verification')
    with (output / 'verified-candidate.json').open('xb') as stream: stream.write(canonical(result) + b'\n')
    return VerifiedCandidate(result, subject, fresh, frame, token=_VERIFIED)


class VerifiedCandidate:
    """Retain immutable signature verification with mandatory fresh dispatch facts."""
    def __init__(self, result, subject, fresh, frame, *, token):
        require(token is _VERIFIED, 'Saved candidate reports cannot construct live admission')
        self.result = copy.deepcopy(result); self.subject = copy.deepcopy(subject)
        self._fresh = fresh; self._frame = copy.deepcopy(frame)

    def summary(self):
        return {'status': 'verified-candidate', 'repository': self.subject['repository'],
            'commit': self.subject['source_revision'], 'run_id': self.subject['candidate_run'],
            'attempt': self.subject['candidate_attempt'],
            'workflow_id': self._frame['run']['workflow_id'], 'root_path': self._frame['run']['path'],
            'candidate_evidence_sha256': self.subject['candidate_evidence_sha256'],
            'proof_sha256': hashlib.sha256(canonical(self.result)).hexdigest()}

    def fresh(self):
        require(self._fresh() == self._frame, 'Candidate current source, highest attempt or physical frame changed')
        return self.summary()
