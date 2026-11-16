"""EI isolation, targets, bounded replay and normal trainer/resume entry points."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from sts2vec import VecEnv, PoolSpec

from sts2train.ei import Budget, ExpertIteration, Replay, imitation_loss, policy_target, scratch_slots
from sts2train.ei_env import TrainingView
from sts2train.features import ModelSpec, bind_spec
from sts2train.model import Policy
from sts2train.ppo import MinibatchUpdater, resolve_config, train, weights_hash
from sts2train.seedstream import SeedStream, StreamEnv


def config(**kwargs):
    return resolve_config(dict(dict(ei=True,ei_states=2,ei_share=0,ei_batch_states=1,ei_k=3,ei_r=2,
        ei_rooms="elite+boss",ei_audit_fraction=0,ei_start_update=0,start_mode="stream",stream_lookahead=0,
        stream_prefetch=False,envs=2,threads=2,torch_threads=2,d=16,s=32,heads=2,device="cpu",amp=False,
        compile="off",rollout=16,minibatch=16,epochs=1,eval_every=0,max_updates=2,seed=918), **kwargs))


@pytest.fixture
def workspace(tmp_path):
    cfg=config()
    raw=VecEnv(cfg.envs+scratch_slots(cfg), threads=2,pool=None,auto_reset=False)
    env=StreamEnv(TrainingView(raw,cfg.envs),SeedStream("EIUNIT",("FOOL",),0),lookahead=0,prefetch=False)
    env.reset()
    spec=ModelSpec.from_schema(raw.schema);bind_spec(spec)
    torch.manual_seed(5)
    model=Policy(spec,d=16,s=32)
    ei=ExpertIteration(raw,cfg.envs,model,cfg,torch.device("cpu"),False,tmp_path)
    ei.search.sel_pt = set(range(len(ei.search.pt_names)))
    try:
        for _ in range(40):
            if ei.search.eligible(raw.obs):break
            env.step([0,0])
        assert ei.search.eligible(raw.obs)
        yield cfg,raw,env,model,ei
    finally:env.close()


@pytest.mark.parametrize("kwargs", [dict(start_mode="pool"),dict(overlap="double"),dict(teacher="x"),
    dict(harvest="boss:8"),dict(dual_clip=2),dict(ei_uses=5),dict(ei_share=1),dict(ei_temperature=0),dict(step_cap=600)])
def test_config_restrictions(kwargs):
    with pytest.raises(ValueError):config(**kwargs)


def test_prior_tilt_preserves_mass_and_common_pair_filter():
    prior=np.array([.3,.2,.1,.4],np.float32)
    leaves=np.array([[1,1.2]]*8,np.float32)
    target,reason=policy_target(prior,[0,2],leaves,np.ones((8,2),bool))
    assert reason=="accepted" and target["target_prob"][2]>.1
    np.testing.assert_array_equal(target["target_prob"][[1,3]],prior[[1,3]])
    assert np.isclose(target["target_prob"][[0,2]].sum(),.4)
    assert np.isclose(target["target_prob"].sum(),1)
    valid=np.ones((8,2),bool);valid[:3,0]=False
    assert policy_target(prior,[0,2],leaves,valid)[1]=="common_roots"
    assert policy_target(prior,[0,2],np.ones((8,2)),np.ones((8,2),bool))[1]=="equal_q"


def test_view_reset_restore_episode_translation_and_scratch_exclusion():
    with VecEnv(5,threads=2,pool=None,auto_reset=False) as raw, VecEnv(2,threads=2,pool=None,auto_reset=False) as reference:
        for env in (raw,reference):
            env.pool.add_fresh("FOOL",seed="EIVIEW",ascension=0)
        view=TrainingView(raw,2)
        for _ in range(3):
            view.reset(start_ids=[0,0]);reference.reset(start_ids=[0,0])
            for k,v in reference.buffers.arrays.items():
                assert view.buffers[k].tobytes()==v.tobytes(),k
            view.restore_many([1],[0]);reference.restore_many([1],[0])
            np.testing.assert_array_equal(view.info()["episode_id"],reference.info()["episode_id"])
            view.step([0,0]);reference.step([0,0])
            for k,v in reference.buffers.arrays.items():assert view.buffers[k].tobytes()==v.tobytes(),k
        assert np.all(raw.state_hash([2,3,4])==0)
        for slots in ([2],[-1],[0,2]):
            with pytest.raises(ValueError):view.restore_many(slots,[0]*len(slots))
        assert not hasattr(view,"snapshot") and not hasattr(view,"branch")


def test_guard_live_exact_copy_and_consumed_roots(workspace):
    cfg,raw,env,model,ei=workspace
    search=ei.search
    search._searching=True
    with pytest.raises(PermissionError):search._branch(0,[2],determinized=False)
    with pytest.raises(PermissionError):search._branch(0,[1],determinized=True)
    search._branch(0,[2],determinized=True)
    search._branch(2,[3],determinized=False)
    search._roots.clear()
    with pytest.raises(PermissionError):search._branch(2,[3],determinized=False)
    search._searching=False


def test_search_preserves_live_bytes_seeds_and_all_rngs(workspace):
    cfg,raw,env,model,ei=workspace
    before={k:v[:2].tobytes() for k,v in raw.buffers.arrays.items()}
    hashes=raw.state_hash([0,1]);seeds=copy.deepcopy(env.state_dict())
    torch_state=torch.get_rng_state().clone();numpy_state=np.random.get_state()
    model.train()
    ei.phase(env,1)
    assert model.training
    for k,v in raw.buffers.arrays.items():assert before[k]==v[:2].tobytes(),k
    np.testing.assert_array_equal(hashes,raw.state_hash([0,1]))
    assert seeds==env.state_dict()
    assert torch.equal(torch_state,torch.get_rng_state())
    np.testing.assert_array_equal(numpy_state[1],np.random.get_state()[1])
    assert ei.phase_metrics["ei_searched"]>0


def label_from_public_root(workspace):
    cfg,raw,env,model,ei=workspace
    g=ei.search.eligible(raw.obs)[0]
    obs={k:raw.obs[k][g].copy() for k in model.input_buffers}
    _,lg=ei.search._forward(raw.obs,np.array([g]))
    prior=torch.softmax(torch.tensor(lg[0][0]),0).numpy()
    c=ei.search._candidates(raw.obs,g,int(prior.argmax()),lg[0][0])
    leaf=np.tile(np.linspace(0,1.2,len(c),dtype=np.float32),(2,1))
    target,_=policy_target(prior,c,leaf,np.ones_like(leaf,dtype=bool))
    row=dict(key="unit",obs=obs,candidate_indices=np.array(c),candidate_rows=obs["cand"][c].copy(),
             old_prob=prior,effective_mask=(prior>0),uses=0,created_update=1,provenance=dict(fingerprint=ei.fingerprint,origin="training-stream"),**target)
    return row


def test_imitation_decreases_bounded_replay_and_resume(workspace):
    cfg,raw,env,model,ei=workspace
    row=label_from_public_root(workspace);assert ei.replay.add(row)
    assert not ei.replay.add(copy.deepcopy(row))
    batch=ei.learn_batch([0]);opt=torch.optim.Adam(model.parameters(),lr=2e-3)
    before=float(imitation_loss(model,batch).detach())
    for _ in range(4):
        opt.zero_grad();loss=imitation_loss(model,batch);loss.backward();opt.step();ei.replay.consume([0])
    after=float(imitation_loss(model,batch).detach())
    assert after<before,(before,after)
    (ei.run/"imitation-proof.json").write_text(json.dumps(dict(before=before,after=after,uses=4)))
    state=ei.state_dict()
    resumed=ExpertIteration(raw,2,model,cfg,torch.device("cpu"),False,ei.run,state=state)
    assert resumed.replay.rows[0]["uses"]==4
    np.testing.assert_array_equal(resumed.replay.rows[0]["target_prob"],row["target_prob"])
    assert resumed.replay.plan(2,32)=={}
    assert resumed.select_rng.bit_generator.state==ei.select_rng.bit_generator.state
    bad=copy.deepcopy(state);bad["replay"]["fingerprint"]="foreign"
    with pytest.raises(ValueError):ExpertIteration(raw,2,model,cfg,torch.device("cpu"),False,ei.run,state=bad)


def test_budget_share_uses_measured_cost_and_fixed_count():
    cfg=config(ei_share=.3)
    budget=Budget(cfg);assert budget.count()==2
    budget.observe(.2,2,base=2)
    assert budget.count()==8
    restored=Budget(cfg,budget.state_dict());assert restored.count()==8
    cfg.ei_share=0;assert restored.count()==2


def run_tiny(path, *, ei=False, coefficient=0.0, steps=64, resume=None, trace=None):
    cfg=config(out=str(path),ei=ei,ei_coef=coefficient,max_updates=steps,characters=("FOOL",),
               envs=8,rollout=64,minibatch=64)
    if resume:
        cfg.ei_start_update=resume["config"]["ei_start_update"]
    return train(cfg,log=lambda _:None,resume=resume)


def test_normal_training_off_zero_coefficient_and_atomic_resume(tmp_path,monkeypatch):
    traces=[]
    original=MinibatchUpdater.__call__
    def record(self,*args,**kwargs):
        traces[-1].append(tuple(t.detach().cpu().numpy().tobytes() for t in args[1:6]))
        return original(self,*args,**kwargs)
    monkeypatch.setattr(MinibatchUpdater,"__call__",record)
    results=[]
    for name,enabled,coef in (("off",False,0),("zero",True,0),("on",True,.2)):
        traces.append([])
        results.append(run_tiny(tmp_path/name,ei=enabled,coefficient=coef))
    assert results[0]["weights_hash"]==results[1]["weights_hash"]
    assert traces[0]==traces[1]
    checkpoints=[torch.load(r["last_checkpoint"],weights_only=False) for r in results]
    assert checkpoints[0]["seed_stream"]==checkpoints[1]["seed_stream"]
    assert "expert_iteration" not in checkpoints[0]
    state=checkpoints[2]["expert_iteration"]
    assert state["totals"]["searched"]>0
    assert len(state["replay"]["rows"])>0
    assert all(r["uses"]<=4 for r in state["replay"]["rows"])
    traces.append([])
    resumed=run_tiny(tmp_path/"on",ei=True,coefficient=.2,steps=65,resume=checkpoints[2])
    restored=torch.load(resumed["last_checkpoint"],weights_only=False)["expert_iteration"]
    old_keys={r["key"] for r in state["replay"]["rows"]}
    assert old_keys.issubset({r["key"] for r in restored["replay"]["rows"]})


@pytest.mark.parametrize("v3,v4", [(False,False),(True,False),(False,True),(True,True)])
def test_model_owned_inputs_replay_and_search(workspace,v3,v4):
    from sts2train.ppo import v4_spec
    cfg,raw,env,_,old=workspace
    spec=copy.deepcopy(old.model.spec)
    if v4:spec=v4_spec(spec,spec)
    model=Policy(spec,d=16,s=32,inputs_fool=True,inputs_v3=v3,inputs_v4=v4)
    ei=ExpertIteration(raw,2,model,cfg,torch.device("cpu"),False,old.run)
    ei.search.sel_pt=old.search.sel_pt
    row=label_from_public_root((cfg,raw,env,model,ei))
    assert ei.replay.add(row)
    batch=ei.learn_batch([0])
    assert set(batch["obs"])==set(model.input_buffers)
    assert torch.isfinite(imitation_loss(model,batch))
    ei.phase(env,1)
    assert ei.phase_metrics["ei_searched"]>0


def test_audit_is_a_single_label_and_private_rng_resume(workspace):
    cfg,raw,env,model,ei=workspace
    cfg.ei_audit_fraction=1
    ei.phase(env,1)
    assert ei.phase_metrics["ei_audits"]==ei.phase_metrics["ei_searched"]
    assert ei.phase_metrics["ei_audit_valid"]>0
    assert len(ei.replay.rows)+len(ei.diagnostic_rows)==ei.phase_metrics["ei_accepted"]
    resumed=ExpertIteration(raw,2,model,cfg,torch.device("cpu"),False,ei.run,state=ei.state_dict())
    assert resumed.audit_rng.bit_generator.state==ei.audit_rng.bit_generator.state
    assert resumed.replay.rng.bit_generator.state==ei.replay.rng.bit_generator.state
