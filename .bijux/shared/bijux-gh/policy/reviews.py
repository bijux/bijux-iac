"""Evaluate complete current-head human review evidence without candidate checkout."""
from __future__ import annotations
import datetime
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.request
import urllib.parse

OWNER_ID=222414480
OWNER_LOGIN='bijux'
SELF_SIGNOFF_LABEL='owner-self-signoff'
MAX_PAGES=10
PAGE_SIZE=100
DECISIVE={'APPROVED','CHANGES_REQUESTED','DISMISSED'}
STATES=DECISIVE|{'COMMENTED','PENDING'}


def require(condition,message):
    if not condition:raise ValueError(message)


def positive(value):return type(value) is int and value>0


def human(user):
    return (isinstance(user,dict) and user.get('type')=='User' and positive(user.get('id'))
            and isinstance(user.get('login'),str) and 0<len(user['login'])<=256)


def owner(user):
    return human(user) and user['id']==OWNER_ID and user.get('login')==OWNER_LOGIN


def timestamp(value):
    require(isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',value),
            'Native review timestamp is unavailable')
    return datetime.datetime.fromisoformat(value.replace('Z','+00:00'))


def review_projection(rows,expected):
    require(isinstance(rows,list) and isinstance(expected,list) and len(rows)<=MAX_PAGES*PAGE_SIZE,
            'Complete bounded review population is unavailable')
    require(all(isinstance(row,dict) and positive(row.get('id')) and isinstance(row.get('node_id'),str)
                and row['node_id'] and row.get('state') in STATES for row in rows),
            'Native review identity or decisive state is unavailable')
    require(len({row['id'] for row in rows})==len(rows)
            and len({row['node_id'] for row in rows})==len(rows),'Duplicate native review member')
    require(all(isinstance(row,dict) and positive(row.get('id')) and isinstance(row.get('node_id'),str)
                and row['node_id'] for row in expected)
            and len({row['id'] for row in expected})==len(expected)
            and {(row['id'],row['node_id']) for row in rows}=={(row['id'],row['node_id']) for row in expected},
            'Native reviews differ from independent expected review IDs')
    result=[]
    for row in rows:
        require(isinstance(row.get('user'),dict),'Native review author is unavailable')
        if row['state']=='PENDING':continue
        timestamp(row.get('submitted_at'))
        result.append({key:row.get(key) for key in ('id','node_id','user','state','commit_id','submitted_at')})
    return sorted(result,key=lambda row:(timestamp(row['submitted_at']),row['id']))


def pull_projection(pr):
    require(isinstance(pr,dict) and positive(pr.get('number')) and human(pr.get('user'))
            and pr.get('state')=='open' and pr.get('draft') is False,
            'An open nondraft human pull request is required')
    require(isinstance(pr.get('head'),dict) and isinstance(pr.get('base'),dict),
            'Current pull request source relationship is unavailable')
    result={key:pr[key] for key in ('number','state','draft')}
    result['user']={key:pr['user'][key] for key in ('id','login','type')}
    for role in ('head','base'):
        row=pr[role]
        require(isinstance(row.get('sha'),str) and re.fullmatch(r'[a-f0-9]{40}',row['sha'])
                and isinstance(row.get('repo'),dict) and positive(row['repo'].get('id'))
                and isinstance(row.get('ref'),str) and row['ref'],
                'Current pull request immutable source is unavailable')
        result[role]={'sha':row['sha'],'ref':row['ref'],'repository_id':row['repo']['id']}
    labels=pr.get('labels')
    require(isinstance(labels,list) and all(isinstance(row,dict) and isinstance(row.get('name'),str) for row in labels),
            'Current pull request labels are unavailable')
    result['labels']=sorted(row['name'] for row in labels)
    return result


def member_population(rows,expected,*,numeric=True):
    require(isinstance(rows,list) and isinstance(expected,list) and len(rows)<=MAX_PAGES*PAGE_SIZE,
            'Complete independent member population is unavailable')
    require(all(isinstance(row,dict) and isinstance(row.get('node_id'),str) and row['node_id']
                and (not numeric or positive(row.get('id'))) for row in rows+expected)
            and len({row['node_id'] for row in rows})==len(rows)
            and len({row['node_id'] for row in expected})==len(expected)
            and {row['node_id'] for row in rows}=={row['node_id'] for row in expected}
            and (not numeric or (len({row['id'] for row in rows})==len(rows)
                and {(row['id'],row['node_id']) for row in rows}=={(row['id'],row['node_id']) for row in expected})),
            'Native population differs from independent expected member IDs')


def self_signoff(pr,comments,events,expected_comments,expected_events):
    member_population(comments,expected_comments)
    require(isinstance(events,list) and all(isinstance(row,dict) for row in events),'Label event population is unavailable')
    member_population([row for row in events if row.get('event') in {'labeled','unlabeled'}],expected_events,numeric=False)
    require(SELF_SIGNOFF_LABEL in pr['labels'],'Owner self-signoff label is absent')
    label_events=[row for row in events if row.get('event') in {'labeled','unlabeled'}
                  and isinstance(row.get('label'),dict) and row['label'].get('name')==SELF_SIGNOFF_LABEL]
    require(label_events and all(positive(row.get('id')) for row in label_events)
            and len({row['id'] for row in label_events})==len(label_events),
            'Complete owner self-signoff label history is unavailable')
    latest=max(label_events,key=lambda row:(timestamp(row.get('created_at')),row['id']))
    require(latest['event']=='labeled' and owner(latest.get('actor')),
            'Latest self-signoff label must be explicitly applied by the human owner')
    decisions=[]
    for row in comments:
        if not owner(row.get('user')):continue
        require(positive(row.get('id')),'Native owner comment identity is unavailable')
        body=row.get('body','').strip()
        match=re.fullmatch(r'(owner-self-signoff|revoke-owner-self-signoff): ([a-f0-9]{40})',body)
        if match and match[2]==pr['head']['sha']:
            provenance=next(item for item in expected_comments if item['id']==row['id'])
            require(provenance.get('edit_history_clear') is True
                    and row.get('updated_at')==row.get('created_at')
                    and row.get('performed_via_github_app') is None,
                    'Edited or application-authored self-signoff cannot authenticate the owner')
            decisions.append((timestamp(row.get('created_at')),row['id'],match[1]))
    require(decisions and max(decisions)[2]=='owner-self-signoff',
            'Owner requires an unedited explicit current-head self-signoff comment')
    return {'kind':'owner-self-signoff','comment_id':max(decisions)[1],'label_event_id':latest['id']}


def evaluate(pr,reviews,expected_reviews,*,comments=None,events=None,expected_comments=None,expected_events=None):
    current=pull_projection(pr)
    ordered=review_projection(reviews,expected_reviews)
    if owner(current['user']):
        decision=self_signoff(current,comments,events,expected_comments,expected_events)
    else:
        decisive=[row for row in ordered if owner(row['user']) and row['state'] in DECISIVE]
        require(decisive and decisive[-1]['state']=='APPROVED',
                'Current human owner approval is absent or revoked')
        review=decisive[-1]
        require(review.get('commit_id')==current['head']['sha'],'Owner approval belongs to a stale pull request head')
        decision={'kind':'independent-owner-review','review_id':review['id']}
    return {'schema_version':1,'role':'review-decision','status':'passed',
            'pull_request':current,'head_sha':current['head']['sha'],
            'decision':decision,'expected_review_ids':sorted(row['id'] for row in expected_reviews)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Review API redirect is unavailable evidence')


class API:
    def __init__(self,repository,token):
        require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository),'Native repository path is invalid')
        require(isinstance(token,str) and token,'Read-only review API token is unavailable')
        self.repository=repository;self.token=token;self.requests=0;self.bytes=0;self.started=time.monotonic()
        self.opener=urllib.request.build_opener(NoRedirect())

    def request(self,path,query=None):
        require(self.requests<40 and time.monotonic()-self.started<60,'Review family observation budget exhausted')
        parsed=urllib.parse.urlsplit(path)
        require(not parsed.scheme and not parsed.netloc and not parsed.fragment
                and not any(char in path for char in ('%','\\','\n','\r'))
                and (not parsed.query or re.fullmatch(r'per_page=100&page=[1-9][0-9]*',parsed.query))
                and re.fullmatch(r'/graphql|/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(pulls|issues)/[1-9][0-9]*(/(reviews|comments|events))?',parsed.path)
                and (query is None or path=='/graphql'),
                'Review API path must use the fixed trusted origin')
        url='https://api.github.com'+path
        self.requests+=1
        request=urllib.request.Request(url,data=json.dumps(query).encode() if query else None,
            headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json',
                     'X-GitHub-Api-Version':'2022-11-28','Content-Type':'application/json'})
        with self.opener.open(request,timeout=min(15,max(1,60-(time.monotonic()-self.started)))) as response:
            require(response.status==200 and response.geturl()==url,'Review API response origin changed')
            data=response.read(1024*1024+1)
        self.bytes+=len(data)
        require(len(data)<=1024*1024 and self.bytes<=16*1024*1024
                and time.monotonic()-self.started<60,'Review family response budget exhausted')
        def unique(pairs):
            result={}
            for key,value in pairs:
                require(key not in result,'Duplicate review API JSON key');result[key]=value
            return result
        return json.loads(data,object_pairs_hook=unique)

    def rest(self,suffix):return self.request('/repos/'+self.repository+suffix)

    def pages(self,suffix):
        rows=[]
        for page in range(1,MAX_PAGES+1):
            # Fixed query construction is internal; callers cannot supply URLs or redirects.
            path='/repos/'+self.repository+suffix
            require('?' not in path and '#' not in path,'Review collection path is invalid')
            # Percent-encoded separators would change native route meaning.
            require(re.fullmatch(r'/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(pulls|issues)/[1-9][0-9]*/(reviews|comments|events)',path),
                    'Review collection route is unavailable')
            value=self.collection(path,page)
            require(isinstance(value,list) and len(value)<=PAGE_SIZE,'Review collection page is incomplete')
            rows.extend(value)
            if len(value)<PAGE_SIZE:return rows
        raise ValueError('Review collection page budget exhausted')

    def collection(self,path,page):
        # The low-level method only permits fixed internal query parameters.
        return self.request(path+'?per_page='+str(PAGE_SIZE)+'&page='+str(page))

    def census(self,number,connection="reviews"):
        owner_name,repo_name=self.repository.split('/')
        cursor=None;seen=set();rows=[];total=None
        require(connection in {'reviews','comments','timelineItems'},'Unsupported independent review census')
        selection=('timelineItems(itemTypes:[LABELED_EVENT,UNLABELED_EVENT],first:100,after:$after)'
                   if connection=='timelineItems' else connection+'(first:100,after:$after)')
        fields='__typename ...on Node{id}' if connection=='timelineItems' else 'id fullDatabaseId'
        if connection=='comments':fields+=' lastEditedAt editor{__typename} includesCreatedEdit createdViaEmail'
        query='query($owner:String!,$name:String!,$number:Int!,$after:String){repository(owner:$owner,name:$name){pullRequest(number:$number){'+selection+'{totalCount nodes{'+fields+'} pageInfo{hasNextPage endCursor}}}}}'
        for _ in range(MAX_PAGES):
            data=self.request('/graphql',{'query':query,'variables':dict(owner=owner_name,name=repo_name,number=number,after=cursor)})
            require(isinstance(data,dict) and not data.get('errors'),'Independent review census is incomplete')
            value=data.get('data')
            for key in ('repository','pullRequest',connection):
                require(isinstance(value,dict) and key in value,'Independent review census is unavailable')
                value=value[key]
            require(isinstance(value,dict),'Independent review census is unavailable')
            count,nodes,info=value.get('totalCount'),value.get('nodes'),value.get('pageInfo')
            require(type(count) is int and 0<=count<=MAX_PAGES*PAGE_SIZE
                    and (total is None or count==total) and isinstance(nodes,list) and len(nodes)<=PAGE_SIZE
                    and isinstance(info,dict) and type(info.get('hasNextPage')) is bool,
                    'Independent review census population changed')
            total=count
            for row in nodes:
                require(isinstance(row,dict) and isinstance(row.get('id'),str) and row['id'] not in seen
                        and (connection=='timelineItems' or (isinstance(row.get('fullDatabaseId'),str)
                            and re.fullmatch(r'[1-9][0-9]*',row['fullDatabaseId']))),
                        'Independent review census member is unavailable or duplicated')
                seen.add(row['id'])
                if connection=='timelineItems':
                    require(row.get('__typename') in {'LabeledEvent','UnlabeledEvent'},
                            'Label census returned an unrelated timeline node')
                member={'node_id':row['id'],'node_type':row['__typename']} if connection=='timelineItems' else {'id':int(row['fullDatabaseId']),'node_id':row['id']}
                if connection=='comments':
                    require(all(key in row for key in ('lastEditedAt','editor','includesCreatedEdit','createdViaEmail')),
                            'Independent comment edit provenance is unavailable')
                    member['edit_history_clear']=(row['lastEditedAt'] is None and row['editor'] is None
                        and row['includesCreatedEdit'] is False and row['createdViaEmail'] is False)
                rows.append(member)
            if not info['hasNextPage']:
                # GitHub reports the global timeline count even for itemTypes,
                # and inline-only reviews can be absent from that connection.
                # Complete selected pagination and exact independent REST label
                # IDs establish label history; all reviews have their own census.
                require(len(rows)<=total if connection=='timelineItems' else len(rows)==total,
                        'Independent review census omitted a member')
                return rows
            require(len(nodes)==PAGE_SIZE and isinstance(info.get('endCursor'),str)
                    and info['endCursor'] and info['endCursor']!=cursor,'Independent review census cursor is incomplete')
            cursor=info['endCursor']
        raise ValueError('Independent review census page budget exhausted')


def observe(api,number,repository_id):
    def snapshot():
        pr=api.rest('/pulls/'+str(number))
        require(pr.get('base',{}).get('repo',{}).get('id')==repository_id,'Review repository numeric identity changed')
        reviews=api.pages('/pulls/'+str(number)+'/reviews');expected=api.census(number)
        comments=api.pages('/issues/'+str(number)+'/comments') if owner(pr.get('user')) else []
        events=api.pages('/issues/'+str(number)+'/events') if owner(pr.get('user')) else []
        expected_comments=api.census(number,'comments') if owner(pr.get('user')) else []
        expected_events=api.census(number,'timelineItems') if owner(pr.get('user')) else []
        decision=evaluate(pr,reviews,expected,comments=comments,events=events,
                          expected_comments=expected_comments,expected_events=expected_events)
        require(pull_projection(api.rest('/pulls/'+str(number)))==decision['pull_request'],
                'Pull request head or labels changed during review collection')
        return decision,review_projection(reviews,expected),comments,events
    before=snapshot();after=snapshot()
    require(before==after,'Pull request head reviews or self-signoff changed during observation')
    return before[0]


def main():
    try:
        require(os.environ.get('GH_EVENT_NAME') in {'pull_request_target','pull_request_review'},'Unsupported review event role')
        event=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
        pr=event.get('pull_request')
        require(isinstance(pr,dict) and positive(pr.get('number')),'Current pull request event payload is unavailable')
        identity=os.environ.get('GITHUB_REPOSITORY_ID','')
        require(re.fullmatch(r'[1-9][0-9]*',identity),'Numeric review repository identity is unavailable')
        decision=observe(API(os.environ['GH_REPOSITORY'],os.environ['GH_TOKEN']),pr['number'],int(identity))
        require(pr.get('head',{}).get('sha')==decision['head_sha'],
                'Event pull request head changed before the fresh review decision')
        print(json.dumps(decision,sort_keys=True))
        return 0
    except (ValueError,KeyError,OSError):
        print('Current-head review evidence is unavailable or does not qualify.',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
