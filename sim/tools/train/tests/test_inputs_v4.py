"""V4 gates: independent flags, frozen rules, exact zero switch, outlets and resume."""
import copy
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from sts2vec import VecEnv, PoolSpec, random_actions
from sts2train import resolved
from sts2train.features import ModelSpec, input_buffers, obs_to_torch, check_spec_compat, SpecMismatch
from sts2train.model import Policy, V4_OUTLETS, transplant_v4_state_dict, transplant_optimizer_state
from sts2train.ppo import v4_spec, resolve_config, make_checkpoint, load_checkpoint, transplant_v4_checkpoint
from sts2train.effects import load_tables, spec_record


@pytest.fixture(scope='module')
def data():
    torch.set_num_threads(2)
    with VecEnv(16, threads=2, pool=PoolSpec(characters=('FOOL',), ascension=10, count=16, seed_prefix='TV4'),
                macros='all') as e:
        s=ModelSpec.from_schema(e.schema); e.pool.warm(); o=e.reset(copy=True)
        for _ in range(16):
            o=e.step(random_actions(np.random.default_rng(13),o['cand_n']),copy=True)[0]
        s=v4_spec(s,s)
    return s,o


@pytest.mark.parametrize('flags',[{}, {'inputs_fool':True}, {'inputs_v3':True}, {'inputs_v3':True,'inputs_fool':True},
    {'inputs_v2':True,'inputs_effects':True,'inputs_fool':True,'inputs_v3':True}])
@pytest.mark.parametrize('depth',[0,1])
def test_zero_switch_and_optimizer(data,flags,depth):
    s,o=data; s=copy.deepcopy(s)
    if flags.get('inputs_effects'): s.effects=spec_record(load_tables(),{k:s.vocab[k] for k in ('cards','powers','relics','potions')})
    arch=dict(d=32,s=64,depth=depth,heads=2,aux_heads=True,deck_counts=True,**flags)
    torch.manual_seed(22); a=Policy(s,**arch)
    torch.manual_seed(22); b=Policy(s,**arch,inputs_v4=True)
    assert all(torch.equal(v,b.state_dict()[k]) for k,v in a.state_dict().items())
    state,_=transplant_v4_state_dict(a.state_dict(),b);b.load_state_dict(state)
    with torch.no_grad():
        old=a(obs_to_torch(o,'cpu',buffers=a.input_buffers),aux=True)
        new=b(obs_to_torch(o,'cpu',buffers=b.input_buffers),aux=True)
    assert torch.equal(old[0],new[0]) and torch.equal(old[1],new[1])
    assert all(torch.equal(old[2][k],new[2][k]) for k in old[2])
    assert b.arch['inputs_v4'] and 'inputs_v4' not in a.arch
    names=[n for n,_ in a.named_parameters()];newnames=[n for n,_ in b.named_parameters()]
    assert newnames[:len(names)]==names
    opt=torch.optim.Adam(a.parameters()); sum(v.sum() for v in a.parameters()).backward();opt.step()
    newopt=transplant_optimizer_state(opt.state_dict(),names,newnames)
    assert len(newopt['state'])==len(opt.state_dict()['state'])
    with pytest.raises(ValueError,match='already'):transplant_v4_state_dict(b.state_dict(),b)


def test_flag_off_never_calls_derived(data,monkeypatch):
    s,o=data
    def fail(*a):raise AssertionError('off called v4')
    monkeypatch.setattr(resolved.Resolved,'forward',fail)
    m=Policy(s,d=32,s=64);m(obs_to_torch(o,'cpu',buffers=m.input_buffers))
    assert not any(k.startswith(('resolved.','v4_')) for k in m.state_dict())


@pytest.mark.parametrize('outlet',V4_OUTLETS)
def test_outlet_gradient_and_effect(data,outlet,monkeypatch):
    s,o=data;m=Policy(s,d=32,s=64,inputs_v4=True)
    orig=m.resolved.forward
    def fake(x):
        v=orig(x)
        key={'v4_hand':'hand','v4_pair':'pair','v4_offer_pair':'offer','v4_relic':'relic',
             'v4_power':'power','v4_global':'global'}[outlet]
        # Fixed heterogeneous inputs also exercise later masked families' attachments.
        v[key]=torch.arange(v[key].numel()).reshape(v[key].shape).float().remainder(7)/7
        return v
    monkeypatch.setattr(m.resolved,'forward',fake)
    x=obs_to_torch(o,'cpu',buffers=m.input_buffers)
    l,v=m(x);(l[l>-1e8].sum()+v.sum()).backward()
    w=getattr(m,outlet).weight
    assert w.grad is not None and w.grad.abs().sum()>0
    old=(l.detach(),v.detach())
    with torch.no_grad():
        w.normal_(std=.5);l,v=m(x)
    assert not torch.equal(old[0],l) or not torch.equal(old[1],v)


def test_masking_and_hidden_order(data):
    s,o=data;r=resolved.Resolved(s);x=obs_to_torch(o,'cpu',buffers=input_buffers(inputs_v4=True))
    f=r(x); y={k:v.clone() for k,v in x.items()}
    # There is no ordered pile input. Permute padded, empty hand rows only.
    y['cand_n'].zero_(); got=r(y)
    assert not got['pair'].any()
    for key in ('relic','power','global','offer'):
        assert torch.isfinite(f[key]).all()
    for name in ('arrows','enemy_arrows','hand_calc','reward_choices'):
        bad=copy.deepcopy(s);bad.cols[name]=dict(bad.cols[name]);bad.cols[name]['unexpected']=999
        with pytest.raises(SpecMismatch):check_spec_compat(bad,s,inputs_v4=True)
    bad=copy.deepcopy(s);bad.resolved_v4['version']=999
    with pytest.raises(ValueError):resolved.Resolved(bad)


def test_transplant_checkpoint_and_frozen_load(data,tmp_path,monkeypatch):
    s,o=data; m=Policy(s,d=32,s=64,aux_heads=True);opt=torch.optim.Adam(m.parameters())
    cfg=resolve_config(dict(d=32,s=64,aux_heads=True));src=tmp_path/'old.pt';dst=tmp_path/'new.pt'
    torch.save(make_checkpoint(m,opt,s,cfg,{'updates':9,'env_steps':128},np.random.default_rng(1),torch.device('cpu')),src)
    transplant_v4_checkpoint(src,dst,s,log=lambda _:None)
    b,_,ck=load_checkpoint(dst,library=s)
    assert ck['arch']['inputs_v4'] and ck['config']['inputs_v4']
    assert ck['updates']==9 and 'transplant_v4' in ck
    with pytest.raises(ValueError):transplant_v4_checkpoint(dst,tmp_path/'twice.pt',s)
    # V4 reconstruction consumes only the saved manifest, not compiler/files.
    monkeypatch.setattr(resolved,'compile_plan',lambda *a: (_ for _ in ()).throw(AssertionError()))
    b,_,_=load_checkpoint(dst)
    assert b.resolved.support==s.resolved_v4['support']


def test_evaluation_paths_and_checkpoint_kinds(data,tmp_path,monkeypatch):
    """Run the actual in-process evaluator and standalone checkpoint loader against a
    spy environment. Changing the v4 candidate outlet changes the selected action.
    best/pinned are produced by the real checkpoint manager, not handwritten files.
    """
    from sts2train import evaluate as E
    from sts2train.runlog import CheckpointManager
    from sts2vec import protocol as PG
    s,o=data; m=Policy(s,d=32,s=64,inputs_v4=True);cfg=resolve_config(dict(d=32,s=64,inputs_v4=True))
    # Candidate-varying adapter inputs are injected at the adapter boundary, while every
    # evaluator uses its normal obs_to_torch and Policy.forward path.
    original=resolved.Resolved.forward
    def features(self,x):
        out=original(self,x);out['pair']=torch.zeros_like(out['pair'])
        out['pair'][...,0]=torch.arange(x['cand'].shape[1]).float()
        return out
    monkeypatch.setattr(resolved.Resolved,'forward',features)
    ctx=SimpleNamespace(num_envs=len(o['cand_n']),live=np.ones(len(o['cand_n']),bool),keys=[str(i) for i in range(len(o['cand_n']))])
    actions=[]
    def fake_eval(ss,act,out_dir,**kwargs):
        (Path(out_dir)/'games').mkdir(parents=True,exist_ok=True)
        for key in ctx.keys:
            (Path(out_dir)/'games'/f'{key}.summary.json').write_text('{}')
        for game in ss['games']:
            (Path(out_dir)/'games'/f'{PG.game_key(game)}.summary.json').write_text('{}')
        actions.append(act(o,ctx));return {'cycles':{'cycles':0,'cycles_rest':0,'cycles_shop':0,'games_with_cycle':0}}
    monkeypatch.setattr(E,'vec_evaluate',fake_eval)
    seedset=PG.load_seedset('fool-a10-dev-s128')
    E.evaluate_model(m,s,seedset,tmp_path/'before',loop_breaker=False,log=lambda _:None,weights_hash='test')
    with torch.enable_grad():
        # Directly optimize this outlet toward a different action, then persist it.
        opt=torch.optim.Adam([m.v4_pair.weight],lr=1.)
        x=obs_to_torch(o,'cpu',buffers=m.input_buffers)
        for _ in range(20):
            opt.zero_grad();l,_=m(x);loss=-torch.log_softmax(l,-1)[:,0].mean();loss.backward();opt.step()
    E.evaluate_model(m,s,seedset,tmp_path/'after',loop_breaker=False,log=lambda _:None,weights_hash='test')
    assert np.any(actions[0]!=actions[1])
    manager=CheckpointManager(tmp_path/'run')
    state=make_checkpoint(m,torch.optim.Adam(m.parameters()),s,cfg,{'updates':1},np.random.default_rng(0),torch.device('cpu'))
    normal=manager.save(state,1);best=manager.mark_best(normal);pinned=manager.pin(normal,1)
    for path in (normal,best,pinned):
        loaded,_,ck=load_checkpoint(path,library=s);assert ck['arch']['inputs_v4']
        # The same loader is the standalone sts2train eval path.
        E.evaluate(seedset,path,tmp_path/path.stem,loop_breaker=False,log=lambda _:None)
        assert np.array_equal(actions[-1],actions[1])


def test_formula_edges(data):
    s,o=data;r=resolved.Resolved(s);r.support.update(melody=True,violent=True,song=True,motif=True,lullaby=True,
                                                   distance=True,boundary=True,offer=True)
    x={k:torch.zeros_like(v[:1]) for k,v in obs_to_torch(o,'cpu',buffers=input_buffers(inputs_v4=True)).items()}
    c=s.cols;g=c['global_i'];h=c['hand'];a=c['arrows'];e=c['enemies']
    x['global_i'][0,g['is_combat']]=1;x['global_i'][0,g['phase']]=1;x['global_i'][0,g['hp']]=80
    x['enemies'][0,0,e['present']]=1;x['enemies'][0,0,e['hp']]=999
    x['hand'][0,0,h['card_id']]=r.ids['cards']['WAH_CHO'];x['hand'][0,0,h['target']]=r.target['AnyEnemy']
    x['powers_player'][0,0,:2]=torch.tensor([r.ids['powers']['VIOLENT_CHORD_POWER'],12])
    x['powers_player'][0,1,:2]=torch.tensor([r.ids['powers']['SONG_PATH_POWER'],7])
    m,se,sc,q,*_=r.melody_features(x)
    assert m[0,0].tolist()==[1,1,0,1,1,0,0] and sc[0,0,0]==12 and se[0,0,0]==7
    x['arrows'][0,a['melody_wah']]=1
    m,se,sc,q,*_=r.melody_features(x);assert sc[0,0,0]==0 and m[0,0,0]==0
    x['global_i'][0,g['phase']]=s.enum_names['RunPhase'].index('Prompt')
    assert not r.melody_features(x)[0].any()
    x['global_i'][0,g['phase']]=1;x['global_i'][0,g['hp']]=0
    assert not r.melody_features(x)[0].any()
    # Remainder distances: hidden three-play counters are ready or unknown.
    x['global_i'][0,g['hp']]=80
    rc=c['relics'];x['relics'][0,0,rc['relic_id']]=r.ids['relics']['SHURIKEN']
    x['relics'][0,0,rc['counter']]=-1
    rr,_,_=r.listener_features(x);assert rr[0,0,4]==1 and rr[0,0,5]==0
    x['relics'][0,0,rc['status']]=s.enum_names['RelicStatus'].index('Active')
    rr,_,_=r.listener_features(x);assert rr[0,0,2]==1 and rr[0,0,5]==1
    x['relics'][0,0,rc['relic_id']]=r.ids['relics']['TUNING_FORK'];x['relics'][0,0,rc['counter']]=9
    rr,_,_=r.listener_features(x);assert rr[0,0,1]==10 and rr[0,0,2]==1
    # Both offer scenarios count a multi-tag card once.
    x['deck'][0,0,c['deck']['card_id']]=r.ids['cards']['WAH_CHO_KI'];x['global_i'][0,g['deck_n']]=1
    cc=c['cand'];x['cand'][0,0,cc['kind']]=r.act['TakeRewardCard'];x['cand'][0,0,cc['option_index']]=0
    x['cand'][0,0,cc['card_id']]=r.ids['cards']['WAH_SYMPHONY']
    x['cand_n'][0]=1
    offer=r.offer_features(x);assert offer[0,0,:6].tolist()==[1,2,10,14,18,4]
    x['reward_choices'][0,0,c['reward_choices']['upgrade']]=1
    offer=r.offer_features(x);assert offer[0,0,2:6].tolist()==[12,18,18,0]


def test_train_and_resume(data,tmp_path):
    from sts2train.ppo import train, plan_run
    run=tmp_path/'train'
    cfg=dict(out=str(run),d=32,s=64,inputs_v4=True,characters=('FOOL',),ascension=10,
             envs=4,threads=2,torch_threads=2,rollout=4,minibatch=16,epochs=1,
             eval_every=0,ckpt_every=1,ckpt_every_min=0,log_every=100,max_updates=1,max_hours=.1,
             macros='all',start_mode='stream')
    config,ck,path=plan_run(cfg,None,log=lambda _:None)
    train(config,log=lambda _:None,resume=ck,resume_path=path,given=cfg)
    m,_,ck=load_checkpoint(run/'checkpoints'/'ckpt-0000001.pt')
    assert ck['arch']['inputs_v4'] and ck['spec']['resolved_v4']['version']==1
    before=ck['spec']['resolved_v4']
    given=dict(out=str(run),max_updates=2,torch_threads=2,threads=2)
    config,ck,path=plan_run(given,str(run/'checkpoints'/'ckpt-0000001.pt'),log=lambda _:None)
    train(config,log=lambda _:None,resume=ck,resume_path=path,given=given)
    _,_,ck=load_checkpoint(run/'checkpoints'/'ckpt-0000002.pt')
    assert ck['spec']['resolved_v4']==before


def test_arrow_synthetic_edges(data):
    s,o=data;r=resolved.Resolved(s);r.support['arrow']=True
    x={k:torch.zeros_like(v[:1]) for k,v in obs_to_torch(o,'cpu',buffers=input_buffers(inputs_v4=True)).items()}
    c=s.cols;ec=c['enemies'];hc=c['hand'];ac=c['arrows'];ea=c['enemy_arrows']
    x['enemies'][0,0,ec['present']]=1
    x['hand'][0,0,hc['card_id']]=r.ids['cards']['QUICK_SHOT'];x['hand'][0,0,hc['target']]=r.target['AnyEnemy']
    safe=torch.zeros((1,10),dtype=torch.bool);safe[0,0]=True
    for n in range(4):
        for count in range(1,4):
            for hits in range(8):
                x['enemy_arrows'][0,0,ea['impaled_arrows']]=n
                x['enemy_arrows'][0,0,ea['hit_counter']]=count if n else 0
                x['arrows'][0,ac['retrieved']]=1
                hs=torch.zeros((1,10));hs[0,0]=hits
                actual,known=r.arrow_features(x,safe,hs)
                left=n;counter=count
                dis=0
                for _ in range(hits):
                    if left:
                        counter-=1
                        if counter==0:left-=1;dis+=1;counter=3
                if not left:counter=3 # new shot impales after the old hits
                assert actual[0,0,0].tolist()==[1,1,dis,dis,0,left+1,counter]
                assert known[0,0,0]
    x['arrows'][0,ac['retrieved']]=0
    x['enemy_arrows'].zero_();actual,known=r.arrow_features(x,safe,torch.zeros((1,10)))
    assert not actual.any() and known[0,0,0]
    x['powers_player'][0,0,0]=r.ids['powers']['QUIETUS_POWER'];x['powers_player'][0,0,1]=1
    assert not r.arrow_features(x,safe,torch.zeros((1,10)))[1].any()


def test_monitor_and_no_scalar_device_sync(data):
    from sts2train import diagnostics as D
    import inspect
    s,o=data;m=Policy(s,d=32,s=64,inputs_v4=True)
    outs=D.find_outlets(m);assert set(V4_OUTLETS)<=set(outs)
    assert all(n in D.OUTLET_BASE for n in V4_OUTLETS)
    probe=D.OutletProbe(m,outs)
    try:
        with torch.no_grad():m(obs_to_torch(o,'cpu',buffers=m.input_buffers))
    finally:probe.close()
    assert all(f"inputs.{n}.active_frac" in probe.ratios() for n in V4_OUTLETS)
    for method in (resolved.Resolved.forward,resolved.Resolved.melody_features,
                   resolved.Resolved.arrow_features,resolved.Resolved.listener_features):
        src=inspect.getsource(method)
        assert '.item(' not in src and '.cpu(' not in src and '.numpy(' not in src



def test_manifest_and_frozen_tables_refuse_drift(data):
    s,o=data
    bad=copy.deepcopy(s);bad.card_tags[10][0] ^= 64
    with pytest.raises(SpecMismatch,match='frozen card tags'):
        check_spec_compat(bad,s,inputs_v4=True)
    base=copy.deepcopy(s);base.resolved_v4=None
    with pytest.raises(SpecMismatch,match='manifest'):
        check_spec_compat(base,s,inputs_v4=True)


def test_disabled_family_values_are_zero(data):
    s,o=data;r=resolved.Resolved(s);x=obs_to_torch(o,'cpu',buffers=input_buffers(inputs_v4=True))
    result=r(x)
    assert not result['offer'].any()
    assert not result['boundary_total'].any()
    assert not result['scope_extra'][...,0].any() # VC heldout failure -> masked
    assert not result['self_extra'][...,resolved.SELF.index('draw_requested')].any()


def test_rare_melody_listener_edges(data):
    s,o=data; r=resolved.Resolved(s)
    r.support.update(motif=True,lullaby=True,lost_lute=True)
    x={k:torch.zeros_like(v[:1]) for k,v in obs_to_torch(o,'cpu',buffers=input_buffers(inputs_v4=True)).items()}
    c=s.cols;g=c['global_i'];h=c['hand'];a=c['arrows'];e=c['enemies']
    x['global_i'][0,g['is_combat']]=1;x['global_i'][0,g['phase']]=1;x['global_i'][0,g['hp']]=80
    x['global_i'][0,g['hand_n']]=9;x['global_i'][0,g['draw_n']]=1
    x['enemies'][0,0,e['present']]=1;x['enemies'][0,0,e['hp']]=999
    x['hand'][0,0,h['card_id']]=r.ids['cards']['WAH_CHO']
    x['powers_player'][0,0,:2]=torch.tensor([r.ids['powers']['MOTIF_POWER'],3])
    x['powers_player'][0,1,:2]=torch.tensor([r.ids['powers']['LULLABY_POWER'],7])
    x['arrows'][0,a['melody_ki']]=1
    m,se,_,q,*_=r.melody_features(x)
    assert m[0,0,6]==1 and se[0,0,0]==7 and se[0,0,1]==6 and se[0,0,2]==1
    x['arrows'][0,a['melody_wah']]=1;x['arrows'][0,a['melody_cho']]=1
    m,se,*_=r.melody_features(x)
    assert m[0,0,6]==0 and se[0,0,0]==0 and se[0,0,1]==0
    x['arrows'][0,a['melody_wah']]=0;x['arrows'][0,a['melody_cho']]=0
    x['powers_player'][0,2,:2]=torch.tensor([r.ids['powers']['LOST_LUTE_POWER'],2])
    m,se,_,q,*_=r.melody_features(x)
    assert se[0,0,resolved.SELF.index('autoplay_requested')]==4
    assert q[0,0,resolved.QUALITY.index('complete_resolution')]==0
    assert not m.any()  # opaque descendants cannot make the post-play melody exact
