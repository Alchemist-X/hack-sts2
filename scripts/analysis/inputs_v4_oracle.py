"""Public observation oracle, with deterministic branches of every legal PlayCard candidate.

Never reads a snapshot or RNG. Replays selected games; predictions are computed before
branching. Use --trace ab-08 for development and only then --trace ab-09 for holdout.
"""
import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from sts2vec import VecEnv
from sts2train.features import ModelSpec, input_buffers, obs_to_torch
from sts2train.ppo import v4_spec
from sts2train.resolved import Resolved, SELF, N_HAND


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--trace', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--games', type=int, default=64)
    p.add_argument('--save-states')
    p.add_argument('--stage',type=int,default=1)
    p.add_argument('--boundary-stride',type=int,default=1)
    p.add_argument('--skip-boundaries',action='store_true')
    p.add_argument('--request-gates',action='store_true')
    p.add_argument('--production',action='store_true',help='use the frozen shipping support manifest only')
    args = p.parse_args(); torch.set_num_threads(2)
    games = collections.defaultdict(list); hashes = {}
    with gzip.open(args.trace, 'rt') as f:
        for line in f:
            r = json.loads(line)
            if r['seed'] not in games and len(games) >= args.games:
                continue
            if 't' in r:
                games[r['seed']].append(r)
            elif r.get('kind') == 'game':
                hashes[r['seed']] = r['replay']['hash']
    games = [(s, sorted(rows, key=lambda r:r['t'])) for s,rows in games.items()]
    stats = collections.Counter(); nz = collections.Counter(); states = collections.defaultdict(set)
    misses = []; saved = []; statecats = collections.Counter()
    N = len(games); slots = 256
    with VecEnv(N+slots, threads=2, pool=None, auto_reset=False, seed_text='EVAL', content='ported_only', macros='all') as env:
        for seed,rows in games:
            env.pool.add_fresh('FOOL',seed=seed,ascension=10,content='ported_only')
        # Blank destinations start as duplicates and are overwritten before use.
        o = env.reset(start_ids=np.r_[np.arange(N),np.zeros(slots)].astype(np.int32),copy=True)
        spec=ModelSpec.from_schema(env.schema); spec=v4_spec(spec,spec); model=Resolved(spec); c=spec.cols
        if not args.production:
            model.support.update(distance=args.stage>=2,boundary=args.stage>=2,lullaby=True,arrow=args.stage>=3,ready=args.stage>=2,violent=True)
        if args.request_gates:model.support['motif']=True
        g,cc,hc,ec,ac=c['global_i'],c['cand'],c['hand'],c['enemies'],c['arrows']
        bufs=input_buffers(True,True,True,True)
        def check(family, good, nonzero, src, j, pred, got, t):
            stats[family+'_n']+=1;stats[family+'_ok']+=int(good);nz[family]+=int(nonzero)
            states[family].add((src,t))
            if not good and sum(m['family']==family for m in misses)<20:
                misses.append(dict(family=family,seed=games[src][0],t=t,action=o['cand'][src,j].tolist(),pred=pred,got=got,
                    powers=[model.names['powers'][int(r[0])] for r in o['powers_player'][src] if r[0]], relics=[model.names['relics'][int(r[0])] for r in o['relics'][src] if r[0]], public_hash=hashlib.sha256(b''.join(o[b][src].tobytes() for b in bufs)).hexdigest()[:16]))
        for t in range(max(len(rs) for _,rs in games)):
            roots={b: o[b][:N] for b in bufs}
            with torch.no_grad():
                x=obs_to_torch(roots,'cpu',buffers=bufs); f=model(x)
                m,se,sc,q,safe,hits=model.melody_features(x)
            ready_predictions=model.ready_features(x,safe)
            ready_predictions=[z.numpy() for z in ready_predictions]
            bad_block = np.logical_or.reduce([model.owns(x,n).numpy() for n in ('ORNAMENTAL_FAN','TUNING_FORK','TWINE','DAUGHTER_OF_THE_WIND','INTIMIDATING_HELMET')])
            lullaby=model.amount(x,'LULLABY_POWER').numpy()
            songpath=model.amount(x,'SONG_PATH_POWER').numpy()
            motif=model.amount(x,'MOTIF_POWER').numpy()
            no_draw=model.amount(x,'NO_DRAW_POWER').numpy()
            m,se,sc,q,safe,hits=[v.numpy() for v in (m,se,sc,q,safe,hits)]
            if args.stage >= 2:
                rr, pp, _ = model.listener_features(x)
                rr=rr.numpy();pp=pp.numpy()
                for i,(seed,rs) in enumerate(games):
                    if t>=len(rs) or not roots['global_i'][i,g['is_combat']]:continue
                    for j,row in enumerate(roots['relics'][i]):
                        if rr[i,j,8]:
                            stats['distance_rows']+=1;states['distance'].add((i,t))
                            nz['distance_known']+=int(rr[i,j,5]!=0)
                            nz['distance_ready']+=int(rr[i,j,2]==1 and rr[i,j,5]!=0)
            arrow_pred=None
            if args.stage>=3:
                arrow_pred=model.arrow_features(x,torch.from_numpy(safe),torch.from_numpy(hits))
            # Boundary oracle: compare observable next-start additive stacks only when
            # enemies cannot mutate those channels; never claim a source ledger.
            boundary_tasks=[]
            if args.stage >= 2 and not args.skip_boundaries:
                for i,(_,rs) in enumerate(games):
                    if t>=len(rs) or not o['global_i'][i,g['is_combat']]:continue
                    for j,row in enumerate(o['cand'][i,:o['cand_n'][i]]):
                        if row[cc['kind']]==model.act['EndTurn'] and t % args.boundary_stride == 0:
                            boundary_tasks.append((i,j));break
            for off in range(0,len(boundary_tasks),slots):
                task=boundary_tasks[off:off+slots];dst=np.arange(N,N+len(task),dtype=np.int32)
                env.branch([v[0] for v in task],dst,determinized=True,seed=20261116+t)
                actions=np.full(N+slots,-1,np.int32)
                for d,(_,j) in zip(dst,task):actions[d]=j
                after=env.step(actions,copy=True)[0]
                for d,(i,j) in zip(dst,task):
                    stats['boundary_states']+=1
                    # Natural future observations qualify only for measurement, not for
                    # deployable completeness. The predictions remain conditional.
                    natural=after['global_i'][d,g['is_combat']] and after['global_i'][d,g['turn']]>o['global_i'][i,g['turn']]
                    for pname,oname in [('HIDDEN_ROOTS_POWER','STRETCH_POWER'),('ARCHERY_POWER','AIM_POWER')]:
                        request=float(model.amount(x,pname)[i])
                        if request: nz['boundary_'+pname]+=1
                        if not natural:continue
                        pc=c['powers_player'];oid=model.ids['powers'][oname]
                        before_amt=sum(r[pc['amount']] for r in o['powers_player'][i] if r[pc['power_id']]==oid)
                        after_amt=sum(r[pc['amount']] for r in after['powers_player'][d] if r[pc['power_id']]==oid)
                        if pname=='ARCHERY_POWER' and model.owns(x,'STORYTELLER')[i]:request+=3
                        check('boundary_'+pname,after_amt-before_amt==request,request!=0,i,j,request,float(after_amt-before_amt),t)
            tasks=[]
            for i,(seed,rs) in enumerate(games):
                if t>=len(rs):continue
                stats['decision_states']+=1
                if args.save_states:
                    cat=int(o['global_i'][i,g['phase']])
                    if statecats[cat]<256:
                        saved.append({b:o[b][i].copy() for b in bufs});statecats[cat]+=1
                for j,row in enumerate(o['cand'][i,:o['cand_n'][i]]):
                    if row[cc['kind']] != model.act['PlayCard']:continue
                    stats['legal_play_candidates']+=1
                    hs=int(row[cc['hand_slot']]);tg=int(row[cc['target_slot']])
                    for pname in ('MOTIF_POWER','LULLABY_POWER','LOST_LUTE_POWER','SONG_PATH_POWER'):
                        pi=model.ids['powers'][pname]
                        owned=np.any(o['powers_player'][i,:,c['powers_player']['power_id']]==pi)
                        if owned:stats['owned_'+pname]+=1
                    if safe[i,hs]: tasks.append((i,j,hs,tg))
            for off in range(0,len(tasks),slots):
                task=tasks[off:off+slots];dst=np.arange(N,N+len(task),dtype=np.int32)
                env.branch([a[0] for a in task],dst,determinized=True,seed=20261116+t)
                actions=np.full(N+slots,-1,np.int32)
                for d,(_,j,_,_) in zip(dst,task):actions[d]=j
                aft=env.step(actions,copy=True)[0]
                for d,(i,j,hs,tg) in zip(dst,task):
                    got=aft['arrows'][d,[ac['melody_'+k] for k in ('wah','cho','ki')]]
                    check('melody',np.array_equal(m[i,hs,3:6],got),m[i,hs,:3].any(),i,j,m[i,hs,3:6].tolist(),got.tolist(),t)
                    if args.request_gates and motif[i]>0:
                        # Safe bodies have no direct draw. Compare total hand occupancy
                        # through requested shared capacity, excluding known draw-card listeners.
                        oldn=int(o['global_i'][i,g['hand_n']]);gotn=int(aft['global_i'][d,g['hand_n']])
                        predn=oldn-1+int(se[i,hs,2])
                        check('motif',predn==gotn,se[i,hs,1]>0,i,j,predn,gotn,t)
                    if args.stage >= 2:
                        rid=c['relics']['relic_id'];ct=c['relics']['counter']
                        typ=o['hand'][i,hs,hc['type']]
                        for rn,cardtype,threshold in [('NUNCHAKU','Attack',10),('TUNING_FORK','Skill',10),('PEN_NIB','Attack',10)]:
                            ri=model.ids['relics'][rn];where=np.flatnonzero(o['relics'][i,:,rid]==ri)
                            if not len(where):continue
                            row=int(where[0]);before=int(o['relics'][i,row,ct]);inc=int(typ==spec.enum_names['CardType'].index(cardtype))
                            want=(before+inc)%threshold;gotc=int(aft['relics'][d,row,ct])
                            check('counter_'+rn,want==gotc,inc!=0,i,j,want,gotc,t)
                    if args.stage >= 3:
                        ar,ak=arrow_pred
                        if tg>=0 and ak[i,hs,tg]:
                            ap=ar[i,hs,tg].numpy();ea=c['enemy_arrows']
                            predarr=[int(o['arrows'][i,ac['retrieved']]-ap[0]+ap[3]),int(ap[5]),int(ap[6])]
                            gotarr=[int(aft['arrows'][d,ac['retrieved']]),int(aft['enemy_arrows'][d,tg,ea['impaled_arrows']]),int(aft['enemy_arrows'][d,tg,ea['hit_counter']])]
                            check('arrow',predarr==gotarr,bool(ap[:4].any()),i,j,predarr,gotarr,t)
                    if args.stage>=2:
                        # Ready Nunchaku: cost paid by the body, compare residual energy.
                        rn='NUNCHAKU';rc=c['relics'];found=np.flatnonzero(o['relics'][i,:,rc['relic_id']]==model.ids['relics'][rn])
                        if len(found):
                            before=float(o['global_i'][i,g['energy']]);after_energy=float(aft['global_i'][d,g['energy']])
                            cost=max(0,int(o['hand'][i,hs,hc['cost_current']]))
                            proc=bool(o['relics'][i,found[0],rc['counter']]==9 and o['hand'][i,hs,hc['type']]==spec.enum_names['CardType'].index('Attack'))
                            check('ready_NUNCHAKU',after_energy-before+cost==int(proc),proc,i,j,int(proc),after_energy-before+cost,t)
                    # Check combined direct + VC command through block+HP deltas in nonlethal subset.
                    live=o['enemies'][i,:,ec['present']].astype(bool)
                    typ=int(o['hand'][i,hs,hc['target']]);all_t=typ==model.target['AllEnemies']
                    target=np.arange(len(live))==tg
                    direct=o['hand_dmg'][i,hs]*hits[i,hs]*(live & (all_t|target))
                    pred=direct+sc[i,hs,0]*live
                    before=o['enemies'][i,:,ec['hp']]+o['enemies'][i,:,ec['block']]
                    after=aft['enemies'][d,:,ec['hp']]+aft['enemies'][d,:,ec['block']]
                    check('violent',np.array_equal(pred,before-after),sc[i,hs,0]!=0,i,j,pred.tolist(),(before-after).tolist(),t)
                    if args.stage>=2:
                        pc=c['powers_player'];rc=c['relics']
                        for rn,power_name in [('SHURIKEN','STRENGTH_POWER'),('KUNAI','DEXTERITY_POWER')]:
                            found=np.flatnonzero(o['relics'][i,:,rc['relic_id']]==model.ids['relics'][rn])
                            if not len(found) or np.any(o['powers_player'][i,:,pc['power_id']]==model.ids['powers']['TENDER_POWER']):continue
                            powerid=model.ids['powers'][power_name]
                            beforeval=sum(v[pc['amount']] for v in o['powers_player'][i] if v[pc['power_id']]==powerid)
                            afterval=sum(v[pc['amount']] for v in aft['powers_player'][d] if v[pc['power_id']]==powerid)
                            proc=int(o['relics'][i,found[0],rc['status']]==1 and o['hand'][i,hs,hc['type']]==spec.enum_names['CardType'].index('Attack'))
                            check('ready_'+rn,afterval-beforeval==proc,proc,i,j,proc,float(afterval-beforeval),t)
                    # Only block bodies with audited event multiplicity; avoid extra block from relics.
                    name=model.names['cards'][int(o['hand'][i,hs,hc['card_id']])]
                    blocktimes=2 if name=='CHO_LIMBS' or name=='CHO_FIRM' and o['arrows'][i,ac['retrieved']]>0 else 1
                    if not bad_block[i]:
                        predblock=float(o['hand_f'][i,hs,c['hand_f']['block_eff']]*blocktimes+se[i,hs,0])
                        gotblock=float(aft['global_i'][d,g['block']]-o['global_i'][i,g['block']])
                        check('song',predblock==gotblock,se[i,hs,0]!=0,i,j,predblock,gotblock,t)
                        if lullaby[i]>0:
                            check('lullaby',predblock==gotblock,m[i,hs,6]!=0,i,j,predblock,gotblock,t)
                        if songpath[i]>0:
                            check('song_path',predblock==gotblock,m[i,hs,1]!=0,i,j,predblock,gotblock,t)
            actions=np.full(N+slots,-1,np.int32)
            for i,(_,rs) in enumerate(games):
                if t<len(rs):actions[i]=rs[t]['action']
            o=env.step(actions,copy=True)[0]
            if t%100==0:
                print(t,dict(stats),'nonzero',dict(nz),flush=True)
                Path(args.out+'.partial').write_text(json.dumps(dict(stats=dict(stats),nonzero=dict(nz),mismatches=misses),indent=2))
        actual=env.state_hash()[:N]
        stats['replay_hash_n']=N;stats['replay_hash_ok']=sum(f'{int(a):016x}'==hashes.get(s) for a,(s,_) in zip(actual,games))
        result=dict(trace=str(args.trace),games=N,encoder=spec.encoder_version,stats=dict(stats),nonzero=dict(nz),
                    unique_states={k:len(v) for k,v in states.items()},mismatches=misses,support=model.support)
        Path(args.out).write_text(json.dumps(result,indent=2))
        if args.save_states:
            np.savez_compressed(args.save_states,**{b:np.stack([r[b] for r in saved]) for b in bufs})
        print(json.dumps(result,indent=2),flush=True)
if __name__=='__main__':main()
