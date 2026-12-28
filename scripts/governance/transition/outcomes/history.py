"""Read authentic later-effect custody while preserving the original uncertain journal."""
import copy
import hashlib

from scripts.governance.transition.custody import IntentStore,encoded
from scripts.governance.transition.execution import owns_current_hold
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.journal import private_read
from scripts.governance.transition.outcomes import custody,inspection
from scripts.governance.transition.providers import TARGETS
from scripts.io.json import strict_json


def require_resolved(store,repository,original_sha):
    name=hashlib.sha256(repository.encode()).hexdigest()+'.unresolved.json'
    try:marker=strict_json(private_read(store,name))
    except FileNotFoundError:return
    require(isinstance(marker,dict) and marker.get('request_sha256')!=original_sha
            and owns_current_hold(store,repository),
            'The original uncertainty is not yet reconciled; its hold remains authoritative')


def completed(root,store,ledger,journal,repository,*,operator):
    """Return separately authenticated historical effect facts, never fictional old success."""
    old_sha=journal.request['sha256'];require_resolved(store,repository,old_sha)
    _,prefix,operation=inspection.pending(journal)
    marker=encoded({'state':'unresolved','descriptor':operation,'request_sha256':old_sha})
    value=inspection.facts(store,ledger,old_sha,repository,operator=operator,marker=marker)
    try:
        with IntentStore(root/'outcomes'),IntentStore(root/'outcomes'/str(TARGETS[repository])) as outcomes:
            files,records,tip=custody.records(outcomes,ledger,value,operator=operator)
            require(tip is not None,'No authentic later native-effect reconciliation exists')
            last=records[-1]['record']
            require(custody.manifest(outcomes,repository)==files,
                    'Later-effect custody changed during historical observation')
    except FileNotFoundError:
        raise ValueError('Uncertain operation has no authentic later reconciliation custody') from None
    require_resolved(store,repository,old_sha)
    return [*prefix,{'descriptor':copy.deepcopy(operation),'after':copy.deepcopy(last['effect']['after']),
        'reconciliation':{'sha256':tip,'request_sha256':last['request']['sha256'],
                          'decision':copy.deepcopy(last['decision']),
                          'claim':'later observed current effect; original unknown remains retained'}}]
