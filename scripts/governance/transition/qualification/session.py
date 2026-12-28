"""Bind proof observation to the same pinned operator transport and actual sources."""
from scripts.governance.transition import cli,requests
from scripts.governance.transition.providers import ACTORS,PROJECTS,TARGETS,Broker
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.qualification.policy import Admitted
from scripts.governance.transition.qualification.verification import Proofs
from scripts.inventory.repositories import ROOT


def sources(broker):
    result={name:{} for name in requests.FOUNDATIONS}
    for name in sorted(result):
        value=broker.read('github','repos/'+name)
        require(value.get('id')==TARGETS[name] and type(value.get('id')) is int
                and value.get('full_name')==name and value.get('owner',{}).get('id')==222414480
                and value.get('default_branch')=='main','Fresh actual production source identity required')
        selected=broker.read('github','repos/'+name+'/git/ref/heads/main').get('object',{}).get('sha')
        requests.revision(selected);result[name]['github']=selected
    from scripts.governance.transition.gitlab.custody import PROJECTS as OWNERS
    for number,spec in OWNERS.items():
        value=broker.read('gitlab','projects/'+str(number))
        require(type(value.get('id')) is int and value['id']==number
                and value.get('path_with_namespace')==PROJECTS[number] and value.get('default_branch')=='main',
                'Fresh retained GitLab source identity required')
        selected=broker.read('gitlab','projects/'+str(number)+'/repository/branches/main').get('commit',{}).get('id')
        requests.revision(selected);result[spec['repository']][spec['kind']]=selected
    return result


def actors(broker):
    result={}
    for provider,(number,login) in ACTORS.items():
        value=broker.read(provider,'user')
        require(type(value.get('id')) is int and value['id']==number
                and value.get('login' if provider=='github' else 'username')==login,
                'Fresh authenticated operator identity required')
        result[provider]={'id':number,'login':login}
    return result


def standard():
    path=ROOT/'.github/standards/bijux-std.sha'
    require(path.resolve()==path and path.is_file(),'Ordinary accepted Std source pin required')
    selected=path.read_text().strip();requests.revision(selected)
    return {'repository':'bijux/bijux-std','revision':selected}


def admission(operator_root,repository,*,ledger,broker,clock):
    require(broker.write_enabled is False,'Production proof session must begin without settings write authority')
    readonly=Broker(broker.pins,write_enabled=False,execute=broker.execute,environment=broker.environment)
    admitted=Admitted(operator_root,repository,ledger=ledger,runner=cli.runner,standard=standard,
        sources=lambda:sources(readonly),operator=lambda:actors(readonly),clock=clock)
    return admitted,readonly


class SourceParser:
    """Use only the parser bytes authenticated by separate private policy consent."""
    def __init__(self,admitted,parser):
        from scripts.governance.transition.qualification.parser import Parser
        require(isinstance(admitted,Admitted) and isinstance(parser,Parser),
                'Independently admitted structural parser required')
        current=admitted.recheck()
        require(parser.value==current['policy']['parser'],'Structural parser bytes differ from admitted policy')
        self.admitted,self.parser=admitted,parser;self.sha256=current['policy_sha256']
    def bind(self,observed):
        require(self.admitted.current(observed=observed)['policy_sha256']==self.sha256,
                'Structural parser consent or fresh source/operator changed')
    def __call__(self,body):
        self.admitted.recheck();value=self.parser(body);self.admitted.recheck();return value


def source_parser(operator_root,repository,*,ledger,broker,clock):
    from scripts.governance.transition.qualification.parser import Parser
    from scripts.governance.transition.qualification.process import Processes
    admitted,readonly=admission(operator_root,repository,ledger=ledger,broker=broker,clock=clock)
    return SourceParser(admitted,Parser(admitted.recheck()['policy']['parser'],execute=Processes(readonly).parser))


def collect(operator_root,repository,*,ledger,broker,runs,trusted_root,clock):
    # The settings broker arms one guarded mutation. Its proof instance never
    # receives that authority; both retain the same actual finite executor.
    admitted,readonly=admission(operator_root,repository,ledger=ledger,broker=broker,clock=clock)
    return Proofs(admitted,broker=readonly,trusted_root=trusted_root,runs=runs).observe()
