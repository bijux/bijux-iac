"""Collect finite, repeated provider censuses without treating unavailable as empty."""
from __future__ import annotations
import copy
import time
import urllib.parse

from scripts.governance.transition.github.admission import canonical, require


def operator_census(broker):
    """Share the existing invocation deadline without changing census population caps."""
    from scripts.governance.transition.providers import InvocationBudget
    budget=getattr(broker,'execute',None)
    if isinstance(budget,InvocationBudget):
        reader=Census(broker,seconds=300,clock=budget.clock)
        reader.deadline=min(reader.deadline,budget.started+budget.seconds)
        return reader
    return Census(broker,seconds=300)


class Census:
    """Budget read invocations and decoded bytes; never follow a returned URL.

    The transport owns origin and credential confinement. These limits include
    every page and both independent observations made through this reader.
    """
    def __init__(self, broker, *, maximum_reads=160, maximum_bytes=32*1024*1024,
                 seconds=180, clock=time.monotonic):
        require(type(maximum_reads) is int and 0 < maximum_reads <= 200
                and type(maximum_bytes) is int and 0 < maximum_bytes <= 64*1024*1024
                and type(seconds) is int and 0 < seconds <= 300,
                'Finite census bounds are required')
        self.broker, self.clock = broker, clock
        self.deadline = clock()+seconds
        self.maximum_reads, self.maximum_bytes = maximum_reads, maximum_bytes
        self.reads, self.bytes = 0, 0

    def response(self, provider, path):
        require(self.clock() < self.deadline and self.reads < self.maximum_reads,
                'Provider census read or time budget exhausted')
        self.reads += 1
        result = self.broker.read_response(provider, path)
        self.bytes += len(canonical(result))
        require(self.bytes <= self.maximum_bytes and self.clock() < self.deadline,
                'Provider census byte or time budget exhausted')
        require(isinstance(result,dict) and set(result)=={'status','pagination','body'}
                and type(result['status']) is int and result['status']==200
                and isinstance(result['pagination'],dict),
                'Complete successful provider observation is unavailable')
        return result

    def read(self, provider, path):
        return self.response(provider,path)['body']

    def pages(self, provider, path, *, member=None, identity='id'):
        require(provider in {'github','gitlab'}, 'Unadmitted census provider')
        parsed=urllib.parse.urlsplit(path)
        query=dict(urllib.parse.parse_qsl(parsed.query,strict_parsing=True))
        require('page' not in query and 'per_page' not in query,
                'Census owns pagination parameters')
        collected=[]; seen=set(); total=None; page_count=None
        for page in range(1,11):
            suffix=urllib.parse.urlencode({**query,'per_page':100,'page':page})
            response=self.response(provider,parsed.path+'?'+suffix)
            body=response['body']; pagination=response['pagination']
            if member is not None:
                require(isinstance(body,dict) and member in body
                        and type(body.get('total_count')) is int and body['total_count']>=0,
                        'Provider collection total is unavailable')
                supplied=body['total_count']; rows=body[member]
            else:
                supplied=None; rows=body
            require(isinstance(rows,list) and len(rows)<=100
                    and all(isinstance(row,dict) for row in rows),
                    'Provider collection page is unavailable')
            if provider=='gitlab':
                navigation={'x-page','x-per-page','x-next-page','x-prev-page'}
                counts={'x-total','x-total-pages'}
                require(set(pagination) in (navigation,navigation|counts)
                        and type(pagination['x-page']) is int and pagination['x-page']==page
                        and type(pagination['x-per-page']) is int
                        and pagination['x-per-page']==100
                        and all(value is None or type(value) is int
                                for value in (pagination['x-next-page'],pagination['x-prev-page']))
                        and pagination['x-prev-page']==(page-1 if page>1 else None),
                        'Complete GitLab pagination evidence is unavailable')
                next_page=pagination['x-next-page']
                if counts<=set(pagination):
                    require(type(pagination['x-total']) is int and pagination['x-total']>=0
                            and type(pagination['x-total-pages']) is int
                            and pagination['x-total-pages']==max(1,(pagination['x-total']+99)//100),
                            'GitLab collection counts are invalid')
                    supplied=pagination['x-total'];current_pages=pagination['x-total-pages']
                    require(page_count in (None,current_pages),'Provider page count changed')
                    page_count=current_pages
                    require(next_page==(page+1 if page<page_count else None),
                            'GitLab pagination omitted its declared terminal page')
                else:
                    require(total is None and page_count is None,
                            'GitLab collection stopped supplying its declared total')
                    require(next_page in (None,page+1) and (next_page is not None or len(rows)<100),
                            'GitLab navigation lacks a short explicit terminal page')
            else:
                require(set(pagination)<={'link'}, 'Unexpected GitHub pagination evidence')
                links=pagination.get('link',[])
                require(isinstance(links,list)
                        and len({row.get('relation') for row in links})==len(links),
                        'Duplicate GitHub pagination relations')
                for row in links:
                    require(isinstance(row,dict) and set(row)=={'relation','page','per_page'}
                            and row['relation'] in {'first','last','next','prev'}
                            and type(row['page']) is int and row['page']>0
                            and row['per_page']==100, 'Malformed GitHub pagination evidence')
                    if row['relation']=='prev': require(row['page']==page-1,'Pagination loops backwards')
                    if row['relation']=='first': require(row['page']==1,'Pagination first page differs')
                    if row['relation']=='last': require(row['page']>=page,'Pagination last page regressed')
                next_page=next((row['page'] for row in links if row['relation']=='next'),None)
                require(next_page in (None,page+1),'GitHub pagination skipped or looped')
                last=next((row['page'] for row in links if row['relation']=='last'),None)
                require(last is None or ((next_page is not None)==(last>page)),
                        'GitHub terminal pagination contradicts its last page')
            if supplied is not None:
                require(total in (None,supplied),'Provider collection total changed')
                total=supplied
            for row in rows:
                key=identity(row) if callable(identity) else row.get(identity)
                require((type(key) is int and key>0) or (isinstance(key,str) and key),
                        'Stable provider member identity is unavailable')
                require((type(key).__name__,key) not in seen,'Provider collection repeated a member')
                seen.add((type(key).__name__,key)); collected.append(copy.deepcopy(row))
            if next_page is None:
                require(total is None or len(collected)==total,
                        'Provider collection omitted members from its declared total')
                def order(row):
                    key=identity(row) if callable(identity) else row[identity]
                    return type(key).__name__,key
                return sorted(collected,key=order)
            require(len(rows)==100 and page<10,'Provider collection is truncated or exceeds its bound')
        raise ValueError('Provider collection has no terminal page')

    def stable(self, observe):
        first=observe(self); second=observe(self)
        require(canonical(first)==canonical(second),'Provider census changed during preflight')
        return first

    def receipt(self):
        return {'read_invocations':self.reads,'decoded_bytes':self.bytes,
                'maximum_read_invocations':self.maximum_reads,'maximum_decoded_bytes':self.maximum_bytes,
                'claim':'bounded read census; no mutation or operator approval'}
