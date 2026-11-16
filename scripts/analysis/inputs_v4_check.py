"""Real-state bit equality and CPU overhead. No simulator or network required.

 equal OLD V4 --states public-states.npz --out result.json
 timing OLD V4 --states states.npz --batch 2048 --chunk 64 --out timing.json
"""
import argparse
import gc
import json
import time
from pathlib import Path
import numpy as np
import torch
from sts2train.features import obs_to_torch
from sts2train.ppo import load_checkpoint


def load(path):
    m,_,ck=load_checkpoint(path)
    del ck;gc.collect();return m.eval()


def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['equal','timing']);p.add_argument('orig');p.add_argument('v4')
    p.add_argument('--states',required=True);p.add_argument('--out',required=True);p.add_argument('--batch',type=int,default=2048)
    p.add_argument('--chunk',type=int,default=64);p.add_argument('--reps',type=int,default=3);p.add_argument('--threads',type=int,default=2)
    a=p.parse_args();torch.set_num_threads(a.threads)
    z=np.load(a.states);prefix='obs/' if 'obs/cand' in z else '';N=len(z[prefix+'cand_n']); n=min(a.batch,N)
    obs={k.removeprefix(prefix):z[k][:n] for k in z.files if k.startswith(prefix)}
    m1=load(a.orig);m2=load(a.v4);assert m2.inputs_v4
    result={'mode':a.mode,'states':n,'chunk':a.chunk,'threads':a.threads,'per_phase':{}}
    # Stored old observations may lack v3 buffers. Require real values for equality;
    # timing can fill unused/absent v3 buffers with zeros (both checkpoints agree).
    for k in m2.input_buffers:
        if k not in obs:
            if a.mode=='equal':raise ValueError('missing real buffer '+k)
            obs[k]=np.zeros((n,*m2.spec.shapes[k]),dtype=np.int32)
    batches=[{k:v[i:i+a.chunk] for k,v in obs.items()} for i in range(0,n,a.chunk)]
    with torch.no_grad():
        if a.mode=='equal':
            equal=True
            for b in batches:
                x1=obs_to_torch(b,'cpu',buffers=m1.input_buffers);x2=obs_to_torch(b,'cpu',buffers=m2.input_buffers)
                l1,v1,h1=m1(x1,aux=True);l2,v2,h2=m2(x2,aux=True)
                ok=bool(torch.equal(l1,l2) and torch.equal(v1,v2) and all(torch.equal(h1[k],h2[k]) for k in h1))
                equal &= ok
                for ph in b['global_i'][:,m2.spec.cols['global_i']['phase']]:
                    d=result['per_phase'].setdefault(m2.spec.enum_names['RunPhase'][int(ph)],{'n':0,'bit_equal':True})
                    d['n']+=1;d['bit_equal'] &= ok
            result['all_bit_equal']=equal
            assert equal,result
        else:
            def bench(m):
                xs=[obs_to_torch(b,'cpu',buffers=m.input_buffers) for b in batches]
                m(xs[0]);t=[]
                for _ in range(a.reps):
                    st=time.perf_counter()
                    for x in xs:m(x)
                    t.append(time.perf_counter()-st)
                return float(np.median(t))
            off=bench(m1);on=bench(m2)
            x=obs_to_torch(obs,'cpu',buffers=m2.input_buffers);m2.resolved(x);times=[]
            for _ in range(a.reps):
                st=time.perf_counter();m2.resolved(x);times.append(time.perf_counter()-st)
            derived=float(np.median(times));result.update(off_s=off,on_s=on,ratio=on/off,
                    derived_s=derived,derived_over_off=derived/off,partitioned_forward=True)
    Path(a.out).write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2),flush=True)
if __name__=='__main__':main()
