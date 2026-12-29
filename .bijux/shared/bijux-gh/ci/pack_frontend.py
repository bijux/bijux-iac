"""Retain existing complete browser-case validation as bounded data for the native report."""
from __future__ import annotations
import json
import base64
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'bijux-ci'))
from bijux_ci.reporting.browser import aggregate
from bijux_ci.contracts.discovery import require

ROOT=Path.cwd().resolve()


def load(path):
    require(path.is_file() and not any(parent.is_symlink() for parent in (path,*path.parents)) and path.stat().st_size<=16*1024*1024,'Bounded ordinary frontend evidence is required')
    return json.loads(path.read_bytes())


def inventory_paths(directory,suites):
    # The producer owns both listed case data and its Playwright source contract.
    expected={suite+suffix for suite in suites for suffix in ('.json','.json.contract.json')}
    paths={path.name:path for path in directory.glob('*.json')}
    require(set(paths)==expected,'Complete independent browser and persisted inventory population is required')
    return {suite:paths[suite+'.json'] for suite in suites}


def load_inventory(path):
    value=load(path);contract=load(path.with_name(path.name+'.contract.json'))
    projects=value['canonical_projects']
    require(contract.get('assignedShard') is False
            and contract.get('scope','generated_frontend')==value['qualification_scope']
            and contract.get('canonicalProjects')==projects
            and contract.get('requiredProjects')==[row['name'] for row in projects],
            'Inventory differs from its complete unsharded producer source contract')
    return value


def compact_report(row):
    # The complete source identity is shared once; full fixture manifests stay in
    # the original shard archive and are not inputs to case/JUnit reconciliation.
    return {key:value for key,value in row.items() if key not in {'source_identity','source'}}


def collect_shards(directory):
    reports=[];junit={};physical=set()
    for path in sorted(directory.rglob('qualification.json')):
        row=load(path);relative=row['junit']['path']
        require(isinstance(relative,str) and Path(relative).name==relative and relative not in {'.','..'},
                'JUnit evidence must be an ordinary file owned by its exact shard')
        source=path.parent/relative
        require(source.is_file() and not any(parent.is_symlink() for parent in (source,*source.parents))
                and source.stat().st_size<=16*1024*1024,'Actual shard JUnit bytes are missing or aliased')
        metadata=source.stat();member=(metadata.st_dev,metadata.st_ino)
        require(member not in physical,'One physical JUnit member cannot represent multiple shards')
        physical.add(member)
        identity=source.relative_to(ROOT).as_posix();junit[identity]=source.read_bytes();row['junit']['path']=identity;reports.append(row)
    return reports,junit


def main():
    artifacts=ROOT/'artifacts/bijux-docs'
    registry=load(ROOT/'tests/bijux-docs/execution/browser_partitions.json')
    suites={row['suite'] for rows in registry['groups'].values() for row in rows}
    paths=inventory_paths(artifacts/'inventories',suites|{'persisted-reader-history'})
    inventories=[load_inventory(paths[name]) for name in sorted(suites)]
    reports,junit=collect_shards(artifacts/'shards')
    result=aggregate(inventories,reports,junit_bytes=lambda name:junit[name])
    navigation=load(artifacts/'navigation-qualification.json')
    require(navigation.get('status')=='passed' and navigation.get('source_identity')==result['source_identity'],
            'Source-owned navigation and renderer/control aggregate is unavailable')
    controls={key:value for key,value in navigation.items() if key not in {'source_identity','inputs'}}
    require('_verification' not in controls,'Producer controls cannot replace their independent evidence classification')
    controls['_verification']='producer-asserted-unverified'
    result['owned_controls']=controls
    compact={'source_identity':result['source_identity'],
        'inventories':[{key:value for key,value in row.items() if key!='source_identity'} for row in inventories],
        'reports':[compact_report(row) for row in reports],
        'junit':{name:base64.b64encode(body).decode('ascii') for name,body in junit.items()}}
    output=ROOT/'artifacts/ci/frontend-coverage.json';output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:stream.write(json.dumps(result,separators=(',',':'))+'\n')
    with output.with_name('frontend-inputs.json').open('x') as stream:stream.write(json.dumps(compact,separators=(',',':'))+'\n')


if __name__=='__main__':main()
