"""Qualify only the parser and maintained verifier needed by image proofs."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import tarfile

from . import build, layout, trust


def require(condition,message):
    if not condition:raise ValueError(message)


def prepare(output, *, bootstrap=None, gh=None, offline=False):
    require(platform.system()=='Linux' and platform.machine() in {'x86_64','amd64'},
            'image origin verification requires its qualified Linux AMD64 control runner')
    if bootstrap is None:
        from bijux_ci.runtime import bootstrap
    output=layout.fresh_directory(output)
    roots=trust.materialize(output)
    gh=shutil.which(gh or 'gh')
    require(gh is not None,'maintained GitHub CLI is unavailable')
    environment={'PATH':'/usr/bin:/bin','HOME':str(output),'LANG':'C','LC_ALL':'C'}
    stdout,_,status=build.run_bounded([gh,'--version'],cwd=output,env=environment,timeout=15)
    require(status==0 and stdout.decode().splitlines()[0].startswith('gh version '+trust.VERIFIER_VERSION+' '),
            'maintained GitHub verifier version differs from accepted source')
    lock=bootstrap.read_lock();row=lock['tools']['ruby']
    archive=bootstrap.member(row,output/'supply',offline=offline)
    destination=output/'ruby';destination.mkdir()
    # member authenticates the complete official archive before parsing members.
    with tarfile.open(archive) as bundle:
        require(len(bundle.getmembers())<=100000,'qualified Ruby archive population is excessive')
        bundle.extractall(destination,filter='data')
    executable=destination/row['executable']
    require(executable.is_file() and executable.resolve().is_relative_to(destination.resolve())
            and hashlib.sha256(executable.resolve().read_bytes()).hexdigest()==row['executable_sha256']
            and bootstrap.tool_tree_digest(destination)==row['tree_sha256'],
            'qualified Ruby executable/library bytes differ before execution')
    parser_env=bootstrap.tool_environment('ruby',destination,row)
    parser_env.update(HOME=str(output),TMPDIR=str(output))
    stdout,_,status=build.run_bounded([str(executable),'--version'],cwd=output,env=parser_env,timeout=15)
    require(status==0 and stdout.decode().split()[1]=='3.3.12','qualified Ruby version differs')
    def parser(body):
        require(isinstance(body,bytes) and 0<len(body)<=1024*1024,'source YAML parser input exceeds its bound')
        # Input is supplied as a regular owning file; no unbounded stdin writer or
        # interpreter expression comes from candidate-controlled YAML.
        path=output/('source-'+hashlib.sha256(body).hexdigest()+'.yaml')
        if not path.exists():
            with path.open('xb') as stream:stream.write(body)
        else:
            require(path.read_bytes()==body,'retained structural parser input changed')
        command=[str(executable),'-ryaml','-rjson','-e',
            'abort "Ruby 3.3.12 required" unless RUBY_VERSION=="3.3.12"; puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0)),permitted_classes: [],aliases: false))',str(path)]
        raw,_,code=build.run_bounded(command,cwd=output,env=parser_env,timeout=10)
        require(code==0 and 0<len(raw)<=2*1024*1024,'qualified structural YAML parser failed or exceeded its bound')
        value=json.loads(raw)
        require(isinstance(value,dict),'workflow/action source is not a structural object')
        return value
    return {'gh':gh,'trusted_root':roots,'parser':parser,'ruby':str(executable),
            'ruby_archive_sha256':row['sha256'],'ruby_executable_sha256':row['executable_sha256'],
            'trust_root_sha256':trust.ROOT_SHA256,'verifier_version':trust.VERIFIER_VERSION,
            'environment':{'PATH':str(executable.parent)+os.pathsep+os.environ.get('PATH','/usr/bin:/bin'),
                           **{key:parser_env[key] for key in ('LD_LIBRARY_PATH','RUBYLIB','RUBYOPT')}}}
