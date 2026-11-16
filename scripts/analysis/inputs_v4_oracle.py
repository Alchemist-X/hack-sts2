"""Public observation oracle, with deterministic branches of every legal PlayCard candidate.

Never reads a snapshot or RNG. Replays selected games; predictions are computed before
branching. Stage 3 develops on ab-08, ab-09 and H4, then reports on fresh H2.
--trace accepts a JSONL(.gz) trace or a directory of *.summary.json records.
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
from sts2train.resolved import Resolved, SELF, N_HAND, BOUNDARY


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--trace', required=True, help='trace file or summary-file directory')
    p.add_argument('--seed', help='optional single-seed diagnostic')
    p.add_argument('--out', required=True)
    p.add_argument('--games', type=int, default=64)
    p.add_argument('--save-states')
    p.add_argument('--stage',type=int,default=1)
    p.add_argument('--boundary-stride',type=int,default=1)
    p.add_argument('--skip-boundaries',action='store_true')
    p.add_argument('--skip-plays', action='store_true', help='replay-only offer/boundary diagnostic')
    p.add_argument('--request-gates',action='store_true')
    p.add_argument('--production',action='store_true',help='use the frozen shipping support manifest only')
    args = p.parse_args(); torch.set_num_threads(2)
    if args.stage >= 4:
        return stage3_main(args)
    games, hashes = read_games(args.trace, args.games, args.seed)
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

def read_games(path, limit, seed=None):
    """Read replay actions and expected hashes from a trace or summary directory."""
    path = Path(path)
    games = collections.defaultdict(list)
    hashes = {}
    if path.is_dir():
        for file in sorted(path.glob('*.summary.json')):
            record = json.loads(file.read_text())
            key = record['seed']
            if seed is not None and key != seed:
                continue
            if len(games) >= limit:
                break
            games[key] = [{'t': t, 'action': int(action)} for t, action in enumerate(record['history_actions'])]
            hashes[key] = record['final_state_hash']
    else:
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt') as stream:
            for line in stream:
                record = json.loads(line)
                key = record['seed']
                if seed is not None and key != seed:
                    continue
                if key not in games and len(games) >= limit:
                    continue
                if 't' in record:
                    games[key].append(record)
                elif record.get('kind') == 'game':
                    hashes[key] = record['replay']['hash']
    rows = [(key, sorted(actions, key=lambda r: r['t'])) for key, actions in games.items()]
    if not rows:
        raise ValueError(f'no games in {path}')
    return rows, hashes


def stage3_main(args):
    """Independent stage-3 gates. All eligibility decisions precede simulator branches."""
    torch.set_num_threads(2)
    games, hashes = read_games(args.trace, args.games, args.seed)
    stats = collections.Counter()
    nonzero = collections.Counter()
    states = collections.defaultdict(set)
    coverage = collections.Counter()
    offer_histogram = collections.defaultdict(collections.Counter)
    miss_hazards = collections.defaultdict(collections.Counter)
    misses = []
    pending_counts = [[] for _ in games]
    pending_takes = [[] for _ in games]
    previous_combat = [False] * len(games)
    first_combat = [False] * len(games)
    n = len(games)
    slots = 256
    with VecEnv(n + slots, threads=2, pool=None, auto_reset=False, seed_text='EVAL', content='ported_only', macros='all') as env:
        for seed, _ in games:
            env.pool.add_fresh('FOOL', seed=seed, ascension=10, content='ported_only')
        o = env.reset(start_ids=np.r_[np.arange(n), np.zeros(slots)].astype(np.int32), copy=True)
        spec = ModelSpec.from_schema(env.schema)
        spec = v4_spec(spec, spec)
        model = Resolved(spec)
        if not args.production:
            model.support.update(violent=True, offer=True, motif=True, motif_realized=True, boundary=True,
                                 boundary_roots=True, boundary_archery=True, boundary_energy=True, boundary_draw=True,
                                 boundary_plating=True, boundary_orichalcum=True, boundary_storyteller=True)
        c = spec.cols
        g, hc, cc, ec, pc = (c[k] for k in ('global_i', 'hand', 'cand', 'enemies', 'powers_player'))
        bufs = input_buffers(True, True, True, True)
        tagged = model.tags.any(-1).numpy()
        symphony = model.ids['cards']['WAH_SYMPHONY']
        combat_phase = spec.enum_names['RunPhase'].index('Combat')
        # The preview applies global powered-damage hooks. Restrict to an explicit
        # harmless source set, independently of the preview number being checked.
        preview_powers = ('AIM_POWER', 'STRETCH_POWER', 'DEXTERITY_POWER', 'TENDER_POWER', 'THORNS_POWER',
                          'CHO_BARBS_POWER', 'HIDDEN_ROOTS_POWER', 'ARCHERY_POWER', 'PLATING_POWER', 'REGEN_POWER',
                          'ENERGY_NEXT_TURN_POWER', 'DRAW_CARDS_NEXT_TURN_POWER', 'CLARITY_POWER', 'MIND_ROT_POWER',
                          'SONG_PATH_POWER', 'LULLABY_POWER', 'MOTIF_POWER', 'VIOLENT_CHORD_POWER', 'NO_DRAW_POWER',
                          'QUIETUS_POWER', 'YAH_POWER', 'SIMPLETON_POWER', 'RADIANCE_POWER', 'BLOCK_NEXT_TURN_POWER')
        preview_ids = [model.ids['powers'].get(name, -1) for name in preview_powers] + [0]
        preview_relics = ('MYSTIC_LIGHTER', 'MINIATURE_CANNON', 'VITRUVIAN_MINION', 'PEN_NIB', 'UNDYING_SIGIL',
                          'STRIKE_DUMMY', 'FAKE_STRIKE_DUMMY')

        def check(family, predicted, observed, i, t, action=-1, nz=False):
            good = bool(np.array_equal(predicted, observed))
            stats[family + '_n'] += 1
            stats[family + '_ok'] += int(good)
            nonzero[family] += int(nz)
            states[family].add((i, t))
            if not good:
                powers = [model.names['powers'][int(row[pc['power_id']])] for row in o['powers_player'][i] if row[pc['power_id']]]
                relics = [model.names['relics'][int(row[0])] for row in o['relics'][i] if row[0]]
                for name in powers + relics:
                    miss_hazards[family][name] += 1
                if sum(m['family'] == family for m in misses) < 30:
                    card = None
                    target = None
                    if action >= 0:
                        row = o['cand'][i, action]
                        card = model.names['cards'][int(row[cc['card_id']])]
                        target = int(row[cc['target_slot']])
                    misses.append(dict(family=family, seed=games[i][0], t=t, floor=int(o['global_i'][i, g['total_floor']]),
                                       action=action, card=card, target=target,
                                       pred=np.asarray(predicted).tolist(), got=np.asarray(observed).tolist(),
                                       powers=powers, relics=relics,
                                       enemies=o['enemies'][i].tolist(), intents=o['enemy_intents'][i].tolist(), hand=o['hand'][i].tolist()))
            return good

        def deck_signature(i):
            return tuple(sorted((int(row[0]), int(row[1])) for row in o['deck'][i] if row[0]))

        def report():
            return dict(dataset=str(args.trace), games=n, stats=dict(stats), nonzero=dict(nonzero),
                        unique_states={k: len(v) for k, v in states.items()}, coverage=dict(coverage),
                        offer_damage_histogram={k: dict(v) for k, v in offer_histogram.items()},
                        mismatch_hazards={k: dict(v) for k, v in miss_hazards.items()}, mismatches=misses,
                        support=model.support, adapter_sha256=spec.resolved_v4['adapter_sha256'])

        for t in range(max(len(rows) for _, rows in games)):
            roots = {b: o[b][:n] for b in bufs}
            with torch.no_grad():
                x = obs_to_torch(roots, 'cpu', buffers=bufs)
                mt, st, sct, qt, safet, hitst = model.melody_features(x)
                damage_guard = model.damage_guard(x, hitst).numpy()
                draw_guard = model.draw_guard(x).numpy()
                boundary = model.boundary_predictions(x)
                boundary = {k: (v[0].numpy(), v[1].numpy()) if isinstance(v, tuple) else v.numpy() for k, v in boundary.items()}
                offers = model.offer_features(x).numpy()
                _, _, emitted = model.listener_features(x)
                emitted = emitted.reshape(n, 2, len(BOUNDARY)).numpy()
                preview_ok = np.isin(roots['powers_player'][..., pc['power_id']], preview_ids).all(1)
                preview_ok &= ~model.has_any(x, preview_relics, 'relics').numpy()
            melody, se, scope, quality, safe, hits = [v.numpy() for v in (mt, st, sct, qt, safet, hitst)]
            pid = roots['powers_player'][..., pc['power_id']]
            power_amounts = {name: model.amount(x, name).numpy() for name in
                            ('HIDDEN_ROOTS_POWER', 'ARCHERY_POWER', 'VIOLENT_CHORD_POWER', 'MOTIF_POWER', 'NO_DRAW_POWER',
                             'ENERGY_NEXT_TURN_POWER', 'RADIANCE_POWER', 'DRAW_CARDS_NEXT_TURN_POWER', 'CLARITY_POWER', 'MIND_ROT_POWER', 'PLATING_POWER')}
            storyteller = model.owns(x, 'STORYTELLER').numpy()
            orichalcum = model.owns(x, 'ORICHALCUM').numpy()
            fiddle = model.owns(x, 'FIDDLE').numpy()
            startup_adds = model.has_any(x, ('OCARINA', 'VEXING_PUZZLEBOX', 'BOTTLED_SONG', 'NINJA_SCROLL', 'TOOLBOX', 'RADIANT_PEARL', 'ORANGE_DOUGH'), 'relics').numpy()
            # Pile vectors are (card_id, upgrade) counts, with no draw order.
            pile_counts = sum(roots[b].reshape(n, len(tagged), 2).sum(-1) for b in ('draw_counts', 'discard_counts', 'exhaust_counts'))
            pile_m = (pile_counts * tagged[None]).sum(1) + tagged[roots['hand'][..., hc['card_id']]].sum(1)
            deck_m = tagged[roots['deck'][..., c['deck']['card_id']]].sum(1)
            all_ids = roots['hand'][..., hc['card_id']]
            # Overlapping and sequential guard costs use the full legal-play denominator.
            epids = roots['enemy_powers'][..., c['enemy_powers']['power_id']]
            live = roots['enemies'][..., ec['present']].astype(bool)
            raw_vc = power_amounts['VIOLENT_CHORD_POWER'][:, None] * (model.tags[torch.from_numpy(all_ids)].numpy()[..., 0] != 0) * (roots['arrows'][:, c['arrows']['melody_wah']] == 0)[:, None]
            survival = ((roots['hand_dmg'] * hits[..., None] + raw_vc[..., None] <
                         (roots['enemies'][..., ec['hp']] + roots['enemies'][..., ec['block']])[:, None]) | ~live[:, None]).all(-1)
            rid = roots['relics'][..., c['relics']['relic_id']]
            masks = {
                'settled_combat': ((roots['global_i'][:, g['is_combat']] == 1) & (roots['global_i'][:, g['phase']] == combat_phase))[:, None] * np.ones_like(safe),
                'body_allowlist': model.simple[torch.from_numpy(all_ids)].numpy(),
                'card_marks': (roots['hand'][..., hc['enchant_id']] == 0) & (roots['hand'][..., hc['affliction_id']] == 0),
                'opaque_player': np.broadcast_to(~model.opaque[torch.from_numpy(pid)].any(1).numpy()[:, None], safe.shape),
                'enemy_powers': np.broadcast_to(~((epids != 0) & ~model.enemy_safe[torch.from_numpy(epids)].numpy()).any((1, 2))[:, None], safe.shape),
                'table_capacity': np.broadcast_to(((roots['global_i'][:, g['relic_n']] <= roots['relics'].shape[1]) & ~(pid != 0).all(1))[:, None], safe.shape),
                'reactive_relics': np.broadcast_to(~model.terminal_relic[torch.from_numpy(rid)].any(1).numpy()[:, None], safe.shape),
                'nonlethal': survival & live.any(1)[:, None] & (roots['global_i'][:, g['hp']] > 0)[:, None],
                'lost_lute': np.broadcast_to(model.amount(x, 'LOST_LUTE_POWER').eq(0).numpy()[:, None], safe.shape)}
            if model.revisions.get('melody') == 'stage3-r3':
                masks['serpent_form'] = np.broadcast_to(model.amount(x, 'SERPENT_FORM_POWER').eq(0).numpy()[:, None], safe.shape)
            tasks = []
            boundary_tasks = []
            for i, (_, rows) in enumerate(games):
                if t >= len(rows):
                    continue
                stats['decision_states'] += 1
                gi = o['global_i'][i]
                signature = deck_signature(i)
                signature_complete = gi[g['deck_n']] == len(signature)
                combat = bool(gi[g['is_combat']])
                if combat and not previous_combat[i]:
                    first_combat[i] = True
                for pending in pending_counts[i]:
                    if signature != pending['signature'] or not signature_complete:
                        pending['valid'] = False
                for pending in pending_takes[i]:
                    if signature != pending['signature'] or not signature_complete:
                        pending['valid'] = False
                if first_combat[i] and gi[g['phase']] == combat_phase:
                    for pending in pending_counts[i]:
                        if pending['valid'] and startup_adds[i]:
                            stats['offer_deck_startup_added_' + pending['kind']] += 1
                        elif pending['valid']:
                            check('offer_deck_' + pending['kind'], pending['count'], pile_m[i], i, t)
                        else:
                            stats['offer_deck_changed_' + pending['kind']] += 1
                    pending_counts[i].clear()
                    first_combat[i] = False
                    if startup_adds[i]:
                        for pending in pending_takes[i]:
                            pending['valid'] = False
                if not combat:
                    kinds = {int(row[cc['kind']]) for row in o['cand'][i, :o['cand_n'][i]]}
                    category = None
                    if kinds & {model.act['TakeRewardCard'], model.act['PickRewardCard']}:
                        category = 'reward'
                    elif model.act['BuyEntry'] in kinds:
                        category = 'shop'
                    elif gi[g['phase']] == spec.enum_names['RunPhase'].index('RestSite'):
                        category = 'smith'
                    elif gi[g['prompt_kind']] == spec.enum_names['ChoicePromptKind'].index('DeckUpgrade') and gi[g['phase']] == spec.enum_names['RunPhase'].index('Prompt'):
                        category = 'smith'
                    if category:
                        pending_counts[i].append(dict(kind=category, count=int(deck_m[i]), signature=signature, valid=bool(signature_complete)))
                # Independent preview checks count one opportunity per live target.
                sym_slots = np.flatnonzero(o['hand'][i, :, hc['card_id']] == symphony)
                eligible_preview = False
                if combat and gi[g['phase']] == combat_phase and preview_ok[i]:
                    bad_enemy = ~np.isin(o['enemy_powers'][i, :, :, c['enemy_powers']['power_id']],
                                        [0] + [model.ids['powers'][v] for v in ('STRENGTH_POWER', 'WEAK_POWER', 'IMPALED_POWER', 'MINION_POWER')])
                    for hs in sym_slots:
                        if o['hand'][i, hs, hc['enchant_id']] or o['hand'][i, hs, hc['affliction_id']]:
                            continue
                        u = min(int(o['hand'][i, hs, hc['upgrade']]), 1)
                        expected = 6 + (4 + 2*u) * pile_m[i]
                        for enemy in np.flatnonzero(live[i] & ~bad_enemy.any(-1)):
                            eligible_preview = True
                            check('offer_preview', expected, o['hand_dmg'][i, hs, enemy], i, t, nz=True)
                        if eligible_preview:
                            for pending in pending_takes[i][:]:
                                if pending['valid'] and pending['upgrade'] == u:
                                    check('offer_taken_count', pending['count'], pile_m[i], i, t, nz=True)
                                    check('offer_taken_damage', pending['damage'], o['hand_dmg'][i, hs, np.flatnonzero(live[i] & ~bad_enemy.any(-1))[0]], i, t, nz=True)
                                    stats['offer_taken_matched_' + pending['kind']] += 1
                                    pending_takes[i].remove(pending)
                for j, row in enumerate(o['cand'][i, :o['cand_n'][i]]):
                    if offers[i, j, -1]:
                        stats['offer_rows'] += 1
                        kind = 'smith' if offers[i, j, 8] else ('shop' if row[cc['kind']] == model.act['BuyEntry'] else 'reward')
                        stats['offer_rows_' + kind] += 1
                        offer_histogram[kind][int(offers[i, j, 3])] += 1
                    if row[cc['kind']] == model.act['PlayCard']:
                        hs = int(row[cc['hand_slot']])
                        stats['legal_play_candidates'] += 1
                        if 'serpent_form' in masks and not masks['serpent_form'][i, hs] and all(v[i, hs] for k,v in masks.items() if k != 'serpent_form'):
                            stats['serpent_mask_candidates'] += 1
                            stats['serpent_mask_active_motif'] += int(power_amounts['MOTIF_POWER'][i] > 0)
                            stats['serpent_mask_active_vc'] += int(raw_vc[i, hs] > 0)
                        survived = True
                        for name, mask in masks.items():
                            failed = not bool(mask[i, hs])
                            coverage['overlap_' + name] += int(failed)
                            coverage['exclusive_' + name] += int(survived and failed)
                            survived &= not failed
                        assert survived == bool(safe[i, hs])
                        coverage['melody_supported'] += int(safe[i, hs])
                        coverage['damage_supported'] += int(safe[i, hs] and damage_guard[i, hs])
                        coverage['serrated_expiry'] += int(safe[i, hs] and not damage_guard[i, hs])
                        if safe[i, hs] and not args.skip_plays:
                            tasks.append((i, j, hs, int(row[cc['target_slot']])))
                    elif row[cc['kind']] == model.act['EndTurn'] and not args.skip_boundaries:
                        boundary_tasks.append((i, j))
                # Track actual acquisition using the pre-action offer prediction. Any
                # subsequent permanent deck edit invalidates this longitudinal check.
                chosen = int(rows[t]['action'])
                if offers[i, chosen, -1] and not offers[i, chosen, 8]:
                    row = o['cand'][i, chosen]
                    up = 0
                    kind = 'shop' if row[cc['kind']] == model.act['BuyEntry'] else 'reward'
                    buf = 'shop' if kind == 'shop' else ('reward_choices' if row[cc['kind']] == model.act['TakeRewardCard'] else 'card_reward')
                    up = int(o[buf][i, int(row[cc['option_index']]), c[buf]['upgrade']])
                    expected_signature = tuple(sorted(signature + ((symphony, up),)))
                    pending_takes[i].append(dict(signature=expected_signature, valid=True, upgrade=min(up, 1),
                                                 count=int(offers[i, chosen, 1]), damage=int(offers[i, chosen, 3]), kind=kind))
                    stats['offer_taken'] += 1
                # Extra combat cards are excluded using pre-action causes, never by
                # checking whether the expected melody count happens to match later.
                cause = False
                chosen_row = o['cand'][i, chosen]
                if combat:
                    if chosen_row[cc['kind']] == model.act['PlayCard']:
                        cid = int(chosen_row[cc['card_id']])
                        cause = not bool(model.simple[cid]) and cid != symphony
                    elif chosen_row[cc['kind']] == model.act['EndTurn']:
                        cause = not draw_guard[i] or bool(o['enemy_intents'][i, ..., c['enemy_intents']['card_count']].any())
                    elif chosen_row[cc['kind']] != model.act['DiscardPotion']:
                        cause = True
                    if cause:
                        for pending in pending_takes[i]:
                            pending['valid'] = False
                previous_combat[i] = combat
            # EndTurn branches always start at the visible current state. Mismatches
            # outside the prospective guards remain diagnostics with full hazard counts.
            for off in range(0, len(boundary_tasks), slots):
                task = boundary_tasks[off:off+slots]
                dst = np.arange(n, n+len(task), dtype=np.int32)
                env.branch([v[0] for v in task], dst, determinized=True, seed=20261116+t)
                actions = np.full(n+slots, -1, np.int32)
                for d, (_, j) in zip(dst, task):
                    actions[d] = j
                after = env.step(actions, copy=True)[0]
                for d, (i, j) in zip(dst, task):
                    stats['boundary_branches'] += 1
                    natural = after['global_i'][d, g['is_combat']] and after['global_i'][d, g['turn']] > o['global_i'][i, g['turn']]
                    if not natural:
                        stats['boundary_no_next_decision'] += 1
                        continue
                    for family, observable in (('roots', 'STRETCH_POWER'), ('archery', 'AIM_POWER')):
                        oid = model.ids['powers'][observable]
                        before_amt = sum(r[pc['amount']] for r in o['powers_player'][i] if r[pc['power_id']] == oid)
                        after_amt = sum(r[pc['amount']] for r in after['powers_player'][d] if r[pc['power_id']] == oid)
                        predicted, guard = boundary[family]
                        column = 'stretch' if family == 'roots' else 'aim'
                        emitted_amount = emitted[i, :, BOUNDARY.index(column)].sum()
                        if guard[i]:
                            check('export_' + family, predicted[i], emitted_amount, i, t, j, predicted[i] != 0)
                        check('diagnostic_' + family, predicted[i], after_amt-before_amt, i, t, j, predicted[i] != 0)
                        if guard[i]:
                            check('boundary_' + family, predicted[i], after_amt-before_amt, i, t, j, predicted[i] != 0)
                            source_name = 'HIDDEN_ROOTS_POWER' if family == 'roots' else 'ARCHERY_POWER'
                            if power_amounts[source_name][i] != 0:
                                check('boundary_' + source_name, predicted[i], after_amt-before_amt, i, t, j, True)
                            if family == 'archery' and storyteller[i]:
                                check('boundary_storyteller', predicted[i], after_amt-before_amt, i, t, j, True)
                    block_prediction, block_guard = boundary['block_hp']
                    if block_guard[i]:
                        for family, present in (('plating', power_amounts['PLATING_POWER'][i] > 0),
                                                ('orichalcum', orichalcum[i] and o['global_i'][i, g['block']] == 0)):
                            if present:
                                check('boundary_' + family, block_prediction[i], after['global_i'][d, g['hp']], i, t, j, True)
                    for family, field in (('energy', 'energy'), ('draw', 'hand_n')):
                        predicted, guard = boundary[family]
                        if guard[i]:
                            source = ('ENERGY_NEXT_TURN_POWER', 'RADIANCE_POWER') if family == 'energy' else ('DRAW_CARDS_NEXT_TURN_POWER', 'CLARITY_POWER', 'MIND_ROT_POWER')
                            present = any(power_amounts[name][i] != 0 for name in source)
                            if family == 'energy':
                                check('export_energy', predicted[i], o['global_i'][i, g['max_energy']] + emitted[i, 1, BOUNDARY.index('energy')], i, t, j, present)
                            else:
                                check('export_draw', boundary['draw_request'][i], max(0, 5 + emitted[i, 1, BOUNDARY.index('draw_requested')]), i, t, j, present)
                            check('boundary_' + family, predicted[i], after['global_i'][d, g[field]], i, t, j, present)
                            for name in source:
                                if power_amounts[name][i] != 0:
                                    check('boundary_' + name, predicted[i], after['global_i'][d, g[field]], i, t, j, True)
            for off in range(0, len(tasks), slots):
                task = tasks[off:off+slots]
                dst = np.arange(n, n+len(task), dtype=np.int32)
                env.branch([v[0] for v in task], dst, determinized=True, seed=20261116+t)
                actions = np.full(n+slots, -1, np.int32)
                for d, (_, j, _, _) in zip(dst, task):
                    actions[d] = j
                after = env.step(actions, copy=True)[0]
                for d, (i, j, hs, tg) in zip(dst, task):
                    got = after['arrows'][d, [c['arrows']['melody_'+k] for k in ('wah', 'cho', 'ki')]]
                    check('melody', melody[i, hs, 3:6], got, i, t, j, bool(melody[i, hs, :3].any()))
                    if damage_guard[i, hs]:
                        all_target = o['hand'][i, hs, hc['target']] == model.target['AllEnemies']
                        targeted = np.arange(len(live[i])) == tg
                        direct = o['hand_dmg'][i, hs] * hits[i, hs] * live[i] * (all_target | targeted)
                        predicted = direct + scope[i, hs, 0] * live[i]
                        observed = o['enemies'][i, :, ec['hp']] + o['enemies'][i, :, ec['block']] - after['enemies'][d, :, ec['hp']] - after['enemies'][d, :, ec['block']]
                        check('direct_comparator', predicted, observed, i, t, j)
                        if scope[i, hs, 0] != 0:
                            check('violent_active_fresh', predicted, observed, i, t, j, True)
                    if power_amounts['MOTIF_POWER'][i] > 0 and draw_guard[i]:
                        requested = int(se[i, hs, 1])
                        room = max(0, 11-int(o['global_i'][i, g['hand_n']]))
                        supply = int(o['global_i'][i, g['draw_n']] + o['global_i'][i, g['discard_n']])
                        observed = int(after['global_i'][d, g['hand_n']] - o['global_i'][i, g['hand_n']] + 1)
                        can_draw = power_amounts['NO_DRAW_POWER'][i] == 0 and not fiddle[i]
                        if can_draw and room >= requested and supply >= requested:
                            check('motif_requested', requested, observed, i, t, j, requested != 0)
                        check('motif_realized', se[i, hs, 2], observed, i, t, j, requested != 0)
            actions = np.full(n+slots, -1, np.int32)
            for i, (_, rows) in enumerate(games):
                if t < len(rows):
                    actions[i] = rows[t]['action']
            o = env.step(actions, copy=True)[0]
            if t % 100 == 0:
                Path(args.out + '.partial').write_text(json.dumps(report(), indent=2))
                print(t, 'decisions', stats['decision_states'], 'plays', stats['legal_play_candidates'],
                      'misses', {k: stats[k]-stats[k.removesuffix('_n')+'_ok'] for k in list(stats) if k.endswith('_n')}, flush=True)
        actual = env.state_hash()[:n]
        stats['replay_hash_n'] = n
        stats['replay_hash_ok'] = sum(f'{int(h):016x}' == hashes.get(seed) for h, (seed, _) in zip(actual, games))
        for rows in pending_takes:
            for row in rows:
                stats['offer_taken_unmatched_valid' if row['valid'] else 'offer_taken_excluded_change'] += 1
        result = report()
        Path(args.out).write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    main()
