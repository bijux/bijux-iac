"""Approved ORAS transport; provider identity and publisher admission stay external.

A fresh private credential directory is never an upload artifact. Only authenticated
complete tag enumeration proves absence. Copy callbacks must retain the exclusive
IaC claim across image/archive writers; there is no registry compare-and-swap claim.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import time
import uuid

from . import contracts, evidence, oci, promotion, qualification
from .source import captured

MAX_OUTPUT = 32 * 1024 * 1024
MAX_TOKEN = 32768
MAX_TAGS = 65536
TIMEOUT = 180
_TOOL = None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def approved_tool():
    """Reuse the adjacent accepted archive-release verifier and its exact lock."""
    global _TOOL
    if _TOOL is None:
        path = Path(__file__).absolute().parents[1] / 'archive_release/tool.py'
        body, _ = captured(path)
        specification = importlib.util.spec_from_file_location('bijux_foundation_oras', path)
        module = importlib.util.module_from_spec(specification)
        exec(compile(body, str(path), 'exec'), module.__dict__)
        _TOOL = module
    return _TOOL


def run_bounded(argv, *, cwd, env, timeout, input_bytes=None):
    require(input_bytes is None or isinstance(input_bytes, bytes) and len(input_bytes) <= MAX_TOKEN + 1,
            'registry stdin exceeds its bounded credential channel')
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    streams = selectors.DefaultSelector();out = bytearray();err = bytearray();offset = 0;started = time.monotonic()
    for stream in (process.stdout, process.stderr):streams.register(stream, selectors.EVENT_READ)
    if process.stdin is not None:
        os.set_blocking(process.stdin.fileno(), False);streams.register(process.stdin, selectors.EVENT_WRITE)
    try:
        while streams.get_map():
            remaining = timeout - (time.monotonic() - started)
            require(remaining > 0, 'registry command exceeded its deadline')
            for key, mask in streams.select(min(remaining, 1)):
                if mask & selectors.EVENT_WRITE:
                    if offset < len(input_bytes):offset += os.write(key.fileobj.fileno(), input_bytes[offset:offset + 4096])
                    if offset == len(input_bytes):streams.unregister(key.fileobj);key.fileobj.close()
                    continue
                body = os.read(key.fileobj.fileno(), 65536)
                if not body:streams.unregister(key.fileobj);continue
                (out if key.fileobj is process.stdout else err).extend(body)
                require(len(out) + len(err) <= MAX_OUTPUT, 'registry command exceeded its output bound')
        return bytes(out), bytes(err), process.wait(timeout=max(0.001, timeout - (time.monotonic() - started)))
    except BaseException:
        try:os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:pass
        process.wait();raise
    finally:
        streams.close()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None and not stream.closed:stream.close()


class Registry:
    def __init__(self, request, executable, home, *, token=None, actor=None, run_command=None, qualify_tool=None):
        self._qualify = (lambda path: approved_tool().qualify(path)) if qualify_tool is None else qualify_tool
        require(callable(self._qualify), 'registry tool qualifier is unavailable')
        self.request = promotion.normalized_request(request)
        self.package = self.request['destination'];self.target = self.package + ':' + self.request['release_tag']
        self.executable = Path(executable).absolute();self._runner = run_bounded if run_command is None else run_command
        require(callable(self._runner), 'registry transport requires its bounded command capability')
        home = Path(home).absolute()
        require('artifacts' in home.parts and home == home.resolve() and not home.exists() and not home.is_symlink(),
                'registry credentials require a fresh private artifacts directory')
        for parent in home.parents:
            require(not parent.is_symlink() and (not parent.exists() or parent.is_dir()), 'registry credential parent is aliased')
        require((token is None) == (actor is None), 'registry credentials require both token and actor, or neither')
        if token is not None:
            require(isinstance(token, str) and 0 < len(token.encode()) <= MAX_TOKEN
                    and all(33 <= ord(char) <= 126 for char in token)
                    and isinstance(actor, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_\[\]-]{0,99}', actor),
                    'registry credential identity or private stdin is malformed')
        home.mkdir(parents=True, mode=0o700);home.chmod(0o700)
        self.home = home;self.config = home / 'registry-config.json'
        with os.fdopen(os.open(self.config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
            stream.write(b'{"auths":{}}\n')
        self._authenticated = False;self._unknown = False;self._content_attempted = False;self._version_attempted = False
        self._records = []
        if token is not None:
            try:
                _, _, status = self._command('login', ['login', '--registry-config', str(self.config), '--username', actor,
                                                      '--password-stdin', 'ghcr.io'], input_bytes=(token + '\n').encode())
                require(status == 0, 'registry login is unavailable')
                body, _ = captured(self.config);config = json.loads(body)
                credential = config.get('auths', {}).get('ghcr.io')
                require(isinstance(credential, dict) and any(isinstance(credential.get(key), str) and credential[key]
                        for key in ('auth', 'identitytoken')), 'registry login did not retain its private credential configuration')
                self._authenticated = True
            except Exception:
                raise ValueError('registry authentication is unavailable; no namespace operation was admitted') from None

    def _secure(self):
        require(self.home == self.home.resolve() and stat.S_IMODE(self.home.stat().st_mode) == 0o700,
                'registry credential directory lost its private boundary')
        oci.ordinary(self.config)
        with os.fdopen(os.open(self.config, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
            os.fchmod(stream.fileno(), 0o600)

    def _command(self, name, arguments, *, input_bytes=None, authorize=None):
        self._secure()
        tool = self._qualify(self.executable)  # Exact 1.2.3 ELF/lock/native identity before EVERY exec.
        require(tool.get('version') == '1.2.3' and tool.get('platform') == 'linux/amd64', 'unapproved registry executable')
        if authorize is not None:require(authorize() is True, 'live exclusive publisher admission was not positively verified')
        environment = {key: value for key, value in os.environ.items() if key in {'PATH', 'LANG', 'LC_ALL', 'TMPDIR'}}
        environment.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / 'config'))
        started = time.monotonic()
        try:
            result = self._runner([str(self.executable), *arguments], cwd=self.home, env=environment,
                                  timeout=TIMEOUT, input_bytes=input_bytes)
            require(isinstance(result, tuple) and len(result) == 3 and isinstance(result[0], bytes)
                    and isinstance(result[1], bytes) and type(result[2]) is int
                    and len(result[0]) + len(result[1]) <= MAX_OUTPUT, 'registry command returned an unsupported bounded result')
            # No command stdout/stderr or stdin is logged: errors may reflect credentials.
            self._records.append({'operation': name, 'exit_status': result[2], 'seconds': time.monotonic() - started,
                                  'oras': tool, 'stdout_bytes': len(result[0]), 'stderr_bytes': len(result[1])})
            return result
        except BaseException as error:
            self._records.append({'operation': name, 'exit_status': None, 'error_kind': type(error).__name__,
                                  'seconds': time.monotonic() - started, 'oras': tool})
            raise
        finally:self._secure()

    def _fresh(self, output, *, private=False):
        output = Path(output).absolute()
        require('artifacts' in output.parts and output == output.resolve() and not output.exists() and not output.is_symlink(),
                'registry observation output must be fresh physical artifacts')
        require(private or not (self.home == output or self.home in output.parents or output in self.home.parents),
                'uploadable registry output must not overlap the private credential directory')
        for parent in output.parents:
            require(not parent.is_symlink() and (not parent.exists() or parent.is_dir()), 'registry output parent is aliased')
        output.mkdir(parents=True);return output

    def _fact(self, state='unavailable', *, complete=False, digest=None, media_type=None, body=None):
        return {'schema_version': 1, 'target': self.target, 'authenticated': self._authenticated,
                'complete': complete, 'state': state, 'digest': digest, 'media_type': media_type, 'body': body}

    def _fetch(self, reference):
        target = self.home / ('manifest-' + uuid.uuid4().hex + '.json')
        _, _, status = self._command('manifest-fetch', ['manifest', 'fetch', '--registry-config', str(self.config),
                                                       '--output', str(target), reference])
        require(status == 0, 'registry manifest is unavailable')
        return captured(target)[0]

    def _graph(self, directory, digest):
        graph = oci.inspect_layout(directory, expected_repository=self.request['repository'],
            expected_source=self.request['source_revision'], expected_version=self.request['version'],
            expected_platforms=contracts.profile(self.request['repository'])['platforms'], expected_index=digest)
        require(evidence.equal({key: row['manifest_digest'] for key, row in graph['platforms'].items()},
                               self.request['platform_manifests']), 'registry image substitutes the requested platform manifests')
        return graph

    def _pull(self, output, digest):
        require(not Path(output).exists() and not any(char in str(output) for char in '@:,\n\r\0'),
                'registry OCI download destination is existing or ambiguous')
        _, _, status = self._command('copy-from-registry', ['cp', '--from-registry-config', str(self.config),
            '--to-oci-layout', self.package + '@' + digest, str(output) + ':subject'])
        require(status == 0, 'complete immutable registry image is unavailable')
        return self._graph(output, digest)

    def _read(self, output, *, private=False):
        output = self._fresh(output, private=private);fact = self._fact()
        try:
            raw, _, status = self._command('repo-tags', ['repo', 'tags', '--registry-config', str(self.config), self.package])
            require(status == 0 and len(raw) <= 8 * 1024 * 1024, 'authenticated complete registry tag catalogue is unavailable')
            tags = raw.decode('ascii').splitlines()
            require(len(tags) <= MAX_TAGS and len(set(tags)) == len(tags)
                    and all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', tag) for tag in tags),
                    'registry tag catalogue is malformed or duplicated')
            if self.request['release_tag'] not in tags:
                if self._authenticated:fact = self._fact('absent', complete=True)
            else:
                first = self._fetch(self.target);digest = 'sha256:' + evidence.sha256(first)
                fact = self._fact('present', digest=digest)
                require(digest == self.request['image_digest'], 'existing version belongs to another image or archive')
                document = oci.oci_document(first, digest)
                fact = self._fact('present', digest=digest, media_type=document.get('mediaType'), body=first.decode())
                graph = self._pull(output / 'layout', digest)
                require(self._fetch(self.target) == first, 'registry version changed during complete image observation')
                (output / 'graph.json').write_bytes(evidence.canonical(graph))
                fact['complete'] = True
        except Exception:
            pass  # Preserve unavailability or known presence; never turn a failed read into absence.
        (output / 'registry.json').write_bytes(evidence.canonical(fact))
        (output / 'commands.json').write_bytes(evidence.canonical(self._records))
        return fact

    def read(self, output):
        return self._read(output)

    def public_pull(self, output, digest):
        require(not self._authenticated, 'anonymous image verification requires a fresh credential-free Registry')
        contracts.digest(digest);require(digest == self.request['image_digest'], 'public pull must select the exact admitted candidate digest')
        output = self._fresh(output)
        graph = self._pull(output / 'layout', digest)
        result = {'schema_version': 1, 'status': 'verified', 'authenticated': False, 'complete': True,
                  'image_digest': digest, 'layout': str(output / 'layout'), 'graph': graph,
                  'producer_approval': False, 'execution_performed': False}
        (output / 'public-pull.json').write_bytes(evidence.canonical(result))
        (output / 'commands.json').write_bytes(evidence.canonical(self._records));return result

    def _local(self, directory, digest):
        contracts.digest(digest);require(digest == self.request['image_digest'], 'copy digest differs from the exact admitted request')
        directory = qualification.physical(directory)
        require(not any(char in str(directory) for char in '@:,\n\r\0'), 'local OCI copy reference is ambiguous')
        return directory, self._graph(directory, digest)

    def _descriptor(self, operation, directory, digest, graph, target, before=None):
        return {'schema_version': 1, 'operation': operation, 'request_sha256': contracts.request_sha256(self.request),
                'repository': self.request['repository'], 'source_revision': self.request['source_revision'],
                'image_digest': digest, 'release_key': {'repository_id': self.request['repository_id'],
                'destination': self.package, 'release_tag': self.request['release_tag']}, 'target': target,
                'graph_sha256': evidence.sha256(evidence.canonical(graph)), 'expected_before': before}

    def _copy(self, operation, directory, digest, target, descriptor, authorize):
        require(self._authenticated and not self._unknown and callable(authorize),
                'protected registry copy requires an authenticated current exclusive publisher capability')
        intent = {'schema_version': 1, 'state': 'intent', 'operation': operation,
                  'descriptor': descriptor, 'retry_allowed': False}
        path = self.home / (operation + '.json');path.write_bytes(evidence.canonical(intent))
        def final_admission():
            fresh = self._graph(directory, digest)
            require(evidence.sha256(evidence.canonical(fresh)) == descriptor['graph_sha256'],
                    'verified local image layout changed before the protected copy')
            return authorize(evidence.decode(evidence.canonical(descriptor)))
        try:
            _, _, status = self._command(operation, ['cp', '--from-oci-layout', '--to-registry-config', str(self.config),
                str(directory) + '@' + digest, target], authorize=final_admission)
            require(status == 0, 'protected registry copy completion is unconfirmed')
            return path, intent
        except BaseException as error:
            self._unknown = True;path.write_bytes(evidence.canonical({**intent, 'state': 'unknown', 'error_kind': type(error).__name__}))
            if isinstance(error, (KeyboardInterrupt, SystemExit)):raise
            raise ValueError('protected registry copy outcome is unconfirmed; automatic retry is refused') from None

    def copy_content(self, layout, digest, *, authorize):
        require(not self._content_attempted and not self._unknown, 'immutable content copy was already attempted or remains uncertain')
        directory, graph = self._local(layout, digest)
        descriptor = self._descriptor('copy-content', directory, digest, graph, self.package + '@' + digest)
        require(callable(authorize) and authorize(evidence.decode(evidence.canonical(descriptor))) is True,
                'immutable content publication lacks its current exclusive IaC claim')
        self._content_attempted = True
        path, intent = self._copy('copy-content', directory, digest, self.package + '@' + digest, descriptor, authorize)
        try:
            self._pull(self.home / ('content-readback-' + uuid.uuid4().hex), digest)
            path.write_bytes(evidence.canonical({**intent, 'state': 'verified', 'version_tag_written': False}));return True
        except BaseException as error:
            self._unknown = True;path.write_bytes(evidence.canonical({**intent, 'state': 'unknown', 'error_kind': type(error).__name__}))
            raise

    def copy_version(self, layout, digest, target, *, expected_before, authorize):
        require(target == self.target and not self._version_attempted and not self._unknown,
                'version copy target is foreign, already attempted or uncertain')
        require(promotion.registry_fact(expected_before, self.request)['state'] == 'absent',
                'version copy requires positively authenticated absence')
        directory, graph = self._local(layout, digest)
        descriptor = self._descriptor('copy-version', directory, digest, graph, target, expected_before)
        require(callable(authorize) and authorize(evidence.decode(evidence.canonical(descriptor))) is True,
                'version publication lacks current exclusive IaC admission')
        fresh = self._read(self.home / ('before-version-' + uuid.uuid4().hex), private=True)
        require(evidence.equal(fresh, expected_before), 'registry version changed or became unavailable before the copy')
        self._version_attempted = True
        path, intent = self._copy('copy-version', directory, digest, target, descriptor, authorize)
        path.write_bytes(evidence.canonical({**intent, 'state': 'command-completed', 'registry_acceptance': False}))
        return True  # The promotion reducer MUST perform a fresh complete registry readback.
