#!/usr/bin/env python3
"""fool_report.py RUN --line-env FILE [--out DIR] [--dry-run]   (final stage, on the VM; standard library only)

The result summary for the user, in plain Chinese: RUN/final/summary.md (to read) and RUN/final/summary.json (the same
numbers). Inputs, all optional (whatever is missing is reported as missing, never guessed):
  RUN/evals/baseline/{a0,a10}     the converted start (update 4440) on fool-a0-dev-s128 / fool-a10-dev-s128
  RUN/evals/final/{a0,a10}        the newest checkpoint on the same seeds, same bundle, same device
  RUN/evals/final/best-<tag>      best.pt (selected on the periodic set itself: shown, marked as selected, never the
                                  headline)
  RUN/evals/final/ab-{start,final}  run 2: the start and the newest checkpoint on the frozen final-only A/B set
                                  (fool-a10-ab-s512, 512 seeds), paired: the headline of run 2
  RUN/evals/final/checkpoint.txt  which checkpoint the final evaluations used
  RUN/phases.jsonl                the learning-rate phases the chain ran ({name, lr, start_update, end_update, why})
  RUN/guard.jsonl, RUN/alerts.jsonl, RUN/metrics.jsonl, RUN/evals.jsonl, RUN/stage0.json, RUN/final/stop_reason.txt
The verdict wording follows the paired 95 % interval only: entirely above 0 = higher than the start, entirely below =
lower, otherwise not distinguishable from the start on these 128 seeds.
--dry-run: prints the summary to stdout and writes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402

NAMES = {"a0": "A0（基础难度）", "a10": "A10（进阶 10）"}
SETS = (("a0", C.A0_SET, NAMES["a0"]), ("a10", C.A10_SET, NAMES["a10"]))     # display order (both runs)


def f4(x):
    return "—" if x is None else f"{x:.4f}"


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
    for tag, sset, _ in SETS:
        bdir, fdir = run / "evals" / "baseline" / tag, run / "evals" / "final" / tag
        base, fin = C.eval_overview(bdir), C.eval_overview(fdir)
        p = C.paired(C.game_progress(fdir), C.game_progress(bdir)) if (base and fin) else None
        at = {x["seedset"]: x["eval_at"] for x in C.run_sets(env)}.get(sset, tag == "a10")
        curve = [[r.get("update"), round(C.num(r["progress_mean"]), 4), r.get("wins")]
                 for r in C.eval_rows(run, sset, eval_at=at)]
        res["sets"][tag] = {"seedset": sset, "baseline": base, "final": fin, "paired": p, "verdict": verdict(p),
                            "curve": curve}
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
        res["ab"] = {"seedset": env.get("AB_SET") or C.AB_SET, "start": os_, "final": of_, "paired": p,
                     "verdict": verdict(p)}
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
            if k.startswith("inputs.fool_") and k.endswith(".ablate_kl") and C.finite(v):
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


def markdown(r: dict) -> str:
    L = [f"# 愚者（FOOL）训练结果：{r['run']}", "", f"生成时间 {r['generated']}。", ""]
    a0, a10 = r["sets"]["a0"], r["sets"]["a10"]
    L += ["## 结论", ""]
    ab = r.get("ab")
    if ab:
        p, so, fo = ab["paired"], ab["start"] or {}, ab["final"] or {}
        if p:
            L.append(f"- **主结论（只在最后用一次的 {ab['seedset']}，512 个冻结种子）**：最终 {f4(fo.get('mean'))}，起点 "
                     f"{f4(so.get('mean'))}，配对差 {p['mean']:+.4f}（95% 区间 {p['lo']:+.4f} 到 {p['hi']:+.4f}）——"
                     f"{ab['verdict']}；通关 起点 {so.get('wins', '—')}/{so.get('games', '—')}（"
                     f"{pct(so.get('win_lo'))}–{pct(so.get('win_hi'))}），最终 {fo.get('wins', '—')}/{fo.get('games', '—')}（"
                     f"{pct(fo.get('win_lo'))}–{pct(fo.get('win_hi'))}）。")
        else:
            L.append(f"- 主结论（{ab['seedset']}）：缺少起点或最终的评测，无法配对。")
    for tag, _, name in SETS:
        s = r["sets"][tag]
        p = s["paired"]
        if p:
            L.append(f"- {name}：最终 {f4(s['final']['mean'])}，起点 {f4(s['baseline']['mean'])}，配对差 "
                     f"{p['mean']:+.4f}（95% 区间 {p['lo']:+.4f} 到 {p['hi']:+.4f}）——{s['verdict']}。")
        else:
            L.append(f"- {name}：{s['verdict']}。")
    wins = [(r["sets"][t]["final"] or {}).get("wins") for t in ("a0", "a10")]
    L.append(f"- 通关局数：A0 {wins[0] if wins[0] is not None else '—'} / 128，A10 "
             f"{wins[1] if wins[1] is not None else '—'} / 128。")
    pn = NAMES.get(r.get("primary", {}).get("tag", "a0"), "A0")
    L += ["", "这些数字只来自一次训练、每组 128 个固定种子；配对区间包含 0 时不能说训练有效。训练过程中用 "
          f"{pn} 开发集做过自动决策（降学习率、停止、best.pt），所以它上面的最终数字不是干净的留出测试"
          + ("；512 局的 A/B 集训练中从未使用，是干净的。" if r.get("ab") else "。"), ""]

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
    for tag, _, name in SETS:
        s = r["sets"][tag]
        bo, fo, p = s["baseline"] or {}, s["final"] or {}, s["paired"]
        L.append(f"| {name} | {f4(bo.get('mean'))} [{f4(bo.get('lo'))}, {f4(bo.get('hi'))}] | {f4(fo.get('mean'))} "
                 f"[{f4(fo.get('lo'))}, {f4(fo.get('hi'))}] | "
                 + (f"{p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}] | {p['better']}/{p['worse']}/{p['same']}"
                    if p else "— | —")
                 + f" | {fo.get('wins', '—')}（{pct(fo.get('win_lo'))}–{pct(fo.get('win_hi'))}） | "
                 f"{boss_line(s['baseline'])} → {boss_line(s['final'])} |")
    if r.get("best_a0"):
        b = r["best_a0"]
        p = b["paired"]
        bn = NAMES.get(b.get("tag", "a0"), "A0")
        L += ["", f"另：训练中 {bn} 评测最好的检查点（best.pt，是在这个开发集上挑出来的，有选择偏差，只作参考）：{f4(b['final']['mean'])}"
              + (f"，配对差 {p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}]" if p else "") + "。"]

    L += ["", "## 训练中的评测", ""]
    for tag, _, name in SETS:
        c = r["sets"][tag]["curve"]
        L.append(f"- {name}：" + ("，".join(f"u{x[0]} {x[1]:.4f}" for x in c) if c else "没有"))
    L += ["", "## 监控要点", ""]
    lr = r["last_row"]
    if lr.get("update") is not None:
        L.append(f"- 最后一行（u{lr['update']}）：学习率 {lr.get('lr')}，采样进度 {lr.get('progress_mean')}，approx_kl "
                 f"{lr.get('approx_kl')}，熵 {lr.get('entropy')}，价值解释方差 {lr.get('explained_variance')}，每秒环境步 "
                 f"{lr.get('env_steps_per_s')}。")
    if r["fool_inputs_ablate_kl"]:
        L.append("- 愚者专用输入的使用程度（关掉该输入时策略变化的 KL，0 表示网络没用它）："
                 + "，".join(f"{k} {v:.2e}" for k, v in sorted(r["fool_inputs_ablate_kl"].items())) + "。")
    L.append("- 告警：" + ("，".join(f"{k} {v} 次" for k, v in sorted(r["alerts"].items())) if r["alerts"] else "没有") + "。")
    L += ["", "## 没有验证的事", "",
          "- 只有一次训练，没有同时跑的对照组；小于约 0.02–0.03 的差别读不出来。",
          "- 模拟器里愚者的箭矢槽位还没和真实游戏对过（录像里没有这项）；A1 以上的难度只按源码移植，没有对过真实游戏。",
          "- 效果描述（descriptor v5）只有作者自己审过。",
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
    (out / "summary.md").write_text(md, encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(r, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(f"wrote {out / 'summary.md'} and summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
