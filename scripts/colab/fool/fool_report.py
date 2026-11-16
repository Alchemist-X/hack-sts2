#!/usr/bin/env python3
"""fool_report.py RUN --line-env FILE [--out DIR] [--dry-run]   (final stage, on the VM; standard library only)

The result summary for the user, in plain Chinese: RUN/final/summary.md (to read) and RUN/final/summary.json (the same
numbers). Inputs, all optional (whatever is missing is reported as missing, never guessed):
  RUN/evals/baseline/<tag>        the start on the run's two in-training sets (line.env EVAL_SET = periodic, EVAL_AT_SET
                                  = watch; tag = fool_common.set_tag: a0 / a10 for the dev sets, a10ab for
                                  fool-a10-ab-s512); run 1: fool-a0-dev-s128 / fool-a10-dev-s128
  RUN/evals/final/<tag>           the newest checkpoint on the same seeds, same bundle, same device
  RUN/evals/final/best-<tag>      best.pt (selected on the periodic set itself: shown, marked as selected, never the
                                  headline)
  RUN/evals/final/ab-{start,final}  run 2 on: the start and the newest checkpoint on the frozen final-only A/B set
                                  (line.env AB_SET: fool-a10-ab-s512 in run 2, fool-a10-ab2-s512 from fool-a10-10 on,
                                  512 seeds), paired: the headline
  RUN/evals/final/checkpoint.txt  which checkpoint the final evaluations used
  RUN/phases.jsonl                the learning-rate phases the chain ran ({name, lr, start_update, end_update, why})
  RUN/guard.jsonl, RUN/alerts.jsonl, RUN/metrics.jsonl, RUN/evals.jsonl, RUN/stage0.json, RUN/final/stop_reason.txt
The verdict wording follows the paired 95 % interval only: entirely above 0 = higher than the start, entirely below =
lower, otherwise not distinguishable from the start on these seeds. Every set is named in the text (which one is the
periodic set that drove the automatic decisions, which the watch set, which the final-only test).
--dry-run: prints the summary to stdout and writes nothing.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402

ROLE_CN = {"periodic": "训练中的定期评测集", "watch": "训练中的对照集"}


def set_name(seedset: str) -> str:
    """Display name of a seed set: difficulty, game count, the set's own name."""
    asc = "A10（进阶 10）" if "-a10-" in seedset else "A0（基础难度）"
    n = C.set_games(seedset)
    return f"{asc} {n} 局集 {seedset}" if n else f"{asc} {seedset}"


def run_set_list(env: dict) -> list:
    """(tag, seedset, display name, role, eval_at) of the run's two in-training sets, periodic first."""
    return [(x["tag"], x["seedset"], set_name(x["seedset"]), "periodic" if x["primary"] else "watch", x["eval_at"])
            for x in C.run_sets(env)]


def f4(x):
    return "—" if x is None else f"{x:.4f}"


def signed4(x):
    return "—" if x is None else f"{x:+.4f}"


def pct(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def verdict(p) -> str:
    if not p:
        return "无法比较（缺少起点或最终评测）"
    if p["lo"] > 0:
        return "高于起点（配对区间全部大于 0）"
    if p["hi"] < 0:
        return "低于起点（配对区间全部小于 0）"
    return "与起点分不开（配对区间包含 0）"


def build(run: Path, env: dict) -> dict:
    res = {"run": run.name, "generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    metrics = C.read_jsonl(run / "metrics.jsonl")
    st = C.read_json(run / "status.json", {}) or {}
    start_u = int(env.get("START_UPDATE", C.START_UPDATE))
    trained = [r for r in metrics if int(r.get("update") or 0) > start_u]
    res["updates"] = {"start": start_u, "end": st.get("update"),
                      "trained": (int(st.get("update") or start_u) - start_u) if st.get("update") else 0}
    w = [C.num(r.get("wall_s")) for r in trained if C.num(r.get("wall_s")) is not None]
    res["train_hours"] = round((w[-1] - w[0]) / 3600, 2) if len(w) >= 2 else None
    ei_rows = [r for r in trained if "ei_searched" in r]
    if str(env.get("EI", "0")) == "1":
        def average(key):
            values = [r[key] for r in ei_rows if isinstance(r.get(key), (int, float))]
            return sum(values) / len(values) if values else None
        def weighted(key, count_key):
            rows = [r for r in ei_rows if isinstance(r.get(key), (int, float)) and r.get(count_key, 0)]
            count = sum(r[count_key] for r in rows)
            return sum(r[key] * r[count_key] for r in rows) / count if count else None
        def latest(key):
            values = [r[key] for r in ei_rows if C.finite(r.get(key))]
            return values[-1] if values else None
        searched = sum(r.get("ei_searched", 0) for r in ei_rows)
        accepted = sum(r.get("ei_accepted", 0) for r in ei_rows)
        search_s = sum(r.get("ei_search_s", 0) for r in ei_rows)
        core_s = sum(r.get("t_total_s", 0) - r.get("t_eval_s", 0) - r.get("t_ckpt_s", 0) for r in ei_rows)
        res["expert_iteration"] = dict(labels_per_update=average("ei_accepted"), searched=searched, accepted=accepted,
            acceptance=accepted / searched if searched else None,
            search_network_agreement=weighted("ei_search_network_agreement", "ei_agreement_count"),
            audit_agreement=weighted("ei_audit_agreement", "ei_audit_valid"),
            audit_rank_correlation=weighted("ei_audit_rank_correlation", "ei_audit_rank_count"),
            share_of_time=search_s / core_s if core_s else None, imitation_kl=average("ei_imitation_kl"),
            # what decides whether the labels help: the gain is cumulative over audited labels, so the last row holds it
            independent_gain=latest("ei_independent_gain"), independent_gain_se=latest("ei_independent_gain_se"),
            independent_gain_n=latest("ei_independent_gain_n"),
            gate_off=(bool(ei_rows[-1]["ei_gate_off"]) if ei_rows and ei_rows[-1].get("ei_gate_off") is not None else None),
            gate_off_updates=sum(1 for r in ei_rows if r.get("ei_gate_off")),
            gradient_norm_ratio=average("ei_gradient_norm_ratio"), gradient_scale=average("ei_gradient_scale"),
            label_move=average("ei_label_move"), probe_policy_kl_combat=average("ei_probe_policy_kl_combat"),
            dropped_roots=(sum(C.num(r.get("ei_dropped_roots")) or 0 for r in ei_rows)
                           if any(r.get("ei_dropped_roots") is not None for r in ei_rows) else None),
            search_share=average("ei_search_share"), ppo_updates_per_hour=average("ei_ppo_updates_per_hour"),
            stage0=C.read_json(run / "stage0-ei.json", {}),
            comparison="same start checkpoint and sampling seed, equal wall clock, final checkpoint by deadline",
            primary=f"network alone on {env.get('EVAL_SET')} and final {env.get('AB_SET')}",
            periodic_games=C.set_games(env.get("EVAL_SET", "")), secondary="S1 on first 128 final games")
    res["env_steps"] = st.get("env_steps")
    b = C.budget(env)
    now = time.time()
    res["units_est"] = round(C.units_used(env, now), 1) if b["created"] else None
    res["budget_units"] = b["budget_units"]
    res["units_per_hour_assumed"] = b["units_per_hour"]
    res["phases"] = C.read_jsonl(run / "phases.jsonl")
    res["guard"] = C.read_jsonl(run / "guard.jsonl")
    try:
        res["stop_reason"] = (run / "final" / "stop_reason.txt").read_text().strip()
    except OSError:
        res["stop_reason"] = None
    s0 = C.read_json(run / "stage0.json", {}) or {}
    res["stage0"] = {"pass": s0.get("pass"), "s_per_update": s0.get("s_per_update"),
                     "failed": [c["check"] for c in s0.get("checks", []) if not c["ok"] and not c["warn_only"]]}
    try:
        res["final_checkpoint"] = (run / "evals" / "final" / "checkpoint.txt").read_text().strip()
    except OSError:
        res["final_checkpoint"] = None
    res["sets"] = {}
    every = {"periodic": env.get("EVAL_EVERY") or "100", "watch": env.get("EVAL_AT_EVERY") or "300"}
    for tag, sset, name, role, at in run_set_list(env):
        bdir, fdir = run / "evals" / "baseline" / tag, run / "evals" / "final" / tag
        base, fin = C.eval_overview(bdir), C.eval_overview(fdir)
        p = C.paired(C.game_progress(fdir), C.game_progress(bdir)) if (base and fin) else None
        curve = [[r.get("update"), round(C.num(r["progress_mean"]), 4), r.get("wins")]
                 for r in C.eval_rows(run, sset, eval_at=at)]
        res["sets"][tag] = {"seedset": sset, "name": name, "role": role, "every": every[role],
                            "games": C.set_games(sset), "baseline": base, "final": fin, "paired": p,
                            "verdict": verdict(p), "curve": curve}
    ptag = C.run_sets(env)[0]["tag"]
    res["primary"] = {"tag": ptag, "seedset": C.run_sets(env)[0]["seedset"]}
    res["ascension"] = int(env.get("ASCENSION", 0) or 0)
    res["start_desc"] = env.get("START_DESC") or "Silent 学生 u4440 转换后的模型（三组输入全开）"
    bd = run / "evals" / "final" / f"best-{ptag}"
    best = C.eval_overview(bd)
    res["best_a0"] = None
    if best:
        p = C.paired(C.game_progress(bd), C.game_progress(run / "evals" / "baseline" / ptag))
        res["best_a0"] = {"final": best, "paired": p, "tag": ptag}
    res["ab"] = None
    ab_s, ab_f = run / "evals" / "final" / "ab-start", run / "evals" / "final" / "ab-final"
    os_, of_ = C.eval_overview(ab_s), C.eval_overview(ab_f)
    if os_ or of_:
        p = C.paired(C.game_progress(ab_f), C.game_progress(ab_s)) if (os_ and of_) else None
        ab_set = env.get("AB_SET") or C.AB_SET
        res["ab"] = {"seedset": ab_set, "name": set_name(ab_set), "start": os_, "final": of_, "paired": p,
                     "verdict": verdict(p)}
    res["search_final"] = None
    if env.get("SEARCH_FINAL"):
        search = C.read_json(run / "evals" / "final" / "ab-final-search" / "report.json", {}) or {}
        normal_cfg = C.read_json(ab_f / "config.json", {}) or {}
        if (not isinstance(search, dict) or search.get("preset") != env["SEARCH_FINAL"] or
                search.get("requested_games") != int(env.get("SEARCH_FINAL_GAMES") or 128) or
                (normal_cfg.get("weights_hash") and search.get("weights_hash") != normal_cfg["weights_hash"])):
            search = {}
        res["search_final"] = dict(search, preset=env["SEARCH_FINAL"],
                                   requested_games=int(env.get("SEARCH_FINAL_GAMES") or 128),
                                   games=search.get("games", 0), status=search.get("status", "未完成或未运行"))
    alerts = C.read_jsonl(run / "alerts.jsonl")
    by_rule = {}
    for a in alerts:
        by_rule[a.get("rule")] = by_rule.get(a.get("rule"), 0) + 1
    res["alerts"] = by_rule
    last = trained[-1] if trained else {}
    res["last_row"] = {k: last.get(k) for k in ("update", "lr", "progress_mean", "approx_kl", "entropy",
                                                 "explained_variance", "env_steps_per_s")}
    abl = {}
    for r in trained:
        for k, v in r.items():
            if k.startswith(("inputs.fool_", "inputs.v3_", "inputs.v4_")) and k.endswith(".ablate_kl") and C.finite(v):
                abl[k[len("inputs."):-len(".ablate_kl")]] = float(v)
    res["fool_inputs_ablate_kl"] = abl
    return res


def boss_line(ov) -> str:
    if not ov:
        return "—"
    b = ov.get("boss", {}).get("1")
    if not b:
        return "无人进入"
    return f"{b['won']}/{b['entered']}"


def _ei_num(v) -> str:
    """A metric for the EI lines: "—" when missing or not a number (an old trainer does not log it)."""
    x = C.num(v)
    if x is None or not math.isfinite(x):
        return "—"
    return f"{x:.4g}"


def markdown(r: dict) -> str:
    L = [f"# 愚者（FOOL）训练结果：{r['run']}", "", f"生成时间 {r['generated']}。", ""]
    sets = list(r["sets"].values())
    L += ["## 结论", ""]
    ab = r.get("ab")
    if ab:
        p, so, fo = ab["paired"], ab["start"] or {}, ab["final"] or {}
        if p:
            ng = fo.get("games") or so.get("games") or "—"
            L.append(f"- **主结论（最终测试集 {ab['seedset']}，{ng} 个冻结种子，训练中从未使用，只在最后用一次）**："
                     f"最终 {f4(fo.get('mean'))}，起点 "
                     f"{f4(so.get('mean'))}，配对差 {p['mean']:+.4f}（95% 区间 {p['lo']:+.4f} 到 {p['hi']:+.4f}）——"
                     f"{ab['verdict']}；通关 起点 {so.get('wins', '—')}/{so.get('games', '—')}（"
                     f"{pct(so.get('win_lo'))}–{pct(so.get('win_hi'))}），最终 {fo.get('wins', '—')}/{fo.get('games', '—')}（"
                     f"{pct(fo.get('win_lo'))}–{pct(fo.get('win_hi'))}）。")
        else:
            L.append(f"- 主结论（{ab['seedset']}）：缺少起点或最终的评测，无法配对。")
    for s in sets:
        p = s["paired"]
        name = f"{s['name']}（{ROLE_CN.get(s.get('role'), '')}）"
        if p:
            L.append(f"- {name}：最终 {f4(s['final']['mean'])}，起点 {f4(s['baseline']['mean'])}，配对差 "
                     f"{p['mean']:+.4f}（95% 区间 {p['lo']:+.4f} 到 {p['hi']:+.4f}）——{s['verdict']}。")
        else:
            L.append(f"- {name}：{s['verdict']}。")
    wl = []
    for s in sets:
        w = (s["final"] or {}).get("wins")
        wl.append(f"{s['seedset']} {w if w is not None else '—'} / {s.get('games') or '—'}")
    if ab:
        w = (ab["final"] or {}).get("wins")
        wl.append(f"{ab['seedset']} {w if w is not None else '—'} / {(ab['final'] or {}).get('games') or '—'}")
    L.append("- 通关局数（最终检查点）：" + "，".join(wl) + "。")
    per = [s for s in sets if s.get("role") == "periodic"]
    wat = [s for s in sets if s.get("role") == "watch"]
    note = "这些数字只来自一次训练；配对区间包含 0 时不能说训练有效。"
    if per:
        note += (f"训练中每 {per[0]['every']} 次更新在 {per[0]['seedset']}（{per[0].get('games') or '?'} 局）上评测，"
                 "并用它做过自动决策（降学习率、停止、best.pt），所以它上面的最终数字不是干净的留出测试。")
    if wat:
        note += (f"{wat[0]['seedset']}（{wat[0].get('games') or '?'} 局）每 {wat[0]['every']} 次更新评测一次，"
                 "只用来和以前的曲线对照（也参与“低于起点就停止”的规则）。")
    if ab:
        note += f"最终测试集 {ab['seedset']} 训练中从未使用，只在最后评测一次，是干净的。"
    L += ["", note, ""]

    L += ["## 运行概况", ""]
    u = r["updates"]
    L.append(f"- 起点：{r.get('start_desc')}，角色 FOOL，训练难度 A{r.get('ascension', 0)}，无老师。")
    L.append(f"- 更新次数：{u['start']} → {u['end']}（训练 {u['trained']} 次更新），训练时长约 "
             f"{r['train_hours'] if r['train_hours'] is not None else '—'} 小时。")
    L.append(f"- 算力：按每小时 {r['units_per_hour_assumed']} 单位估算，约用 {r['units_est'] if r['units_est'] is not None else '—'}"
             f" 单位（预算 {r['budget_units']:g}）；准确数字以 Colab 页面为准。")
    L.append(f"- 第 0 阶段（GPU 冒烟）：{'通过' if r['stage0'].get('pass') else '未通过或缺失'}"
             + (f"，每次更新约 {r['stage0']['s_per_update']:.1f} 秒" if r['stage0'].get('s_per_update') else "")
             + (f"；失败项 {', '.join(r['stage0']['failed'])}" if r['stage0'].get('failed') else "") + "。")
    L.append(f"- 训练结束原因：{r['stop_reason'] or '—'}。")
    L.append(f"- 最终评测用的检查点：{r['final_checkpoint'] or '—'}（最新的检查点，不挑选）。")
    if r.get("expert_iteration"):
        ei = r["expert_iteration"]
        f = _ei_num
        L.append(f"- Expert Iteration 每次更新标签 {f(ei['labels_per_update'])}，接受率 {f(ei['acceptance'])}，"
                 f"搜索与网络一致率 {f(ei['search_network_agreement'])}，R8/R32 审计一致率 {f(ei['audit_agreement'])}，"
                 f"秩相关 {f(ei['audit_rank_correlation'])}，搜索时间占比 {f(ei['share_of_time'])}。")
        L.append(f"- 标签是否有用：独立复核增益 {f(ei.get('independent_gain'))} ± {f(ei.get('independent_gain_se'))}"
                 f"（{f(ei.get('independent_gain_n'))} 个复核标签），模仿开关"
                 f"{'已关' if ei.get('gate_off') else ('开' if ei.get('gate_off') is not None else ' —')}"
                 f"（关闭 {f(ei.get('gate_off_updates'))} 次更新）。模仿梯度比 {f(ei.get('gradient_norm_ratio'))}、"
                 f"缩放 {f(ei.get('gradient_scale'))}，模仿 KL {f(ei.get('imitation_kl'))}，标签移动 {f(ei.get('label_move'))}，"
                 f"战斗策略 KL {f(ei.get('probe_policy_kl_combat'))}，丢弃根 {f(ei.get('dropped_roots'))}，"
                 f"搜索占比 {f(ei.get('search_share'))}，每小时 PPO 更新 {f(ei.get('ppo_updates_per_hour'))}。")
        L.append("- 两臂使用相同起点检查点和采样种子、相等墙钟预算，按截止时间取最终检查点。"
                 f"主指标为网络单独在定期 {ei['periodic_games']} 局集及最终集的结果，第二指标为最终集前 128 局的 S1。")
    if r["phases"]:
        L += ["", "| 阶段 | 学习率 | 更新区间 | 结束原因 |", "| --- | --- | --- | --- |"]
        for p in r["phases"]:
            L.append(f"| {p.get('name')} | {p.get('lr')} | {p.get('start_update')} → {p.get('end_update', '—')} | "
                     f"{p.get('why', '—')} |")
    if r["guard"]:
        L += ["", "自动规则触发："]
        for g in r["guard"]:
            L.append(f"- {g.get('time')} 更新 {g.get('update')}：{g.get('action')}（{g.get('rule')}）{g.get('reason')}")

    L += ["", "## 最终评测（贪心策略，循环破除关闭，同一批种子与起点配对）", "",
          "| 测试集 | 起点平均进度 [95%] | 最终平均进度 [95%] | 配对差 [95%] | 好/差/同 | 通关（Wilson 95%） | 第一幕 Boss 胜/进入（起点 → 最终） |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    rows_ = ([dict(ab, baseline=ab["start"], name=ab["name"] + "（最终测试）N 网络单独")] if ab else []) + sets
    search = r.get("search_final")
    if search:
        rows_.append(dict(name=f"S 带战斗搜索 {search['preset']}，{search['games']} 局（同局 N → S）",
                          baseline=search.get("network"), final=search.get("search"), paired=search.get("paired")))
    for s in rows_:
        bo, fo, p = s["baseline"] or {}, s["final"] or {}, s["paired"]
        name = s["name"] if s.get("role") is None else f"{s['name']}（{ROLE_CN.get(s['role'], '')}）"
        L.append(f"| {name} | {f4(bo.get('mean'))} [{f4(bo.get('lo'))}, {f4(bo.get('hi'))}] | {f4(fo.get('mean'))} "
                 f"[{f4(fo.get('lo'))}, {f4(fo.get('hi'))}] | "
                 + (f"{signed4(p['mean'])} [{signed4(p['lo'])}, {signed4(p['hi'])}] | {p['better']}/{p['worse']}/{p['same']}"
                    if p else "— | —")
                 + f" | {fo.get('wins', '—')}（{pct(fo.get('win_lo'))}–{pct(fo.get('win_hi'))}） | "
                 f"{boss_line(s['baseline'])} → {boss_line(s['final'])} |")
    if search:
        L += ["", f"S 带战斗搜索 {search['preset']} 完成 {search['games']}/{search['requested_games']} 局，"
              f"状态 {search['status']}，该行以最终检查点在同局的 N 网络单独结果为对照，两个设置分别报告，S 的结果包含搜索计算。"]
    if r.get("best_a0"):
        b = r["best_a0"]
        p = b["paired"]
        bn = (r["sets"].get(b.get("tag")) or {}).get("seedset") or b.get("tag", "a0")
        L += ["", f"另：训练中 {bn} 评测最好的检查点（best.pt，是在这个开发集上挑出来的，有选择偏差，只作参考）：{f4(b['final']['mean'])}"
              + (f"，配对差 {p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}]" if p else "") + "。"]

    L += ["", "## 训练中的评测", ""]
    for s in sets:
        c = s["curve"]
        L.append(f"- {s['name']}（{ROLE_CN.get(s.get('role'), '')}，每 {s.get('every')} 次更新）：" + ("，".join(f"u{x[0]} {x[1]:.4f}" for x in c) if c else "没有"))
    L += ["", "## 监控要点", ""]
    lr = r["last_row"]
    if lr.get("update") is not None:
        L.append(f"- 最后一行（u{lr['update']}）：学习率 {lr.get('lr')}，采样进度 {lr.get('progress_mean')}，approx_kl "
                 f"{lr.get('approx_kl')}，熵 {lr.get('entropy')}，价值解释方差 {lr.get('explained_variance')}，每秒环境步 "
                 f"{lr.get('env_steps_per_s')}。")
    if r["fool_inputs_ablate_kl"]:
        L.append("- 愚者专用输入（fool_*）、v3 输入（v3_*）和 v4 触发输入（v4_*，有的话）的使用程度（关掉该输入时策略变化的 KL，0 表示网络没用它）："
                 + "，".join(f"{k} {v:.2e}" for k, v in sorted(r["fool_inputs_ablate_kl"].items())) + "。")
    L.append("- 告警：" + ("，".join(f"{k} {v} 次" for k, v in sorted(r["alerts"].items())) if r["alerts"] else "没有") + "。")
    L += ["", "## 没有验证的事", "",
          "- 本报告只看这一组训练；同一起点若另有对照组，要把两组在最终测试集上的结果放在一起比。单组内小于约 0.02 的差别读不出来。",
          "- 模拟器里愚者的箭矢槽位还没和真实游戏对过（录像里没有这项）；A1 以上的难度只按源码移植，没有对过真实游戏。",
          "- 效果描述表只有作者自己审过。",
          "- 算力单位是按每小时估算的，以 Colab 页面上的实际扣费为准。", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--line-env", required=True)
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    run = Path(a.run)
    try:
        r = build(run, C.read_env(a.line_env))
        md = markdown(r)
    except Exception as e:      # the report must exist even when something is malformed
        r = {"run": run.name, "error": f"{type(e).__name__}: {e}"}
        md = f"# 愚者（FOOL）训练结果：{run.name}\n\n报告生成失败：{r['error']}。原始文件在桶里的运行目录下。\n"
    if a.dry_run:
        sys.stdout.write(md)
        return 0
    out = Path(a.out) if a.out else run / "final"
    out.mkdir(parents=True, exist_ok=True)
    for filename, contents in (("summary.md", md), ("summary.json", json.dumps(r, indent=1, ensure_ascii=False, default=str) + "\n")):
        tmp = out / (filename + ".tmp")
        tmp.write_text(contents, encoding="utf-8")
        tmp.replace(out / filename)
    print(f"wrote {out / 'summary.md'} and summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
