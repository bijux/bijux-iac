"""Derive the reviewed validation contract from its existing source owners."""
import hashlib
import json
from scripts.inventory.repositories import ROOT, validated_inventory
from scripts.standards.runtime import BASE_IMAGE
from scripts.standards.ci import load_ci
from scripts.terraform import installer
from scripts.validation.github.contracts import OWNERS,SOURCE,SIGNER,profile,PUBLIC_READ_AUTHENTICATION,SCOPE_TRANSITIONS


def current(root=ROOT):
    declaration=profile();release=installer.load_release()
    standard,*_=load_ci(root)
    lock=standard/'shared/bijux-ci/bijux_ci/runtime/supply.lock.json'
    return {'schema':3,**declaration,'owners':OWNERS,'source':SOURCE,'signer':SIGNER,
        'scope_transitions':list(SCOPE_TRANSITIONS),
        'public_read_authentication':PUBLIC_READ_AUTHENTICATION,
        'plan_scope':sorted(row['name'] for row in validated_inventory()['repositories'] if row['class']!='foundation'),
        'terraform':{'schema_version':1,'version':release['version'],'platform':'linux_amd64',
            **release['platforms']['linux_amd64'],
            'release_sha256':hashlib.sha256(json.dumps(release,sort_keys=True,separators=(',',':')).encode()).hexdigest()},
        'runtime_contract':{'base_image':BASE_IMAGE,'supply_lock_sha256':hashlib.sha256(lock.read_bytes()).hexdigest()}}
