"""Reject retired manual routes before the protected dispatch credential job."""
import os

from scripts.inventory.repositories import ROOT, validated_inventory
from scripts.publication.authority import require_controller
from scripts.publication.controller import Request
from scripts.publication.history import CONSUMER_DOCUMENTATION
from scripts.publication.credentials import require
from scripts.publication.github.source import owning_modules
from scripts.publication.native import clean_checkout, commit_id


def main():
    if os.environ.get('PUBLICATION_TARGET_WORKFLOW') == 'release-foundation-image':
        from scripts.publication.images.controller import admit_request
        from scripts.standards.images import load_api
        checkout, capability = load_api(ROOT)
        modules = owning_modules(ROOT, checkout=checkout)
        api = modules[-1].NativeAPI('bijux/bijux-iac', os.environ.get('GH_TOKEN', ''))
        from scripts.standards.source import git
        admit_request(ROOT, os.environ, contract=capability.contracts, api=api,
                      signer_revision=git(checkout, 'rev-parse', 'HEAD'))
        print('Source-owned foundation request admitted before protected credentials; no dispatch performed')
        return
    require_controller(ROOT, 'github')
    require(all(os.environ.get(key) == value for key, value in {'GITHUB_ACTIONS': 'true',
        'GITHUB_REPOSITORY': 'bijux/bijux-iac', 'GITHUB_REPOSITORY_ID': '1223469411',
        'GITHUB_REPOSITORY_OWNER_ID': '222414480', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'admission', 'GITHUB_ACTOR_ID': '222414480',
        'GITHUB_TRIGGERING_ACTOR': 'bijux'}.items()),
        'Manual publication admission requires its actual accepted-main GitHub job')
    request = Request.from_environment(os.environ)
    request.validate(validated_inventory())
    require(request.source_pipeline_id is None and
            (request.repository in {'bijux-std', 'bijux-iac'} or
             request.repository in CONSUMER_DOCUMENTATION and request.workflow == 'deploy-docs'),
            'GitHub publication supports native foundations and selected consumer documentation')
    commit = commit_id(os.environ.get('GITHUB_SHA'))
    clean_checkout(ROOT, commit)
    api = owning_modules(ROOT)[-1].NativeAPI('bijux/bijux-iac', os.environ.get('GH_TOKEN', ''))
    from scripts.governance.transition.github.native_policy import contract
    from scripts.publication.images.controller import _main
    _main(api, commit, contract('bijux/bijux-iac')['contexts'])
    print('Manual request admitted for separate protected controller verification; no dispatch performed')


if __name__ == '__main__':
    main()
