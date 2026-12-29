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

from . import bootstrap, build, census, contracts, controller, evidence, layout, local_image, mapping, oci, promotion, provider, qualification, registry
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


def candidate_artifacts(root,shared,request,environment,output):
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    provider.current_source(api,request)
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
    provider.current_source(api,request)
    return candidate,image,graph


def tool(root):
    return registry.approved_tool().install(root/WORK/'tools/oras')


def promote(root,shared,environment,*,guarded,session):
    output=root/WORK
    request=guarded['request'];build.admit_source(root,request)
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


def source_observer(root,shared,request,output):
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
    embedded=comparison_source(root,request['source_revision'],output) if owned['profile']=='standards' else None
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


def verify_release(root,shared,environment,*,guarded=None,session=None):
    """A fresh credential-free pull executes the final digest on native AMD64."""
    output=root/WORK
    require(guarded is not None and session is not None,'release verification requires a live owned claim session')
    request=guarded['request'];build.admit_source(root,request)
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
    public_layout=Path(pulled['layout'])
    clean={key:value for key,value in environment.items() if key in {'PATH','LANG','LC_ALL'}}
    def import_command(name,argv):
        raw,error,status=build.run_bounded(argv,cwd=root,env=clean,timeout=180)
        (output/('public-'+name+'.stdout')).write_bytes(raw);(output/('public-'+name+'.stderr')).write_bytes(error)
        require(status==0,'fresh anonymous final image could not be loaded; no release mapping admitted')
        return raw
    execution_images=local_image.load(public_layout,pulled['graph'],['linux/amd64'],output/'public-image.tar',
                                       engine='docker',run=import_command)
    version,observe=source_observer(root,shared,request,output)
    owned=contracts.profile(request['repository'])
    licences={name:hashlib.sha256(captured(root/Path(name).name)[0]).hexdigest() for name in owned['license_paths']}
    qualified=qualification.qualify_layout(public_layout,expected_repository=request['repository'],
        expected_source=request['source_revision'],expected_version=request['version'],expected_platforms=contracts.PLATFORMS,
        expected_index=request['image_digest'],execution_platforms=['linux/amd64'],source_version=version,
        license_hashes=licences,output=output/'public-qualification',source_observe=observe,execution_images=execution_images)
    require(qualified.get('status')=='partial' and qualified.get('all_platforms_executed') is False and qualified.get('source_plan_parity_verified') is True
            and qualified.get('executed_platforms')==['linux/amd64'],
            'fresh public final digest failed native AMD64 source parity')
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


def release_listing(api):
    rows=[];seen=set()
    for page in range(1,11):
        values=api.request('/releases?per_page=100&page='+str(page))
        require(isinstance(values,list) and len(values)<=100,'complete release catalogue is unavailable')
        for value in values:
            require(isinstance(value,dict) and type(value.get('id')) is int and value['id']>0 and value['id'] not in seen,
                    'release catalogue repeats or omits identity')
            seen.add(value['id']);rows.append(value)
        if len(values)<100:return rows
    raise ValueError('release catalogue exceeds its bounded admission population')


def asset_listing(api,release_id):
    rows=[];seen=set()
    for page in range(1,11):
        values=api.request('/releases/'+str(release_id)+'/assets?per_page=100&page='+str(page))
        require(isinstance(values,list) and len(values)<=100,'complete release asset catalogue is unavailable')
        for value in values:
            require(isinstance(value,dict) and type(value.get('id')) is int and value['id']>0 and value['id'] not in seen,
                    'release asset catalogue repeats or omits identity')
            seen.add(value['id']);rows.append(value)
        if len(values)<100:return rows
    raise ValueError('release asset population exceeds its bound')


def publish_mapping(root,shared,environment,*,guarded=None,session=None):
    """Publish immutable mapping bytes and an attempt-specific signature asset."""
    output=root/WORK
    if guarded is None:guarded=admission(root,shared,environment,output/'mapping-admission')
    def observe(name):
        return validate_live(session.observe(fresh=True),guarded['request']) if session is not None else live_claim(guarded,environment,output/name)
    request=guarded['request']
    verified=observe('mapping-claim')
    build.admit_source(root,request)
    target=output/'release'
    require({path.name for path in target.iterdir()}=={'mapping.json','mapping.sigstore.json','source-inputs.json'},
            'release origin has an unexpected public member population')
    subject=captured(target/'mapping.json')[0];value=evidence.decode(subject)
    bundle=captured(target/'mapping.sigstore.json')[0]
    require(value.get('kind')==mapping.KIND and value.get('image_digest')==request['image_digest']
            and value.get('candidate_evidence_sha256')==request['candidate_evidence_sha256']
            and evidence.equal(value.get('subject'),{key:request[key] for key in evidence.SUBJECT_FIELDS})
            and subject==evidence.canonical(value) and len(bundle)>0,
            'signed mapping subject differs from the exact qualified image request')
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    provider.current_source(api,request)
    tag=mapping.release_tag(request['version']);route='repos/'+request['repository']
    refs=api.request('/git/matching-refs/tags/'+tag)
    require(isinstance(refs,list),'complete mapping tag observation is unavailable')
    exact=[row for row in refs if row.get('ref')=='refs/tags/'+tag]
    require(len(exact)<=1,'mapping tag is ambiguous')
    if exact:
        require(exact[0].get('object',{}).get('type')=='commit'
                and exact[0]['object'].get('sha')==request['source_revision'],
                'immutable mapping tag already belongs to another source')
    else:
        path=output/'mapping-tag-request.json';store(path,{'ref':'refs/tags/'+tag,'sha':request['source_revision']})
        observe('mapping-before-tag')
        github_write(guarded,environment,root,['api','--hostname','github.com','--method','POST',route+'/git/refs','--input',str(path)])
    releases=[row for row in release_listing(api) if row.get('tag_name')==tag]
    require(len(releases)<=1,'mapping release tag has duplicate releases')
    if not releases:
        path=output/'mapping-release-request.json'
        store(path,{'tag_name':tag,'target_commitish':request['source_revision'],'name':'Foundation executable image '+request['version'],
            'body':'Immutable executable image mapping. OCI/tool version '+request['release_tag']+'.',
            'draft':False,'prerelease':False,'make_latest':'false'})
        observe('mapping-before-release')
        github_write(guarded,environment,root,['api','--hostname','github.com','--method','POST',route+'/releases','--input',str(path)])
        releases=[row for row in release_listing(api) if row.get('tag_name')==tag]
    require(len(releases)==1 and releases[0].get('draft') is False and releases[0].get('prerelease') is False,
            'mapping release creation is unconfirmed or not public')
    release_id=releases[0]['id'];names=mapping.asset_names(request['version'],run=guarded['publisher_run_id'],attempt=guarded['publisher_attempt'])
    assets_dir=layout.fresh_directory(output/'mapping-assets')
    for kind,body in [('mapping',subject),('bundle',bundle)]:
        name=names[kind];path=assets_dir/name
        with path.open('xb') as stream:stream.write(body)
        matches=[row for row in asset_listing(api,release_id) if row.get('name')==name]
        require(len(matches)<=1,'immutable mapping asset has duplicate provider identities')
        if matches:
            require(matches[0].get('size')==len(body) and matches[0].get('digest')=='sha256:'+hashlib.sha256(body).hexdigest(),
                    'immutable mapping asset already has different or unverified bytes')
        else:
            observe('mapping-before-'+kind)
            github_write(guarded,environment,root,['release','upload',tag,str(path),'--repo',request['repository']])
            matches=[row for row in asset_listing(api,release_id) if row.get('name')==name]
            require(len(matches)==1 and matches[0].get('size')==len(body)
                    and matches[0].get('digest')=='sha256:'+hashlib.sha256(body).hexdigest(),
                    'immutable mapping upload readback is unknown; fresh protected recovery is required')
    provider.current_source(api,request)
    observe('mapping-final-claim')
    return {'schema_version':1,'status':'published','repository':request['repository'],'mapping_tag':tag,
        'mapping_sha256':hashlib.sha256(subject).hexdigest(),'bundle_sha256':hashlib.sha256(bundle).hexdigest(),
        'image_digest':request['image_digest'],'immutable_assets':names,'old_assets_replaced':False,
        'publisher_run_id':guarded['publisher_run_id'],'publisher_attempt':guarded['publisher_attempt']}
