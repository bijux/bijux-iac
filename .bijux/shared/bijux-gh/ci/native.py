"""Read complete native GitHub populations with one fixed-origin observation budget."""
from __future__ import annotations
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request


def require(condition,message):
    if not condition:raise ValueError(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


class NativeAPI:
    def __init__(self,repository,token,*,requests=40,seconds=180,bytes_limit=64*1024*1024):
        require(isinstance(repository,str) and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository),
                'Native repository route is invalid')
        require(isinstance(token,str) and token,'Explicit read-only native token is unavailable')
        self.repository=repository;self.token=token;self.request_limit=requests;self.seconds=seconds;self.bytes_limit=bytes_limit
        self.requests=0;self.bytes=0;self.started=time.monotonic();self.paths=[]
        self.opener=urllib.request.build_opener(NoRedirect())

    def reserve(self,count=0):
        require(self.requests<self.request_limit and self.bytes+count<=self.bytes_limit
                and time.monotonic()-self.started<self.seconds,'Native family observation budget exhausted')
        self.requests+=1

    def reserve_expansion(self,count):
        require(type(count) is int and count>=0 and self.bytes+count<=self.bytes_limit
                and time.monotonic()-self.started<self.seconds,'Native artifact expansion exceeds family budget')
        self.bytes+=count

    def request(self,suffix,*,maximum=8*1024*1024,binary=False,redirect=False):
        parsed=urllib.parse.urlsplit(suffix)
        require(isinstance(suffix,str) and not parsed.scheme and not parsed.netloc and not parsed.fragment
                and (suffix=='' or suffix.startswith('/')) and not any(char in suffix for char in ('\\','\n','\r','%'))
                and all((key=='per_page' and value=='100') or (key=='page' and re.fullmatch(r'[1-9][0-9]*',value))
                        or (key=='filter' and value=='all') for key,value in urllib.parse.parse_qsl(parsed.query))
                and all(part not in {'.','..'} for part in parsed.path.split('/')),
                'Native request must use fixed repository paths and bounded internal query parameters')
        url='https://api.github.com/repos/'+self.repository+suffix
        self.reserve();self.paths.append(parsed.path)
        request=urllib.request.Request(url,headers={'Authorization':'Bearer '+self.token,
            'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','Cache-Control':'no-cache'})
        try:
            response=self.opener.open(request,timeout=min(30,max(1,self.seconds-(time.monotonic()-self.started))))
        except urllib.error.HTTPError as error:
            require(redirect and error.code==302,'Native response is unavailable')
            location=error.headers.get('Location','');error.close();target=urllib.parse.urlsplit(location)
            require(target.scheme=='https' and not target.username and not target.password and target.port is None
                    and target.hostname is not None and re.fullmatch(r'productionresultssa[0-9]+\.blob\.core\.windows\.net',target.hostname),
                    'Native artifact redirect left the qualified fixed storage origins')
            self.reserve()
            # Signed storage URLs remain private in memory. No repository bearer token follows them.
            try:
                response=self.opener.open(urllib.request.Request(location),timeout=min(30,max(1,self.seconds-(time.monotonic()-self.started))))
            except (urllib.error.URLError,TimeoutError,OSError):
                raise ValueError('Native artifact storage is unavailable') from None
        except (urllib.error.URLError,TimeoutError,OSError):
            raise ValueError('Native API observation is unavailable') from None
        try:
            with response:
                require(response.status==200,'Native response is unavailable')
                data=response.read(maximum+1)
        except (urllib.error.URLError,TimeoutError,OSError):
            raise ValueError('Native response body is unavailable') from None
        self.bytes+=len(data)
        require(len(data)<=maximum and self.bytes<=self.bytes_limit
                and time.monotonic()-self.started<self.seconds,'Native response exceeded the family byte/time budget')
        if binary:return data
        def unique(pairs):
            value={}
            for key,item in pairs:
                require(key not in value,'Duplicate native response JSON key');value[key]=item
            return value
        return json.loads(data,object_pairs_hook=unique)

    def pages(self,suffix,collection):
        require('?' not in suffix,'Native collection query is source-owned')
        result=[];total=None;seen=set()
        for page in range(1,11):
            extra='&filter=all' if collection=='check_runs' else ''
            data=self.request(suffix+'?per_page=100&page='+str(page)+extra)
            require(isinstance(data,dict) and type(data.get('total_count')) is int
                    and 0<=data['total_count']<=1000 and (total is None or total==data['total_count'])
                    and isinstance(data.get(collection),list) and len(data[collection])<=100,
                    'Native collection page or stable total is unavailable')
            total=data['total_count']
            for row in data[collection]:
                require(isinstance(row,dict) and type(row.get('id')) is int and row['id']>0 and row['id'] not in seen,
                        'Native collection omitted or duplicated a page member')
                seen.add(row['id']);result.append(row)
            if len(result)==total:
                return {'total_count':total,collection:result}
            require(len(data[collection])==100 and len(result)<total,'Native collection is incomplete')
        raise ValueError('Native collection page budget exhausted')

    def snapshot(self,run_id):
        require(type(run_id) is int and run_id>0,'Exact native run ID is required')
        repository=self.request('');run=self.request('/actions/runs/'+str(run_id))
        require(type(run.get('run_attempt')) is int and run['run_attempt']>0
                and type(run.get('check_suite_id')) is int and run['check_suite_id']>0,'Current native attempt or suite is unavailable')
        frame=self.request('/actions/runs/'+str(run_id)+'/attempts/'+str(run['run_attempt']))
        jobs=self.pages('/actions/runs/'+str(run_id)+'/attempts/'+str(run['run_attempt'])+'/jobs','jobs')
        checks=self.pages('/check-suites/'+str(run['check_suite_id'])+'/check-runs','check_runs')
        final=self.request('/actions/runs/'+str(run_id))
        require(all(final.get(key)==run.get(key) for key in ('id','run_attempt','head_sha','event','path','workflow_id','check_suite_id')),
                'Current native run or highest attempt changed during collection')
        return {'repository':repository,'run':run,'attempt':frame,'jobs':jobs,'checks':checks}

    def artifact(self,artifact_id,*,run,name,observed_metadata=None):
        """Bind an observed complete listing row or fresh metadata to the exact ZIP."""
        require(type(artifact_id) is int and artifact_id>0,'Explicit native artifact ID is required')
        meta=self.request('/actions/artifacts/'+str(artifact_id)) if observed_metadata is None else observed_metadata
        require(isinstance(meta,dict) and isinstance(meta.get('workflow_run'),dict),
                'Complete observed artifact metadata is unavailable')
        owner=meta['workflow_run']
        require(type(meta.get('id')) is int and meta.get('id')==artifact_id and meta.get('name')==name and meta.get('expired') is False
                and owner.get('id')==run['id'] and owner.get('repository_id')==run['repository']['id']
                and owner.get('head_sha')==run['head_sha'] and isinstance(meta.get('digest'),str)
                and re.fullmatch(r'sha256:[a-f0-9]{64}',meta['digest']),
                'Artifact native repository run source digest or explicit identity differs')
        data=self.request('/actions/artifacts/'+str(artifact_id)+'/zip',maximum=32*1024*1024,binary=True,redirect=True)
        require(hashlib.sha256(data).hexdigest()==meta['digest'][7:],'Physical artifact bytes differ from native metadata')
        return meta,data

    def observation(self):
        return {'requests':self.requests,'request_limit':self.request_limit,'bytes':self.bytes,'byte_limit':self.bytes_limit,
                'seconds':time.monotonic()-self.started,'second_limit':self.seconds,'paths':list(self.paths)}
