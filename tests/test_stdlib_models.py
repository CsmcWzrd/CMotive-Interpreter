#!/usr/bin/env python3
"""Independent model-based tests for every stateful core-library API."""
from collections import deque
import heapq
import json
from pathlib import Path
import random
from evidence_helpers import EvidenceRun, run_command

ROOT = Path(__file__).resolve().parents[1]
METHODS = set()
ASSERTIONS = 0


class Case:
    def __init__(self, cls):
        self.cls = cls
        self.lines = [f'I32 main () {{ o : {cls}; out : I64 = 918;']
        self.checks = 0

    def line(self, text):
        self.lines.append(text)

    def eq(self, expression, value):
        global ASSERTIONS
        self.checks += 1
        ASSERTIONS += 1
        self.line(f'If (({expression}) != ({value})) {{ Println("{self.cls} check {self.checks}"); Return 1; }}')

    def call(self, method, args='', expected=None):
        METHODS.add(self.cls+'.'+method)
        expression = f'o.{method}({args})'
        if expected is None:
            self.line(expression+';')
        else:
            self.eq(expression, expected)

    def source(self):
        return '#####CMotive\n'+'\n'.join(self.lines)+'\nReturn 0; }\n#####CMotive-End\n'


def vector():
    c = Case('ArrayVectorI64')
    c.line('data : I64[16];')
    c.call('Bind', 'data,16', 0)
    model, rng = [], random.Random(120)
    for i in range(160):
        op = i % 8
        value = rng.randrange(-1000,1001)
        index = rng.randrange(-1,len(model)+2)
        if op == 0:
            good = len(model)<16
            c.call('PushBack', str(value), 0 if good else -1)
            if good:model.append(value)
        elif op == 1:
            c.line('out=918;')
            good = bool(model)
            c.call('PopBack', '&out', 0 if good else -1)
            c.eq('out', model.pop() if good else 918)
        elif op == 2:
            good=0<=index<=len(model) and len(model)<16
            c.call('Insert', f'{index},{value}', 0 if good else -1)
            if good:model.insert(index,value)
        elif op == 3:
            good=0<=index<len(model)
            c.call('Erase', str(index), 0 if good else -1)
            if good:model.pop(index)
        elif op == 4:
            good=0<=index<len(model)
            c.call('Set', f'{index},{value}', 0 if good else -1)
            if good:model[index]=value
        elif op == 5:
            c.call('Sort', '', 0);model.sort()
        elif op == 6:
            good=0<=index<len(model);c.line('out=918;')
            c.call('At',f'{index},&out',0 if good else -1)
            c.eq('out',model[index] if good else 918)
        else:
            c.call('Clear');model.clear()
        c.call('Length','',len(model));c.call('Capacity','',16)
        for j,x in enumerate(model):c.eq(f'data[{j}]',x)
    for i in range(16):c.call('PushBack',str(16-i),0)
    c.call('PushBack','100',-1);c.call('Sort','',0)
    for i in range(16):c.eq(f'data[{i}]',i+1)
    c.call('Clear');c.call('Length','',0)
    return c


def heap():
    c=Case('BinaryHeapI64');c.line('data : I64[16];');c.call('Bind','data,16',0)
    model=[];rng=random.Random(310)
    for i in range(120):
        value=rng.randrange(-1000,1001)
        if i%3!=2:
            good=len(model)<16;c.call('Push',str(value),0 if good else -1)
            if good:heapq.heappush(model,value)
        else:
            c.line('out=918;');c.call('Pop','&out',0 if model else -1);c.eq('out',heapq.heappop(model) if model else 918)
        c.call('Length','',len(model));c.line('out=918;');c.call('Peek','&out',0 if model else -1);c.eq('out',model[0] if model else 918)
    c.call('Clear');c.call('Length','',0);c.call('Pop','Null',-1)
    return c


def map_case(cls):
    c=Case(cls);c.line('keys : I64[16]; values : I64[16]; states : Uchar[16];')
    hashed=cls=='HashMapI64';c.call('Bind','keys,values,'+('states,' if hashed else '')+'16',0)
    model={};rng=random.Random(991);c.line('slot : I64 = -1; key : I64 = 0; value : I64 = 0; count : I64 = 0;')
    for i in range(100):
        key=rng.randrange(-12,13);value=rng.randrange(-2000,2001)
        if i%4==0:
            good=key in model or len(model)<16;c.call('Put',f'{key},{value}',0 if good else -1)
            if good:model[key]=value
        elif i%4==1:
            c.call('Remove',str(key),0 if key in model else -1);model.pop(key,None)
        elif i%4==2:
            c.line('out=918;');c.call('Get',f'{key},&out',0 if key in model else -1);c.eq('out',model.get(key,918))
        else:c.call('Contains',str(key),int(key in model))
        c.call('Length','',len(model));c.call('Capacity','',16)
    if hashed:
        METHODS.update({cls+'.NextSlot',cls+'.KeyAt',cls+'.ValueAt'})
        c.line('slot=-1; count=0; While (1) { slot=o.NextSlot(slot); If (slot<0) { Break; }')
        c.eq('o.KeyAt(slot,&key)',0);c.eq('o.ValueAt(slot,&value)',0)
        expression=' || '.join(f'(key == {k} && value == {v})' for k,v in model.items()) or 'False'
        c.eq('('+expression+')',1);c.line('count++; }');c.eq('count',len(model))
        c.call('NextSlot','-2',-1)
    else:
        for j,(k,v) in enumerate(sorted(model.items())):
            c.call('KeyAt',f'{j},&out',0);c.eq('out',k)
            c.call('ValueAt',f'{j},&out',0);c.eq('out',v)
    c.call('KeyAt','-1,&out',-1);c.call('ValueAt','16,&out',-1)
    c.call('Clear');c.call('Length','',0)
    return c


def set_case():
    c=Case('HashSetI64');c.line('keys : I64[16]; states : Uchar[16]; slot : I64=-1; key : I64=0; count : I64=0;')
    c.call('Bind','keys,states,16',0);model=set();rng=random.Random(611)
    for i in range(100):
        key=rng.randrange(-15,16)
        if i%3==0:
            rc=1 if key in model else 0 if len(model)<16 else -1;c.call('Insert',str(key),rc)
            if rc>=0:model.add(key)
        elif i%3==1:c.call('Remove',str(key),0 if key in model else -1);model.discard(key)
        else:c.call('Contains',str(key),int(key in model))
        c.call('Length','',len(model));c.call('Capacity','',16)
    METHODS.update({'HashSetI64.NextSlot','HashSetI64.KeyAt'})
    c.line('While (1) { slot=o.NextSlot(slot); If (slot<0) { Break; }')
    c.eq('o.KeyAt(slot,&key)',0)
    c.eq('('+' || '.join(f'key=={k}' for k in model)+')',1)
    c.line('count++; }');c.eq('count',len(model));c.call('NextSlot','-2',-1)
    c.call('Clear');c.call('Length','',0)
    return c


def multimap():
    c=Case('MultiMapI64');c.line('keys : I64[16]; values : I64[16];');c.call('Bind','keys,values,16',0)
    model=[];rng=random.Random(93)
    for i in range(100):
        key,value=rng.randrange(-4,5),rng.randrange(-100,101)
        if i%4==0:
            good=len(model)<16;c.call('Insert',f'{key},{value}',0 if good else -1)
            if good:model.append((key,value))
        elif i%4==1:
            found=next((j for j,(k,v) in enumerate(model) if k==key),None)
            c.call('RemoveOne',str(key),0 if found is not None else -1)
            if found is not None:model.pop(found)
        elif i%4==2:
            c.call('RemoveAll',str(key),sum(k==key for k,v in model));model=[(k,v) for k,v in model if k!=key]
        else:c.call('Count',str(key),sum(k==key for k,v in model))
        c.call('Length','',len(model));c.call('Capacity','',16)
    for j,(k,v) in enumerate(model):
        c.call('KeyAt',f'{j},&out',0);c.eq('out',k);c.call('ValueAt',f'{j},&out',0);c.eq('out',v)
    for key in range(-4,5):
        ids=[j for j,(k,v) in enumerate(model) if k==key];previous=-1
        for j in ids:c.call('FindNext',f'{key},{previous}',j);previous=j
        c.call('FindNext',f'{key},{previous}',-1)
    c.call('Clear');c.call('Length','',0)
    return c


def queue_stack(cls):
    queue=cls=='QueueI64';push='PushBack' if queue else 'Push';pop='PopFront' if queue else 'Pop';peek='Front' if queue else 'Peek'
    c=Case(cls);c.line('data : I64[8];');c.call('Bind','data,8',0);model=[];rng=random.Random(110)
    for i in range(120):
        value=rng.randrange(-10000,10001)
        if i%3!=2:
            good=len(model)<8;c.call(push,str(value),0 if good else -1)
            if good:model.append(value)
        else:
            c.line('out=918;');c.call(pop,'&out',0 if model else -1);c.eq('out',model.pop(0 if queue else -1) if model else 918)
        c.line('out=918;');c.call(peek,'&out',0 if model else -1);c.eq('out',model[0 if queue else -1] if model else 918)
        c.call('Length','',len(model));c.call('Capacity','',8)
    c.call('Clear');c.call('Length','',0);c.call(pop,'Null',-1)
    return c


def list_case(cls):
    double=cls=='DListI64';c=Case(cls);model=[]
    c.line('cursor : Void* = Null;')
    c.call('Length','',0)
    for x in [10,20,30,40]:c.call('PushBack',str(x),0);model.append(x)
    c.call('PushFront','5',0);model.insert(0,5)
    c.call('Front','&out',0);c.eq('out',5);c.call('Back','&out',0);c.eq('out',40)
    for i,x in enumerate(model):c.call('At',f'{i},&out',0);c.eq('out',x)
    c.call('RemoveFirst','20',0);model.remove(20);c.call('RemoveFirst','999',-1)
    c.call('PopFront','&out',0);c.eq('out',model.pop(0))
    if double:c.call('PopBack','&out',0);c.eq('out',model.pop())
    c.call('Length','',len(model))
    METHODS.update({cls+'.Begin',cls+'.Next',cls+'.Read'})
    c.line('cursor=o.Begin();')
    for value in model:
        c.eq('cursor != Null',1);c.call('Read','cursor,&out',0);c.eq('out',value);c.line('cursor=o.Next(cursor);')
    c.eq('cursor == Null',1)
    if double:
        METHODS.update({cls+'.Last',cls+'.Previous'})
        c.line('cursor=o.Last();')
        for value in reversed(model):c.call('Read','cursor,&out',0);c.eq('out',value);c.line('cursor=o.Previous(cursor);')
        c.eq('cursor == Null',1)
    c.call('Clear');c.call('Length','',0);c.call('Read','Null,&out',-1)
    c.call('Front','&out',-1);c.call('Back','&out',-1)
    return c


def tree():
    c=Case('RedBlackTreeI64');model=set();rng=random.Random(481);c.line('cursor : Void* = Null;')
    for i in range(100):
        value=rng.randrange(-40,41)
        if i%3!=2:
            c.call('Insert',str(value),1 if value in model else 0);model.add(value)
        else:c.call('Remove',str(value),0 if value in model else -1);model.discard(value)
        c.call('Contains',str(value),int(value in model));c.call('Length','',len(model))
    METHODS.update({'RedBlackTreeI64.Begin','RedBlackTreeI64.Next','RedBlackTreeI64.Read','RedBlackTreeI64.Last','RedBlackTreeI64.Previous','RedBlackTreeI64.LowerBound','RedBlackTreeI64.UpperBound'})
    c.line('cursor=o.Begin();')
    for value in sorted(model):
        c.eq('cursor != Null',1);c.call('Read','cursor,&out',0);c.eq('out',value);c.line('cursor=o.Next(cursor);')
    c.eq('cursor == Null',1);c.line('cursor=o.Last();')
    for value in sorted(model,reverse=True):c.call('Read','cursor,&out',0);c.eq('out',value);c.line('cursor=o.Previous(cursor);')
    c.eq('cursor == Null',1)
    for value in [-50,-20,0,20,50]:
        for method,compare in [('LowerBound',lambda x:x>=value),('UpperBound',lambda x:x>value)]:
            found=next((x for x in sorted(model) if compare(x)),None);c.line(f'cursor=o.{method}({value});')
            if found is None:c.eq('cursor == Null',1)
            else:c.call('Read','cursor,&out',0);c.eq('out',found)
    c.call('Clear');c.call('Length','',0);c.call('Read','Null,&out',-1)
    return c


def csv():
    c=Case('Csv');data=b'a,"b,c"\n'
    c.line('data : Uchar[8] = {'+','.join(map(str,data))+'}; field : Uchar[8]; rowEnd : I32=0;')
    c.call('Bind','data,8',0);c.call('Next','field,8,&rowEnd',1);c.eq('field[0]',97);c.eq('rowEnd',0)
    c.call('Next','field,8,&rowEnd',3);c.eq('field[0]',98);c.eq('field[1]',44);c.eq('field[2]',99);c.eq('rowEnd',1)
    # End-of-input semantics are checked against the documented core contract.
    c.call('Next','field,8,&rowEnd',-4)
    return c


def pcg():
    c=Case('Pcg32');state=0;inc=(54<<1)|1;mask=(1<<64)-1
    state=(state*6364136223846793005+inc)&mask;state=(state+42)&mask;state=(state*6364136223846793005+inc)&mask
    c.call('Seed','42,54')
    def next_value():
        nonlocal state
        old=state;state=(old*6364136223846793005+inc)&mask
        x=(((old>>18)^old)>>27)&0xffffffff;rot=old>>59
        return ((x>>rot)|(x<<((-rot)&31)))&0xffffffff
    for i in range(100):c.call('Next','',next_value())
    c.line('small : U32 = 0;')
    for bound in [1,2,3,7,100,0xffffffff]:
        threshold=((-bound)&0xffffffff)%bound
        value=next_value()
        while value<threshold:value=next_value()
        c.call('Bounded',f'(U32){bound},&small',0);c.eq('small',value%bound)
    c.call('Bounded','0,&small',-1);c.call('Bounded','1,Null',-1)
    return c


def main():
    report={'suite':'stateful-standard-library-models','status':'RUNNING','methods':[],'case_groups':0,'assertions':0,'failures':[]}
    with EvidenceRun(ROOT/'evidence/stdlib-models-report.json', report, script=__file__,
                     fixtures=[ROOT/'stdlib/api-baseline.json']) as evidence:
        cases=[vector(),heap(),map_case('SortedMapI64'),map_case('HashMapI64'),set_case(),multimap(),queue_stack('QueueI64'),queue_stack('StackI64'),list_case('SListI64'),list_case('DListI64'),tree(),csv(),pcg()]
        report.update(methods=sorted(METHODS), case_groups=len(cases))
        dest=ROOT/'tests/generated/models';dest.mkdir(parents=True,exist_ok=True)
        evidence.checkpoint()
        for case in cases:
            src=dest/(case.cls+'.CMOT');out=src.with_suffix('.exz');src.write_text(case.source())
            build=run_command([str(ROOT/'bin/CMotiveBCC'),str(src),'--link',str(ROOT/'stdlib/CMotiveAndObjective.exz'),'-o',str(out)],capture_output=True,text=True,timeout=90)
            if build.returncode:
                report['failures'].append({'class':case.cls,'stage':'compile','error':build.stdout+build.stderr,
                                          'exit':build.returncode,'timeout':build.timed_out})
                print(case.cls,'COMPILE FAIL',build.stderr,flush=True)
                evidence.checkpoint()
                continue
            run=run_command([str(ROOT/'bin/CMotive'),str(out)],capture_output=True,text=True,timeout=90)
            if run.returncode:
                report['failures'].append({'class':case.cls,'stage':'execute','error':run.stdout+run.stderr,
                                          'exit':run.returncode,'timeout':run.timed_out})
                print(case.cls,'EXECUTE FAIL',run.stdout+run.stderr,flush=True)
            else:
                report['assertions']+=case.checks
                print(case.cls,'PASS',case.checks,'checks',flush=True)
            evidence.checkpoint()
        report['status']='FAIL' if report['failures'] else 'PASS'
    print(json.dumps({k:report[k] for k in ['suite','status','case_groups','assertions',
                                          'elapsed_seconds','evidence_errors']}))
    return report['status'] != 'PASS'


if __name__=='__main__':raise SystemExit(main())
