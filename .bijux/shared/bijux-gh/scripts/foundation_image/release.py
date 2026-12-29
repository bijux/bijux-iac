"""Connect authenticated controller claims to exact-content image publication.

Namespace creation finishes as a separate digest-only bootstrap. The owner then
sets public visibility before a new promotion can admit the version slot. Neither
namespace creation nor a saved receipt proves tag absence or releases a lease.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import re
import sys
import uuid

from . import bootstrap, build, census, contracts, controller, evidence, layout, local_image, mapping, mapping_recovery, oci, promotion, provider, qualification, registry, release_assets
from .source import captured

WORK=Path('artifacts/foundation-images/work')
EVIDENCE_NAMES={'candidate.json','context.tar','graph.json','qualification.json','source_version.json','sbom.json','provenance.json'}


def require(condition,message):
    if not condition:raise ValueError(message)


def store(path,value):
    """Retain an exclusive durable observation without replacing earlier evidence."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as stream:
        stream.write(evidence.canonical(value));stream.flush();os.fsync(stream.fileno())
    descriptor=os.open(path.parent,os.O_RDONLY)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def bootstrap_verified(request,candidate,layout_root,*,registry_client,admit,history,claim_sha256,publisher,output):
    """Copy immutable content only; visibility work happens after this run ends."""
    bootstrap.normalized_request(request);promotion.candidate_identity(candidate,request)
    require(callable(admit) and callable(history),'bootstrap needs live controller admission and history')
    require(isinstance(claim_sha256,str) and re.fullmatch(r'[a-f0-9]{64}',claim_sha256),
            'bootstrap requires its authenticated controller claim digest')
    require(evidence.equal(publisher,promotion.publisher(request,publisher.get('run_id'),publisher.get('attempt'))),
            'bootstrap publisher differs from the actual native invocation')
    output=layout.fresh_directory(output)
    private=layout.fresh_directory(output.parent/(output.name+'-custody'))
    before=registry_client.read(private/'before')
    if before.get('state')=='absent':promotion.registry_fact(before,request)
    else:
        require(isinstance(before,dict) and set(before)==promotion.REGISTRY_FIELDS
                and type(before.get('schema_version')) is int and before['schema_version']==1
                and before.get('target')==request['destination']+':'+request['release_tag']
                and before.get('authenticated') is True and before.get('complete') is False
                and before.get('state')=='unavailable' and before.get('digest') is None
                and before.get('media_type') is None and before.get('body') is None,
                'bootstrap cannot conceal an existing version or borrow another namespace')
    promotion.history_guard(request,history)
    def authorize(descriptor):
        require(admit(descriptor) is True,'current bootstrap claim is unavailable; no copy admitted')
        return True
    authorize({'operation':'copy-content','request_sha256':contracts.request_sha256(request)})
    store(private/'content-intent.json',{'schema_version':1,'state':'intent',
        'request_sha256':contracts.request_sha256(request),'image_digest':request['image_digest'],
        'version_tag_written':False,'retry_allowed':False})
    try:
        require(registry_client.copy_content(layout_root,request['image_digest'],authorize=authorize) is True,
                'bootstrap immutable content completion is unknown')
    except BaseException as error:
        store(private/'content-unknown.json',{'state':'unknown','error_kind':type(error).__name__,'retry_allowed':False})
        raise
    after=promotion.registry_fact(registry_client.read(private/'after'),request)
    require(after['state']=='absent','bootstrap must finish before a version tag is assigned')
    authorize({'operation':'read-history'})
    receipt={'schema_version':1,'kind':'foundation-image-bootstrap','status':'awaiting-public-visibility',
        'request':request,'request_sha256':contracts.request_sha256(request),
        'candidate_sha256':request['candidate_evidence_sha256'],'claim_sha256':claim_sha256,
        'publisher':publisher,'image_digest':request['image_digest'],'registry_after':after,
        'version_tag_written':False,'release_mapping_written':False,'public_visibility_verified':False,
        'settings_url':bootstrap.settings_url(request)}
    bootstrap.verify_receipt(receipt,request=request,expected_publisher=publisher,
        claim_sha256=claim_sha256,registry=after)
    store(output/'bootstrap.json',receipt)
    return receipt


def promote_verified(request,candidate,layout_root,*,registry_client,admit,history,claim_sha256,publisher,output,public_digest=None):
    """The supplied callbacks are live source-owned claim capabilities, not data."""
    promotion.normalized_request(request);promotion.candidate_identity(candidate,request)
    require(callable(admit) and callable(history),'promotion needs live controller claim and history readers')
    require(isinstance(claim_sha256,str) and re.fullmatch(r'[a-f0-9]{64}',claim_sha256),
            'promotion requires the semantic digest of its authenticated controller claim')
    require(evidence.equal(publisher,promotion.publisher(request,publisher.get('run_id'),publisher.get('attempt'))),
            'promotion publisher does not match the exact native invocation')
    output=layout.fresh_directory(output)
    private=layout.fresh_directory(output.parent/(output.name+'-custody'))
    counter=0
    def read(_target=None):
        nonlocal counter
        counter+=1
        return registry_client.read(private/('registry-'+str(counter)))
    def authorize(descriptor):
        require(admit(descriptor) is True,'current signed controller claim is unavailable; no copy admitted')
        return True
    before=read()
    # Namespace creation is a separate terminal operation. Promotion never risks
    # assigning a version before the owner has made the exact digest public.
    if before.get('state')=='present':
        promotion.registry_fact(before,request,require_present=True)
    else:
        promotion.registry_fact(before,request)
        require(callable(public_digest),'version promotion requires a source-owned anonymous digest reader')
        bootstrap.verify_public_digest(public_digest(),request)
    proposal=promotion.plan(request,candidate,registry=before,history=history)
    def retain(value):
        store(private/('promotion-'+uuid.uuid4().hex+'.json'),value);return True
    result=promotion.execute(proposal,read_registry=read,read_history=history,admit=authorize,
        claim=authorize,retain=retain,copy_digest=lambda _source,target,expected_before:
            registry_client.copy_version(layout_root,request['image_digest'],target,
                expected_before=expected_before,authorize=authorize))
    after=promotion.registry_fact(read(),request,require_present=True)
    receipt={'schema_version':1,'kind':'foundation-image-promotion','status':result['status'],
        'request':request,'request_sha256':contracts.request_sha256(request),
        'candidate_sha256':request['candidate_evidence_sha256'],'claim_sha256':claim_sha256,
        'publisher':publisher,'registry_after':after,'result':result}
    promotion.verify_receipt(receipt,request=request,expected_publisher=publisher,claim_sha256=claim_sha256,registry=after)
    store(output/'promotion.json',receipt)
    return receipt


def admission(root,shared,environment,output):
    # Existing source admission authenticates the App, current accepted source and
    # effective required checks. The additional signed controller claim proves the
    # exact retained package lease; neither check is replaced by a saved flag.
    path=shared/'bijux-gh/scripts/publication_admission.py'
    body,_=captured(path)
    module=type(sys)('bijux_image_publication_admission');module.__file__=str(path)
    exec(compile(body,str(path),'exec'),module.__dict__)
    module.admit(environment)
    return controller.admission(root,shared,environment,output)


def live_claim(receipt,environment,output):
    verified=controller.reobserve(receipt,environment,output)
    return validate_live(verified,receipt['request'])


def validate_live(verified,request):
    claim=verified.get('claim');digest=verified.get('claim_sha256')
    require(isinstance(claim,dict) and claim.get('request_sha256')==contracts.request_sha256(request)
            and isinstance(digest,str) and re.fullmatch(r'[a-f0-9]{64}',digest)
            and hashlib.sha256(evidence.canonical(claim).rstrip(b'\n')).hexdigest()==digest,
            'live controller claim semantic digest or request differs')
    return verified


def candidate_artifacts(root,shared,request,environment,output,*,repair_request=None):
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    current=request
    if repair_request is not None:
        known=mapping_recovery.recorded(repair_request)
        require(evidence.equal(request,known['original_request']), 'mapping repair borrowed another historical candidate')
        controller.git(root,'merge-base','--is-ancestor',request['source_revision'],repair_request['signer_revision'])
        current=mapping_recovery.code_request(repair_request)
    provider.current_source(api,current)
    run=api.request('/actions/runs/'+str(request['candidate_run']))
    require(run.get('id')==request['candidate_run'] and run.get('run_attempt')==request['candidate_attempt']
            and run.get('event')=='workflow_dispatch' and run.get('head_branch')=='main'
            and run.get('head_sha')==request['source_revision'] and run.get('status')=='completed'
            and run.get('conclusion')=='success' and run.get('path')==contracts.profile(request['repository'])['workflow']
            and run.get('repository',{}).get('id')==request['repository_id'],
            'candidate is not the current successful owning manual main invocation')
    run_id=request['candidate_run'];attempt=request['candidate_attempt']
    names=contracts.artifact_names(run_id,attempt)
    retained=provider.artifact(api,run,names['evidence'],output/'evidence',names=EVIDENCE_NAMES)
    provider.artifact(api,run,'foundation-image-origin-'+str(run_id)+'-'+str(attempt),output/'origin',
                      names={'candidate.json','candidate.sigstore.json','source-inputs.json'})
    archive=provider.artifact(api,run,names['layout'],output/'image',names={'layout.tar'})
    candidate=evidence.decode(retained['files']['candidate.json'])
    expected={**candidate.get('producer',{}),'run_id':run_id,'attempt':attempt,
        'repository':request['repository'],'repository_id':request['repository_id'],'owner_id':request['owner_id'],
        'source_revision':request['source_revision'],'revision':request['source_revision'],
        'workflow':contracts.profile(request['repository'])['workflow'],'kind':'github-actions','app_id':15368,
        'event':'workflow_dispatch','ref':'refs/heads/main'}
    files={key:retained['files'][row['path']] for key,row in candidate['artifacts'].items()}
    evidence.candidate(candidate,request=request,expected_producer=expected,files=files)
    promotion.candidate_identity(candidate,request)
    require((output/'origin/candidate.json').read_bytes()==retained['files']['candidate.json'],
            'signed candidate subject differs from retained evidence')
    image=layout.extract(archive['paths']['layout.tar'],output/'layout')
    graph=oci.inspect_layout(image,expected_repository=request['repository'],expected_source=request['source_revision'],
        expected_version=request['version'],expected_platforms=contracts.PLATFORMS,expected_index=request['image_digest'])
    require(evidence.equal({key:value['manifest_digest'] for key,value in graph['platforms'].items()},request['platform_manifests']),
            'downloaded candidate platform graph differs from the protected request')
    require(api.request('/actions/runs/'+str(run_id)).get('run_attempt')==attempt,
            'candidate was rerun during retained artifact observation')
    provider.current_source(api,current)
    return candidate,image,graph


def tool(root):
    return registry.approved_tool().install(root/WORK/'tools/oras')


def promote(root,shared,environment,*,guarded,session):
    output=root/WORK
    request=guarded['request']
    require(request['operation'] in {'bootstrap','promote'},'mapping repair cannot execute an image copy')
    build.admit_source(root,request)
    counter=0
    def fresh(*,complete=True):
        nonlocal counter
        counter+=1
        return validate_live(session.observe(fresh=complete),request)
    verified=fresh()
    candidate,image,_=candidate_artifacts(root,shared,request,environment,output/'candidate')
    # Candidate authentication belongs to the live signed controller claim reader:
    # that reader independently verifies this exact candidate before issuing the
    # request-bound durable lease. Local metadata is revalidated, never authority.
    def authorize(_descriptor):
        current=fresh(complete=_descriptor.get('operation') in {'copy-content','copy-version'})
        require(current['claim_sha256']==verified['claim_sha256'],'controller claim changed before publication')
        build.admit_source(root,request);return True
    def history(_request):
        authorize({'operation':'read-history'})
        return {'status':'already-dispatched','dispatch_allowed':False,
            'release_key':{'repository_id':request['repository_id'],'destination':request['destination'],'release_tag':request['release_tag']},
            'image_request_sha256':contracts.request_sha256(request),'acknowledged_run_ids':[guarded['publisher_run_id']]}
    executable=tool(root)
    client=registry.Registry(request,executable,output/'private-registry',token=environment.get('GH_TOKEN'),actor=environment.get('GITHUB_ACTOR'))
    try:
        operation=bootstrap_verified if request['operation']=='bootstrap' else promote_verified
        options={}
        if request['operation']=='promote':
            public=registry.Registry(request,executable,output/'anonymous-registry')
            def public_digest():
                authorize({'operation':'read-public-digest'})
                return public.public_pull(output/'public-before-version',request['image_digest'])
            options['public_digest']=public_digest
        return operation(request,candidate,image,registry_client=client,admit=authorize,history=history,
            claim_sha256=verified['claim_sha256'],publisher=promotion.publisher(request,guarded['publisher_run_id'],guarded['publisher_attempt']),
            output=output/('bootstrap' if request['operation']=='bootstrap' else 'promotion'),**options)
    except BaseException as error:
        failure,commands=client.failure_diagnostics(error)
        diagnostics=layout.fresh_directory(output/'publication-diagnostics')
        store(diagnostics/'promotion-failure.json',failure)
        store(diagnostics/'commands-status.json',commands)
        raise


def execute(command,root,shared,environment):
    root=Path(root).absolute();shared=Path(shared).absolute()
    if command=='promotion-admission':
        return admission(root,shared,environment,root/WORK/'guard-admission')
    actions={'promote':promote,'verify-release':verify_release,'publish-mapping':publish_mapping}
    require(command in actions,'unsupported protected foundation release command')
    guarded=controller.resume(root,shared,environment)
    session=controller.ClaimSession(guarded,environment,root/WORK/(command+'-live-session'))
    try:return actions[command](root,shared,environment,guarded=guarded,session=session)
    finally:session.close()


def comparison_source(root,revision,output):
    """Reuse the committed source exporter without changing checkout metadata or fetching runtime."""
    contracts.revision(revision)
    path=root/'images/standards/context.py'
    record=controller.git(root,'ls-tree',revision,'--','images/standards/context.py').split()
    require(len(record)>=3 and record[0]==b'100644' and record[1]==b'blob',
            'source comparison requires its ordinary committed exporter')
    body=controller.git(root,'cat-file','blob',record[2].decode())
    require(0<len(body)<=contracts.MAX_EVIDENCE_BYTES,'source comparison exporter exceeds its finite source bound')
    specification=importlib.util.spec_from_file_location('bijux_image_source_comparison',path)
    module=importlib.util.module_from_spec(specification)
    exec(compile(body,str(path),'exec'),module.__dict__)
    selected,objects,_=module.source_files(root,revision)
    target=output/'source-comparison'
    require(not target.exists() and not target.is_symlink() and target==target.resolve(),
            'source comparison requires a fresh physical destination')
    module.export_source(root,revision,target,selected,objects)
    return target


def source_observer(root,shared,request,output,*,embedded_source=None):
    """Run the independently accepted source with no image or credential authority."""
    owned=contracts.profile(request['repository']);counter=0
    home=layout.fresh_directory(output/'source-home')
    environment={key:value for key,value in os.environ.items() if key in {'PATH','LANG','LC_ALL'}}
    environment.update(HOME=str(home),PYTHONDONTWRITEBYTECODE='1')
    def run(argv,expected_status):
        nonlocal counter
        counter+=1;before=build.admit_source(root,request)
        raw,error,status=build.run_bounded(argv,cwd=root,env=environment,timeout=60)
        (output/('source-'+str(counter)+'.stdout.json')).write_bytes(raw)
        (output/('source-'+str(counter)+'.stderr')).write_bytes(error)
        require(status==expected_status and build.admit_source(root,request)==before,
                'accepted source observation failed or changed source')
        return evidence.decode(raw),status
    version,_=run(owned['source_version'],0)
    qualification.source_identity(version,request['repository'],request['version'])
    embedded=embedded_source if embedded_source is not None else (
        comparison_source(root,request['source_revision'],output) if owned['profile']=='standards' else None)
    def observe(command,fixture):
        if owned['profile']=='standards':
            program=('from pathlib import Path\nimport sys\nsys.path.insert(0,'+repr(str(shared/'bijux-checks'))+
                ')\nfrom consumer import cli\nraise SystemExit(cli.main('+repr(['--root',str(fixture),command])+
                ',embedded_source=Path('+repr(str(embedded))+')))\n')
            return run([sys.executable,'-I','-B','-c',program],1 if command=='check' else 0)
        argv=[*owned['source_version'][:-1],command,'--profile',str(fixture/'profile.json')]
        if command=='compare':
            snapshot=evidence.decode(captured(fixture/'snapshot.json')[0])
            argv+=['--snapshot',str(fixture/'snapshot.json'),'--revision',snapshot['observed_revision'],'--at',snapshot['observed_at']]
        return run(argv,2 if command=='compare' else 0)
    return version,observe


def qualify_public(root,shared,request,output,pulled,environment,*,source_root=None):
    """Observe the same public payload against its independently selected source."""
    public_layout=Path(pulled['layout'])
    clean={key:value for key,value in environment.items() if key in {'PATH','LANG','LC_ALL'}}
    def import_command(name,argv):
        raw,error,status=build.run_bounded(argv,cwd=root,env=clean,timeout=180)
        (output/('public-'+name+'.stdout')).write_bytes(raw);(output/('public-'+name+'.stderr')).write_bytes(error)
        require(status==0,'fresh anonymous final image could not be loaded; no release mapping admitted')
        return raw
    execution_images=local_image.load(public_layout,pulled['graph'],['linux/amd64'],output/'public-image.tar',
                                       engine='docker',run=import_command)
    if source_root is None:
        version,observe=source_observer(root,shared,request,output)
    else:
        version,observe=source_observer(source_root,source_root/'shared',request,output,embedded_source=source_root)
    owned=contracts.profile(request['repository'])
    licences={name:hashlib.sha256(captured((source_root or root)/Path(name).name)[0]).hexdigest() for name in owned['license_paths']}
    qualified=qualification.qualify_layout(public_layout,expected_repository=request['repository'],
        expected_source=request['source_revision'],expected_version=request['version'],expected_platforms=contracts.PLATFORMS,
        expected_index=request['image_digest'],execution_platforms=['linux/amd64'],source_version=version,
        license_hashes=licences,output=output/'public-qualification',source_observe=observe,execution_images=execution_images)
    require(qualified.get('status')=='partial' and qualified.get('all_platforms_executed') is False and qualified.get('source_plan_parity_verified') is True
            and qualified.get('executed_platforms')==['linux/amd64'],
            'fresh public final digest failed native AMD64 source parity')
    return qualified


def verify_release(root,shared,environment,*,guarded=None,session=None):
    """A fresh credential-free pull executes the final digest on native AMD64."""
    output=root/WORK
    require(guarded is not None and session is not None,'release verification requires a live owned claim session')
    request=guarded['request']
    if request['operation']=='repair-mapping':
        return verify_mapping_repair(root,shared,environment,guarded=guarded,session=session)
    build.admit_source(root,request)
    verified=validate_live(session.observe(fresh=True),request)
    executable=tool(root)
    authenticated=registry.Registry(request,executable,output/'release-private-registry',
        token=environment.get('GH_TOKEN'),actor=environment.get('GITHUB_ACTOR'))
    current=authenticated.read(output/'release-registry')
    receipt=evidence.decode(captured(output/'promotion/promotion.json')[0])
    promotion.verify_receipt(receipt,request=request,
        expected_publisher=promotion.publisher(request,guarded['publisher_run_id'],guarded['publisher_attempt']),
        claim_sha256=verified['claim_sha256'],registry=current)
    candidate,_,_=candidate_artifacts(root,shared,request,environment,output/'release-candidate')
    public=registry.Registry(request,executable,output/'public-registry')
    pulled=public.public_pull(output/'public-pull',request['image_digest'])
    qualify_public(root,shared,request,output,pulled,environment)
    # Native ARM64 was independently executed by the candidate producer; this
    # separate public consumer executes AMD64 and verifies the complete parent graph.
    final=validate_live(session.observe(fresh=True),request)
    require(final['claim_sha256']==verified['claim_sha256'],'release claim changed during independent pull')
    current=authenticated.read(output/'release-final-registry')
    promotion.verify_receipt(receipt,request=request,expected_publisher=receipt['publisher'],
        claim_sha256=verified['claim_sha256'],registry=current)
    released=mapping.create(candidate,pulled['graph'],publisher_identity={**candidate['producer'],
        'run_id':guarded['publisher_run_id'],'attempt':guarded['publisher_attempt']},registry=current)
    target=layout.fresh_directory(output/'release')
    store(target/'mapping.json',released)
    store(target/'source-inputs.json',census.observe(root,request['repository'],request['source_revision'],git=controller.git,capture=captured))
    return {'schema_version':1,'status':'verified','image_digest':request['image_digest'],
        'public_pull_verified':True,'executed_platforms':['linux/amd64'],
        'all_platforms_executed_by_this_job':False,'mapping_sha256':evidence.sha256(evidence.canonical(released))}


def verify_mapping_repair(root,shared,environment,*,guarded,session):
    """Qualify an existing image and retain the identical mapping for a new signer."""
    output=root/WORK;request=guarded['request'];known=mapping_recovery.recorded(request)
    code=mapping_recovery.code_request(request);image=known['original_request']
    before=build.admit_source(root,code)
    verified=validate_live(session.observe(fresh=True),request)
    mapping_recovery.verify_report(verified.get('repair'),request)
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    provider.current_source(api,code)
    old=api.request('/actions/runs/'+str(known['original_publisher']['run_id']))
    require(old.get('head_sha')==image['source_revision'] and old.get('run_attempt')==1
            and old.get('status')=='completed' and old.get('conclusion')=='failure',
            'recorded original promotion native context differs')
    retained=provider.artifact(api,old,'foundation-image-promotion-52502302334-1',
        output/'original-promotion',names={'promotion.json'})
    require(evidence.sha256(retained['files']['promotion.json'])==known['original_promotion_receipt_sha256'],
            'recorded original promotion receipt differs from its provider bytes')
    receipt=evidence.decode(retained['files']['promotion.json'])
    executable=tool(root)
    authenticated=registry.Registry(image,executable,output/'repair-private-registry',
        token=environment.get('GH_TOKEN'),actor=environment.get('GITHUB_ACTOR'))
    current=authenticated.read(output/'repair-registry')
    promotion.verify_receipt(receipt,request=image,expected_publisher=known['original_publisher'],
        claim_sha256=known['original_claim_sha256'],registry=current)
    candidate,_,_=candidate_artifacts(root,shared,image,environment,output/'repair-candidate',repair_request=request)
    public=registry.Registry(image,executable,output/'repair-public-registry')
    pulled=public.public_pull(output/'repair-public-pull',image['image_digest'])
    original=comparison_source(root,image['source_revision'],output)
    qualify_public(root,shared,image,output,pulled,environment,source_root=original)
    final=validate_live(session.observe(fresh=True),request)
    mapping_recovery.verify_report(final.get('repair'),request)
    require(final['claim_sha256']==verified['claim_sha256'] and build.admit_source(root,code)==before,
            'repair source or current claim changed during public image qualification')
    current=authenticated.read(output/'repair-final-registry')
    promotion.verify_receipt(receipt,request=image,expected_publisher=known['original_publisher'],
        claim_sha256=known['original_claim_sha256'],registry=current)
    released=mapping.create(candidate,pulled['graph'],publisher_identity={**candidate['producer'],
        'run_id':known['original_publisher']['run_id'],'attempt':1},registry=current)
    require(evidence.sha256(evidence.canonical(released))==known['mapping_sha256'],
            'fresh qualification cannot replace the recorded immutable mapping bytes')
    target=layout.fresh_directory(output/'release')
    store(target/'mapping.json',released)
    store(target/'source-inputs.json',census.observe(root,request['repository'],request['signer_revision'],
        git=controller.git,capture=captured))
    return {'schema_version':1,'status':'verified','operation':'repair-mapping',
        'image_digest':image['image_digest'],'image_source_revision':image['source_revision'],
        'signer_revision':request['signer_revision'],'mapping_sha256':known['mapping_sha256'],
        'public_pull_verified':True,'executed_platforms':['linux/amd64'],
        'all_platforms_executed_by_this_job':False,'registry_writes':False,'rebuilt':False}


def github_write(guarded,environment,root,arguments):
    """Only this current admitted release job supplies the fixed GitHub write token."""
    token=environment.get('GH_TOKEN','')
    require(isinstance(token,str) and token,'explicit release job token is unavailable')
    child={key:value for key,value in environment.items() if key in {'PATH','LANG','LC_ALL'}}
    home=root/WORK/'mapping-gh-home'
    home.mkdir(parents=True,exist_ok=True,mode=0o700)
    require(home==home.resolve() and home.is_dir(),'mapping GitHub credential home is aliased')
    child.update(GH_TOKEN=token,GH_HOST='github.com',GH_PROMPT_DISABLED='1',HOME=str(home),GH_CONFIG_DIR=str(home/'config'))
    raw,error,status=build.run_bounded([guarded['gh'],*arguments],cwd=root,env=child,timeout=60)
    # Provider errors may contain signed URLs or reflected credentials. Retain only
    # counts and status; the public receipt never includes raw transport diagnostics.
    require(status==0 and len(raw)<=8*1024*1024,'immutable GitHub release write is unconfirmed; no automatic retry')
    return evidence.decode(raw) if arguments[0]=='api' and raw.strip() else None



def publish_mapping(root,shared,environment,*,guarded=None,session=None):
    """Publish immutable assets from a live source-bound mapping-only claim."""
    output=root/WORK
    if guarded is None:guarded=admission(root,shared,environment,output/'mapping-admission')
    request=guarded['request'];code=mapping_recovery.code_request(request)
    repair=mapping_recovery.recorded(request) if request['operation']=='repair-mapping' else None
    image=repair['original_request'] if repair is not None else request
    def observe():
        verified=(validate_live(session.observe(fresh=True),request) if session is not None
                  else live_claim(guarded,environment,output/('mapping-live-'+uuid.uuid4().hex)))
        if repair is not None:mapping_recovery.verify_report(verified.get('repair'),request)
        return verified
    verified=observe();before=build.admit_source(root,code)
    target=output/'release'
    require({path.name for path in target.iterdir()}=={'mapping.json','mapping.sigstore.json','source-inputs.json'},
            'release origin has an unexpected public member population')
    subject=captured(target/'mapping.json')[0];value=evidence.decode(subject)
    bundle=captured(target/'mapping.sigstore.json')[0]
    require(value.get('kind')==mapping.KIND and value.get('image_digest')==image['image_digest']
            and value.get('candidate_evidence_sha256')==image['candidate_evidence_sha256']
            and evidence.equal(value.get('subject'),{key:image[key] for key in evidence.SUBJECT_FIELDS})
            and subject==evidence.canonical(value) and len(bundle)>0,
            'signed mapping subject differs from the exact qualified image request')
    if repair is not None:
        require(evidence.sha256(subject)==repair['mapping_sha256'],
                'mapping repair cannot replace the original immutable subject')
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    route='repos/'+request['repository']
    def fresh():
        current=observe()
        require(current['claim_sha256']==verified['claim_sha256'] and build.admit_source(root,code)==before,
                'mapping source or live controller claim changed before asset publication')
        provider.current_source(api,code)
        return True
    def write(action,payload):
        if action=='upload-asset':
            return github_write(guarded,environment,root,['release','upload',payload['tag'],payload['path'],
                                '--repo',request['repository']])
        require(action in {'create-tag','create-release'},'unsupported mapping release write')
        path=output/('mapping-'+action+'-request.json');store(path,payload)
        suffix='/git/refs' if action=='create-tag' else '/releases'
        return github_write(guarded,environment,root,['api','--hostname','github.com','--method','POST',
                            route+suffix,'--input',str(path)])
    fresh()
    result=release_assets.publish(image,subject,bundle,run=guarded['publisher_run_id'],
        attempt=guarded['publisher_attempt'],output=output/'mapping-assets',read=api.request,write=write,fresh=fresh,
        expected_release_id=repair['release_id'] if repair is not None else None,allow_create=repair is None)
    fresh()
    return result
