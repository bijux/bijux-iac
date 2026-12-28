"""Serialize one repository transition across fresh reads and uncertain outcomes."""
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import hashlib
import os

from scripts.governance.transition.github import admission as admission_transport
from scripts.governance.transition.github import workflows as github_workflows
from scripts.governance.transition.github import native_policy
from scripts.governance.transition.github import validation
from scripts.governance.transition.github import native_fence, events, activation
from scripts.governance.transition.isolated import protocol as isolated_protocol
from scripts.governance.transition.gitlab import custody as gitlab_custody
from scripts.governance.transition.gitlab import runtime as gitlab_runtime
from scripts.governance.transition.custody import encoded
from scripts.governance.transition.journal import private_read

CURRENT_CUSTODY=ContextVar('bijux_transition_custody',default=None)


@contextmanager
def repository_lock(store, repository):
    if repository not in admission_transport.TARGETS:
        raise ValueError('Repository is outside the transition boundary')
    key = hashlib.sha256(repository.encode()).hexdigest()
    descriptor = os.open(key + '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
                         0o600, dir_fd=store.directory)
    context=None
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another operator holds this repository transition') from None
        directory=os.fstat(store.directory)
        context=CURRENT_CUSTODY.set({'directory':(directory.st_dev,directory.st_ino),
                                     'repository':repository,'claim':None})
        yield key
    finally:
        if context is not None:CURRENT_CUSTODY.reset(context)
        os.close(descriptor)


def owns_current_hold(store,repository):
    """Saved JSON cannot authenticate ownership of this process's held lock."""
    context=CURRENT_CUSTODY.get()
    if not isinstance(context,dict) or context.get('repository')!=repository or context.get('claim') is None:
        return False
    try:
        directory=os.fstat(store.directory)
        if context['directory']!=(directory.st_dev,directory.st_ino):return False
        claim=context['claim'];scope=claim['store']
        if not hasattr(scope,'require_intent') or scope.request['sha256']!=claim['request_sha256']:return False
        scope.require_intent(claim['operation'])
        key=hashlib.sha256(repository.encode()).hexdigest()+'.unresolved.json'
        return private_read(store,key)==claim['marker']
    except (OSError,ValueError):return False


def execute(store, proposal, *, read, write, admit, observe_runtime=None, observe_workflows=None,
            observe_rulesets=None,observe_validation=None,observe_event_policies=None,observe_isolated=None,qualification=None):
    """Retain unknown intent until separately reviewed reconciliation; never replay."""
    provider = proposal.get('provider')
    if provider not in {'github', 'gitlab'}:
        raise ValueError('Transition provider is not admitted')
    with repository_lock(store, proposal.get('repository')) as key:
        pending = key + '.unresolved.json'
        try:
            existing = os.open(pending, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=store.directory)
        except FileNotFoundError:
            pass
        else:
            os.close(existing)
            raise ValueError('Prior repository transition has an unresolved disposition')

        def claim(value):
            # Exclusive repository custody spans the provider's final reads,
            # this durable intent, the request, and the full provider readback.
            request_sha=getattr(store,'request',{}).get('sha256')
            marker=encoded({'state':'unresolved','descriptor':value,'request_sha256':request_sha})
            descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o600, dir_fd=store.directory)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(marker)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(store.directory)
            accepted=store.claim(value)
            if accepted is True and request_sha is not None:
                context=CURRENT_CUSTODY.get()
                CURRENT_CUSTODY.set({**context,'claim':{'store':store,'operation':value,
                    'request_sha256':request_sha,'marker':marker}})
            return accepted

        arguments = {'read': lambda path: read(provider, path), 'admit': admit,
                     'claim': claim, 'retain': store.retain}
        if provider == 'github' and proposal.get('operation') in isolated_protocol.OPERATIONS:
            result = isolated_protocol.execute(proposal,
                write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_isolated, **arguments)
        elif provider == 'github' and proposal.get('operation')==activation.OPERATION:
            result=activation.execute(proposal,qualification=qualification,
                write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_rulesets,**arguments)
        elif provider == 'github' and proposal.get('operation')=='freeze-native-policy':
            result = native_fence.execute(
                proposal, put=lambda path,body:write('github','PUT',path,body),
                observe_current=observe_rulesets, **arguments)
        elif provider == 'github' and proposal.get('operation') in events.OPERATIONS:
            result = events.execute(proposal,
                write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_event_policies, **arguments)
        elif provider == 'github' and proposal.get('operation') in validation.OPERATIONS:
            result = validation.execute(
                proposal, write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_validation, **arguments)
        elif provider == 'github' and proposal.get('operation') in {'install-native-policy','remove-prospective-native-policy'}:
            result = native_policy.execute(
                proposal, write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_rulesets, **arguments)
        elif provider == 'github' and proposal.get('operation')=='quarantine-workflows':
            result = github_workflows.execute(
                proposal, write=lambda method,path,body:write('github',method,path,body),
                observe_current=observe_workflows, **arguments)
        elif provider == 'github':
            result = admission_transport.execute(
                proposal, put=lambda path, body: write('github', 'PUT', path, body), **arguments)
        elif proposal.get('operation') in {'fence-ci-runtime','restore-ci-runtime'}:
            result = gitlab_runtime.execute(
                proposal, write=lambda method,path,body:write('gitlab',method,path,body),
                observe_current=observe_runtime, **arguments)
        else:
            result = gitlab_custody.execute(
                proposal, write=lambda method, path, body: write('gitlab', method, path, body),
                **arguments)
        # Only the verified-success return closes the unresolved transition. A
        # crash before this removal leaves a conservative reconciliation hold.
        os.unlink(pending, dir_fd=store.directory)
        os.fsync(store.directory)
        return result
