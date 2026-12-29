"""One foundation-only build/test route and separately admitted digest promotion."""
import copy
import json

from . import contracts

CHECKOUT='actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1'
UPLOAD='actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f'
DOWNLOAD='actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333'
ATTEST='actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6'
BASE='artifacts/foundation-images/work'
CLI='python3 -B "${FOUNDATION_SHARED_ROOT}/bijux-gh/scripts/foundation_image/cli.py" '
PROMOTE="${{ (inputs.operation == 'bootstrap' || inputs.operation == 'promote') && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}"


def checkout():
    return {'name':'Checkout exact accepted workflow source','uses':CHECKOUT,
            'with':{'ref':'${{ github.sha }}','persist-credentials':False,'fetch-depth':0}}


def command(name,arguments,*,env=None):
    return {'name':name,'shell':'bash','run':CLI+arguments,**({'env':env} if env else {})}


def upload(name,path):
    return {'name':'Retain '+name,'uses':UPLOAD,'with':{'name':name,'path':path,'if-no-files-found':'error','retention-days':30}}


def download(name,path):
    return {'name':'Read '+name,'uses':DOWNLOAD,'with':{'name':name,'path':path}}


def build_diagnostics(arch,path,suffix):
    return {'name':'Retain failed '+arch.upper()+' build diagnostics','if':'${{ failure() }}','uses':UPLOAD,
            'with':{'name':'foundation-image-failure-'+arch+'-'+suffix,
                    'path':'\n'.join(path+'/'+name for name in (
                        'failure.json','commands.json','builder.json','build-intent.json','*.stdout','*.stderr')),
                    'if-no-files-found':'warn','retention-days':30}}


def publication_diagnostics(suffix):
    return {'name':'Retain failed promotion diagnostics','if':'${{ failure() }}','uses':UPLOAD,
            'with':{'name':'foundation-image-promotion-failure-'+suffix,
                    'path':'\n'.join(BASE+'/publication-diagnostics/'+name for name in (
                        'promotion-failure.json','commands-status.json')),
                    'if-no-files-found':'warn','retention-days':30}}


def publication_environment(stage):
    return {'GH_TOKEN':'${{ github.token }}','FOUNDATION_INPUTS_JSON':'${{ toJSON(inputs) }}',
         'FOUNDATION_PUBLICATION_ENABLED':"${{ vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED || '' }}",
         'FOUNDATION_CONTROLLER_REVISION':"${{ vars.BIJUX_FOUNDATION_CONTROLLER_REVISION || '' }}",
         'FOUNDATION_PUBLICATION_STAGE':stage,
         'PUBLICATION_REPOSITORY':'${{ github.repository }}','PUBLICATION_EVENT':'${{ github.event_name }}',
         'PUBLICATION_REF':'${{ github.ref }}','PUBLICATION_ACTOR':'${{ github.actor }}',
         'PUBLICATION_ACTOR_ID':'${{ github.actor_id }}','PUBLICATION_TRIGGERING_ACTOR':'${{ github.triggering_actor }}',
         'PUBLICATION_CONTROLLER_ACTOR_ID':"${{ vars.BIJUX_PUBLICATION_ACTOR_ID || '' }}",
         'PUBLICATION_COMMIT':'${{ github.sha }}' if stage=='release-mapping' else '${{ inputs.accepted_commit }}','PUBLICATION_RUN_SHA':'${{ github.sha }}',
         'PUBLICATION_WORKFLOW':contracts.WORKFLOW,'PUBLICATION_TAG':'${{ inputs.release_tag }}'}


def guard(stage):
    return command('Authorize current admitted image promotion','promotion-admission',env=publication_environment(stage))


def render():
    request='foundation-image-request-${{ github.run_id }}-${{ github.run_attempt }}'
    suffix='${{ github.run_id }}-${{ github.run_attempt }}'
    jobs={'prepare':{'name':'image / prepare','runs-on':'ubuntu-24.04','timeout-minutes':5,
        'permissions':{'contents':'read'},'steps':[checkout(),command('Validate current source and closed request','prepare',
            env={'GH_TOKEN':'${{ github.token }}','FOUNDATION_INPUTS_JSON':'${{ toJSON(inputs) }}'}),
            upload(request,BASE+'/request.json')]}}
    for arch,runner in [('amd64','ubuntu-24.04'),('arm64','ubuntu-24.04-arm')]:
        path=BASE+'/linux-'+arch
        jobs['build_'+arch]={'name':'image / build / linux-'+arch,'runs-on':runner,'timeout-minutes':20,
            'if':"${{ inputs.operation == 'candidate' }}",'needs':['prepare'],
            'permissions':{'contents':'read'},'steps':[checkout(),download(request,BASE),
                command('Build once and test exact platform payload','build --platform linux/'+arch+' --request '+BASE+'/request.json --output '+path),
                build_diagnostics(arch,path,suffix),
                upload('foundation-image-platform-'+arch+'-'+suffix,'\n'.join(path+'/'+name for name in (
                    'result.json','context.tar','image.tar','graph.json','qualification/qualification.json','source_version.json','payload.json','sbom.json')))]}
    jobs['assemble']={'name':'image / assemble','runs-on':'ubuntu-24.04','timeout-minutes':10,
        'if':"${{ inputs.operation == 'candidate' }}",'needs':['prepare','build_amd64','build_arm64'],
        'permissions':{'contents':'read','actions':'read'},'steps':[checkout(),download(request,BASE),
            *[download('foundation-image-platform-'+a+'-'+suffix,BASE+'/from-linux-'+a) for a in ('amd64','arm64')],
            command('Bind tested leaf bytes into the exact candidate index','assemble --request '+BASE+'/request.json --amd64 '+BASE+'/from-linux-amd64 --arm64 '+BASE+'/from-linux-arm64'),
            upload('foundation-image-evidence-'+suffix,BASE+'/assembled/evidence/*'),
            upload('foundation-image-layout-'+suffix,BASE+'/assembled/layout.tar')]}
    jobs['candidate_origin']={'name':'image / candidate origin','runs-on':'ubuntu-24.04','timeout-minutes':5,
        'if':"${{ inputs.operation == 'candidate' }}",'needs':['prepare','assemble'],
        'permissions':{'contents':'read','actions':'read','checks':'read','id-token':'write','attestations':'write'},
        'steps':[checkout(),download(request,BASE),download('foundation-image-evidence-'+suffix,BASE+'/evidence'),
            command('Bind candidate bytes to this actual native producer','signing-input --role candidate'),
            {'name':'Attest exact candidate evidence','id':'attest','uses':ATTEST,'with':{'subject-path':BASE+'/origin/candidate.json','show-summary':False}},
            {'name':'Retain maintained signature bundle','shell':'bash','env':{'BUNDLE_PATH':'${{ steps.attest.outputs.bundle-path }}'},
             'run':'set -euo pipefail\ncp -- "$BUNDLE_PATH" '+BASE+'/origin/candidate.sigstore.json'},
            upload('foundation-image-origin-'+suffix,BASE+'/origin/*')]}
    jobs['promote']={'name':'image / promote','runs-on':'ubuntu-24.04','timeout-minutes':15,
        'if':PROMOTE,'needs':['prepare'],'permissions':{'contents':'read','actions':'read','checks':'read','packages':'write'},
        'steps':[checkout(),guard('promotion'),command('Promote only the admitted tested digest','promote',
            env=publication_environment('promotion')),
            publication_diagnostics(suffix),
            {**upload('foundation-image-bootstrap-'+suffix,BASE+'/bootstrap/bootstrap.json'),'if':"${{ inputs.operation == 'bootstrap' }}"},
            {**upload('foundation-image-promotion-'+suffix,BASE+'/promotion/*'),'if':"${{ inputs.operation == 'promote' }}"}]}
    jobs['release_origin']={'name':'image / release origin','runs-on':'ubuntu-24.04','timeout-minutes':15,
        'if':"${{ !cancelled() && needs.prepare.result == 'success' && (inputs.operation == 'repair-mapping' || (inputs.operation == 'promote' && needs.promote.result == 'success')) && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}",
        'needs':['prepare','promote'],'permissions':{'contents':'write','actions':'read','checks':'read','packages':'read','id-token':'write','attestations':'write'},
        'steps':[checkout(),guard('release-mapping'),
            {**download('foundation-image-promotion-'+suffix,BASE+'/promotion'),'if':"${{ inputs.operation == 'promote' }}"},
            command('Independently pull the public digest and compare with source','verify-release',env=publication_environment('release-mapping')),
            {'name':'Attest immutable release mapping','id':'attest','uses':ATTEST,'with':{'subject-path':BASE+'/release/mapping.json','show-summary':False}},
            {'name':'Retain maintained release signature','shell':'bash','env':{'BUNDLE_PATH':'${{ steps.attest.outputs.bundle-path }}'},
             'run':'set -euo pipefail\ncp -- "$BUNDLE_PATH" '+BASE+'/release/mapping.sigstore.json'},
            command('Publish immutable version mapping without replacement','publish-mapping',env=publication_environment('release-mapping')),
            {**upload('foundation-image-release-origin-'+suffix,'\n'.join(BASE+'/release/'+name for name in ('mapping.json','mapping.sigstore.json','source-inputs.json'))),
             'if':"${{ always() && steps.attest.outcome == 'success' }}"}]}
    return {'name':'foundation executable image','on':{'workflow_dispatch':{'inputs':contracts.dispatch_inputs()}},
        'permissions':{'contents':'read'},'concurrency':{'group':'foundation-publication-${{ github.repository }}','cancel-in-progress':False},
        'env':{'PYTHONDONTWRITEBYTECODE':'1',
               'FOUNDATION_SHARED_ROOT':"${{ github.repository == 'bijux/bijux-std' && 'shared' || '.bijux/shared' }}"},'jobs':jobs}


def text():
    return json.dumps(render(),indent=2)+'\n'
