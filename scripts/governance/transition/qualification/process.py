"""Run unchanged maintained verification and structural parsing inside shared bounds."""
from __future__ import annotations
import subprocess
import types
from scripts.governance.transition.github.admission import require


class Processes:
    def __init__(self,broker):
        self.broker=broker;self.calls={'maintained-verifier':0,'structural-parser':0}

    def invoke(self,argv,*,kind,maximum,**kwargs):
        budget=self.broker.execute;remaining=budget.seconds-(budget.clock()-budget.started)
        require(remaining>0,'Shared proof process deadline exhausted')
        kwargs['timeout']=min(kwargs.get('timeout',maximum),maximum,remaining)
        require(self.broker.write_enabled is False,'Proof processes cannot acquire settings write authority')
        self.broker.check_environment()
        self.calls[kind]+=1
        return budget(argv,**kwargs)

    def parser(self,argv,**kwargs):
        require(isinstance(argv,list) and len(argv)==6 and argv[1:5]==['-B','-I','-S','-c']
                and kwargs.get('env')=={},'Only the isolated pinned structural parser may execute')
        return self.invoke(argv,kind='structural-parser',maximum=30,**kwargs)

    def maintained(self,module,*args,**kwargs):
        owner=self
        class Bounded:
            @staticmethod
            def run(argv,**options):
                require(isinstance(argv,list) and argv[:3]==['gh','attestation','verify'],
                        'Only the unchanged maintained signature verification command is admitted')
                owner.broker.check_binary('github')
                return owner.invoke([owner.broker.pins['github']['path'],*argv[1:]],
                    kind='maintained-verifier',maximum=90,env=owner.broker.environment,**options)
            @staticmethod
            def check_output(argv,**options):
                require(argv==['gh','--version'] and options=={'text':True},
                        'Only the maintained verifier version observation is admitted')
                owner.broker.check_binary('github')
                result=owner.invoke([owner.broker.pins['github']['path'],'--version'],kind='maintained-verifier',
                    maximum=30,env=owner.broker.environment,capture_output=True,check=False)
                require(result.returncode==0 and isinstance(result.stdout,bytes) and len(result.stdout)<=64*1024,
                        'Pinned maintained verifier version is unavailable')
                return result.stdout.decode()
        # Preserve the accepted verifier function's exact code, defaults and
        # all owning helpers. Only its subprocess transport is supplied by the
        # operator's pinned, bounded read-only adapter; no module is mutated.
        original=module.verify
        function=types.FunctionType(original.__code__,{**original.__globals__,'subprocess':Bounded},
                                    original.__name__,original.__defaults__,original.__closure__)
        function.__kwdefaults__=original.__kwdefaults__
        return function(*args,**kwargs)
