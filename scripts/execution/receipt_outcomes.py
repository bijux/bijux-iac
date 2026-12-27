"""Record operation intent separately from observed remote convergence."""
from __future__ import annotations


def prepare_outcomes(receipt: dict, operations: list[dict]) -> None:
    receipt['completed'] = []
    receipt['attempted'] = []
    receipt['outstanding'] = [f"ruleset:{operation['repository']}" for operation in operations] + ['audit:family']
    receipt['operations'] = {f"ruleset:{operation['repository']}": {'state': 'pending', 'write_may_have_occurred': False}
                             for operation in operations}
    receipt['status'] = 'applying'
    receipt.pop('remote_writes', None)


def record_intent(receipt: dict, operation: dict) -> str:
    name = f"ruleset:{operation['repository']}"
    receipt['attempted'].append(name)
    # Intent precedes the operation's read/write boundary. It does not prove
    # that a request was sent, accepted, or observed after a process interruption.
    receipt['operations'][name] = {'state': 'intent-recorded',
                                   'write_may_have_occurred': operation['actions'] != ['no-op']}
    return name


def record_convergence(receipt: dict, name: str) -> None:
    receipt['operations'][name]['state'] = 'observed-converged'
    receipt['completed'].append(name)
    receipt['outstanding'].remove(name)


def record_failure(receipt: dict, error: BaseException) -> None:
    receipt['status'] = 'interrupted' if not isinstance(error, Exception) else 'failed'
    receipt['error'] = str(error)
    for outcome in receipt['operations'].values():
        if outcome['state'] == 'intent-recorded':
            outcome['state'] = 'uncertain'
