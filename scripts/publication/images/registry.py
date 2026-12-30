"""Open only the accepted read-only registry API inside the controller budget."""
import copy
from urllib.request import ProxyHandler, build_opener

from scripts.publication.credentials import require
from scripts.standards.runtime import PublicRedirect


def observation_subject(capability, subject):
    """Read the recorded original image without converting repair into a write."""
    require(isinstance(subject, dict), 'Registry observation requires an owning image subject')
    if subject.get('operation') != 'repair-mapping':
        return subject
    capability.contracts.request_identity(subject)
    recorded = capability.mapping_recovery.recorded(subject)
    original = recorded['original_request']
    expected = copy.deepcopy(subject)
    expected['operation'] = 'promote'
    expected.pop('signer_revision')
    require(original == expected, 'Registry observation differs from the recorded original image')
    capability.contracts.request_identity(original)
    return original


def open_reader(capability, subject, *, broker, output, token, actor):
    require(hasattr(capability, 'registry_reader'), 'Accepted source lacks the read-only registry capability')
    observed = observation_subject(capability, subject)
    def remaining():
        value = broker.execute.seconds - (broker.execute.clock() - broker.execute.started)
        require(value > 0, 'Shared registry observation deadline exhausted')
        return value
    def command(argv, *, cwd, env, timeout, input_bytes=None):
        result = broker.execute(argv, cwd=cwd, env=env, input=input_bytes,
            timeout=min(timeout, remaining()), capture_output=True, check=False)
        require(isinstance(result.stdout, bytes) and isinstance(result.stderr, bytes)
                and len(result.stdout) + len(result.stderr) <= 32 * 1024 * 1024,
                'Read-only registry command response exceeds its byte bound')
        return result.stdout, result.stderr, result.returncode
    def version(argv, **keywords):
        require(isinstance(argv, list) and len(argv) == 2 and argv[1] == 'version',
                'Only the source-owned registry version may use its qualifier callback')
        keywords['timeout'] = min(keywords.get('timeout', 15), remaining())
        return broker.execute(argv, **keywords)
    def fetch(url, limit):
        require(url == 'https://github.com/oras-project/oras/releases/download/v1.2.3/oras_1.2.3_linux_amd64.tar.gz'
                and type(limit) is int and 0 < limit <= 32 * 1024 * 1024,
                'Registry acquisition left the fixed approved public release')
        pieces = []; size = 0
        with build_opener(ProxyHandler({}), PublicRedirect()).open(url, timeout=min(30, remaining())) as response:
            require(response.status == 200, 'Approved public registry tool is unavailable')
            while True:
                seconds = remaining()
                socket = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                if socket is not None: socket.settimeout(min(30, seconds))
                body = getattr(response, 'read1', response.read)(min(65536, limit + 1 - size))
                if not body: break
                size += len(body); require(size <= limit, 'Approved registry supply exceeds its source-owned bound')
                pieces.append(body)
        broker.execute.bytes += size
        require(broker.execute.bytes <= broker.execute.maximum_bytes,
                'Shared controller byte budget exhausted during registry acquisition')
        remaining()
        return b''.join(pieces)
    executable = capability.registry_reader.install_tool(output / 'oras-supply', fetch=fetch)
    result = capability.registry_reader.open(observed, executable,
        output / ('registry-private' if token is not None else 'registry-anonymous'),
        token=token, actor=actor, run_command=command, execute=version)
    remaining()
    return result
