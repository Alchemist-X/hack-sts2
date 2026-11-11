#!/usr/bin/env python3
"""kick_report.py RUN_DIR --out DIR   (stdlib only; scripts/colab/kick/README.md)

The result report of a teacher-guided ("kickstart") run made by scripts/colab/kick/kick_chain.sh: writes
DIR/summary.json (machine-readable) and DIR/summary.md (plain language, for the e-mail). Inputs, all optional:

  RUN/metrics.jsonl     one row per PPO update (update, env_steps, wall_s, t_total_s / t_env_s / t_infer_s /
                        t_update_s / t_eval_at_s / t_ckpt_s / t_other_s, fresh_progress_mean, kick_kl, kick_agree,
                        kick_coef, lr, session, ...)
  RUN/evals.jsonl       eval rows; the periodic fixed-endpoint evals are the rows with eval_at true, mode greedy-off and
                        a dev seed set (silent-a10-dev-v1): update, progress_mean, progress_ci95, act_reached, wins, games
  RUN/status.json       update, env_steps, wall_s, state, stop_reason, params
  RUN/config.json       config (kick_* / teacher keys when the trainer records them), sessions
  RUN/line.env          the chain's spec (KICK_COEF, KICK_HOLD, KICK_ANNEAL, DEADLINE_EPOCH, ...)
  RUN/evals/final/{student,teacher}-{ab512,dev128}/report.json   the final greedy evaluations (headline + games with
                        seed, progress, act, result, cause per game)

Sections: status (complete / partial with the reasons), totals (updates, env steps, wall hours, updates per hour, the
per-update time split), the imitation phase (the kick coefficient schedule as run, kick_kl / kick_agree at a few
updates, the first periodic dev-128 eval at or above the teacher's final dev-128 minus 0.01), the dev-128 series, the
final table student vs teacher (mean progress with its 95% interval, act reached, wins, and the paired per-seed
difference student - teacher with its 95% t interval), the trend after the imitation (least-squares slope per 1000
updates of the dev-128 series and of the training fresh_progress_mean, 50-update bin means), the student's top death
causes on ab-512 and a verdict. Every section degrades to "not available" when its inputs are missing; it never fails
on a missing or malformed file.
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import os
import re
import statistics
import sys
import time
from collections import Counter

NA = "not available"
ARMS = ("student", "teacher")
SETS = (("ab512", "ab-512"), ("dev128", "dev-128"))


# ------------------------------------------------------------------------------------------------ reading
def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_jsonl(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def read_env(path):
    """KEY=VALUE lines (the chain's line.env), quotes stripped; comments and other lines ignored."""
    out = {}
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
                if m:
                    v = m.group(2).strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                        v = v[1:-1]
                    out[m.group(1)] = v
    except OSError:
        pass
    return out


def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ------------------------------------------------------------------------------------------------ statistics
def t975(df):
    """97.5% quantile of Student's t (Cornish-Fisher expansion around the normal; < 1e-3 off for df >= 5)."""
    if df is None or df < 1:
        return None
    z = 1.959963984540054
    g1 = (z ** 3 + z) / 4
    g2 = (5 * z ** 5 + 16 * z ** 3 + 3 * z) / 96
    g3 = (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / 384
    g4 = (79 * z ** 9 + 776 * z ** 7 + 1482 * z ** 5 - 1920 * z ** 3 - 945 * z) / 92160
    return z + g1 / df + g2 / df ** 2 + g3 / df ** 3 + g4 / df ** 4


def mean_ci(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    m = statistics.fmean(xs)
    if len(xs) < 2:
        return {"n": len(xs), "mean": m, "ci95": None, "sd": None}
    sd = statistics.stdev(xs)
    h = t975(len(xs) - 1) * sd / math.sqrt(len(xs))
    return {"n": len(xs), "mean": m, "ci95": [m - h, m + h], "sd": sd}


def ols(xs, ys):
    """Least squares y = a + b x with the slope's 95% t interval (n - 2 df); None below 3 points."""
    pts = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    n = len(pts)
    if n < 3:
        return None
    mx = statistics.fmean(p[0] for p in pts)
    my = statistics.fmean(p[1] for p in pts)
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    if sxx <= 0:
        return None
    b = sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx
    a = my - b * mx
    rss = sum((p[1] - a - b * p[0]) ** 2 for p in pts)
    se = math.sqrt(rss / (n - 2) / sxx)
    h = t975(n - 2) * se
    return {"n": n, "slope": b, "ci95": [b - h, b + h], "intercept": a}


def per1000(fit):
    if not fit:
        return None
    return {"n_points": fit["n"], "slope_per_1000": fit["slope"] * 1000,
            "ci95_per_1000": [fit["ci95"][0] * 1000, fit["ci95"][1] * 1000]}


# ------------------------------------------------------------------------------------------------ sections
def section_totals(metrics, status):
    out = {}
    last = metrics[-1] if metrics else {}
    st = status or {}
    out["updates"] = st.get("update") if st.get("update") is not None else last.get("update")
    out["env_steps"] = st.get("env_steps") if st.get("env_steps") is not None else last.get("env_steps")
    wall = num(st.get("wall_s")) if st.get("wall_s") is not None else num(last.get("wall_s"))
    out["wall_hours"] = wall / 3600 if wall else None
    out["updates_per_hour"] = (out["updates"] / out["wall_hours"]) if out["updates"] and out["wall_hours"] else None
    out["params"] = st.get("params")
    out["state"] = st.get("state"); out["stop_reason"] = st.get("stop_reason")
    out["sessions"] = len({r.get("session") for r in metrics if r.get("session") is not None}) or None
    split = {}
    for k in ("t_total_s", "t_env_s", "t_infer_s", "t_update_s", "t_eval_at_s", "t_ckpt_s", "t_other_s"):
        xs = [num(r.get(k)) for r in metrics if num(r.get(k)) is not None]
        if xs:
            split[k] = {"mean": statistics.fmean(xs), "median": statistics.median(xs)}
    out["time_split_s"] = split or None
    gpu = {k: v for k, v in last.items() if k.startswith("gpu_mem")}
    out["gpu_memory_last_row"] = gpu or None
    return out


def kick_params(config, env):
    cfg = (config or {}).get("config") or {}
    def pick(*names):
        for n in names:
            if cfg.get(n) is not None:
                return cfg.get(n)
        return None
    p = {"coef": num(pick("kick_coef")) if pick("kick_coef") is not None else num(env.get("KICK_COEF")),
         "value_coef": num(pick("kick_value_coef")) if pick("kick_value_coef") is not None else num(env.get("KICK_VALUE_COEF")),
         "hold": pick("kick_hold_updates"), "anneal": pick("kick_anneal_updates"),
         "teacher": pick("teacher", "kick_teacher") or env.get("TEACHER")}
    # the spec (line.env) is the schedule the chain ran; the resumed config of the last session carries kick off
    for k, e in (("hold", "KICK_HOLD"), ("anneal", "KICK_ANNEAL")):
        if env.get(e) not in (None, ""):
            try:
                p[k] = int(float(env[e]))
            except ValueError:
                pass
        elif p[k] is not None:
            try:
                p[k] = int(p[k])
            except (TypeError, ValueError):
                p[k] = None
    if env.get("KICK_COEF") not in (None, ""):
        p["coef"] = num(env["KICK_COEF"])
    if env.get("KICK_VALUE_COEF") not in (None, ""):
        p["value_coef"] = num(env["KICK_VALUE_COEF"])
    return p


def nearest(rows, u):
    return min(rows, key=lambda r: (abs((r.get("update") or 0) - u), r.get("update") or 0)) if rows else None


def section_imitation(metrics, kp, dev_series, teacher_dev):
    out = {"params": kp}
    hold, anneal = kp.get("hold"), kp.get("anneal")
    end = hold + anneal if hold is not None and anneal is not None else None
    out["kick_end_update"] = end
    if kp.get("coef") is not None and hold is not None and anneal is not None:
        out["schedule_planned"] = (f"coefficient {kp['coef']:g} (value {kp.get('value_coef') if kp.get('value_coef') is not None else 'n/a'}) "
                                   f"for updates 1-{hold}, linear to 0 over the next {anneal} updates (0 from update {end})")
    else:
        out["schedule_planned"] = NA
    krows = [r for r in metrics if r.get("kick_kl") is not None or r.get("kick_agree") is not None
             or r.get("kick_coef") is not None]
    if krows:
        lo, hi = krows[0].get("update") or 0, krows[-1].get("update") or 0
        targets = sorted({lo, 20, 60, hold or lo, (hold + anneal // 2) if end else lo, (end - 1) if end else hi, hi})
        pts, seen = [], set()
        for u in targets:
            if u < lo or u > hi:
                continue
            r = nearest(krows, u)
            if r is None or r.get("update") in seen:
                continue
            seen.add(r.get("update"))
            pts.append({"update": r.get("update"), "kick_coef": r.get("kick_coef"), "kick_value_coef": r.get("kick_value_coef"),
                        "kick_kl": r.get("kick_kl"), "kick_agree": r.get("kick_agree")})
        out["kick_points"] = pts
        coef_rows = [r for r in krows if num(r.get("kick_coef")) is not None]
        if coef_rows:
            pos = [r for r in coef_rows if num(r["kick_coef"]) > 0]
            out["schedule_as_run"] = {"first_update": coef_rows[0].get("update"),
                                      "max_coef": max(num(r["kick_coef"]) for r in coef_rows),
                                      "last_update_with_coef_above_0": pos[-1].get("update") if pos else None}
        else:
            out["schedule_as_run"] = NA
    else:
        out["kick_points"] = NA
        out["schedule_as_run"] = NA
    if teacher_dev is None or not dev_series:
        out["first_update_dev128_within_0.01_of_teacher"] = NA
    else:
        hit = next((p["update"] for p in dev_series if p["progress"] is not None and p["progress"] >= teacher_dev - 0.01), None)
        out["first_update_dev128_within_0.01_of_teacher"] = hit if hit is not None else "not reached"
        out["teacher_dev128"] = teacher_dev
    return out


def dev_series_of(evals):
    pts = {}
    for r in evals:
        ss = str(r.get("seedset") or "")
        if not r.get("eval_at") or r.get("mode") not in (None, "greedy-off") or "dev" not in ss:
            continue
        u = num(r.get("update"))
        if u is None:
            continue
        u = int(u)
        pts[u] = {"update": u, "progress": num(r.get("progress_mean")),
                                 "ci95": r.get("progress_ci95"), "act_reached": r.get("act_reached"),
                                 "wins": r.get("wins"), "games": r.get("games")}
    return [pts[u] for u in sorted(pts)]


def arm_stats(rep):
    if not isinstance(rep, dict):
        return None
    h = rep.get("headline")
    h = h if isinstance(h, dict) else {}
    games = [g for g in (rep.get("games") or []) if isinstance(g, dict)]
    prog = [num(g.get("progress")) for g in games]
    ci = mean_ci(prog)
    act = Counter(str(g.get("act")) for g in games if g.get("act") is not None)
    return {"games": h.get("games", len(games) or None),
            "progress_mean": num(h.get("progress_mean")) if h.get("progress_mean") is not None else (ci or {}).get("mean"),
            "progress_ci95": h.get("progress_ci95") or (ci or {}).get("ci95"),
            "act_reached": h.get("act_reached") or (dict(sorted(act.items())) if act else None),
            "wins": h.get("wins") if h.get("wins") is not None else sum(1 for g in games if g.get("result") == "win"),
            "checkpoint": rep.get("policy")}


def paired(rs, rt):
    if not isinstance(rs, dict) or not isinstance(rt, dict):
        return None
    t = {g.get("seed"): g for g in rt.get("games") or [] if isinstance(g, dict) and g.get("seed") is not None}
    d, da = [], []
    for g in rs.get("games") or []:
        if not isinstance(g, dict) or g.get("seed") not in t:
            continue
        ps, pt = num(g.get("progress")), num(t[g["seed"]].get("progress"))
        if ps is not None and pt is not None:
            d.append(ps - pt)
        a_s, a_t = num(g.get("act")), num(t[g["seed"]].get("act"))
        if a_s is not None and a_t is not None:
            da.append(a_s - a_t)
    c = mean_ci(d)
    if not c:
        return None
    out = {"n_pairs": c["n"], "delta_mean": c["mean"], "ci95": c["ci95"], "sd": c["sd"],
           "better": sum(1 for x in d if x > 0), "worse": sum(1 for x in d if x < 0), "same": sum(1 for x in d if x == 0)}
    ca = mean_ci(da)
    out["act_delta_mean"] = ca["mean"] if ca else None
    return out


def section_final(run):
    reps = {}
    for arm in ARMS:
        for key, _ in SETS:
            reps[(arm, key)] = read_json(os.path.join(run, "evals", "final", f"{arm}-{key}", "report.json"))
    out = {}
    for key, label in SETS:
        row = {"seedset": label}
        for arm in ARMS:
            row[arm] = arm_stats(reps[(arm, key)]) or NA
        row["paired_student_minus_teacher"] = paired(reps[("student", key)], reps[("teacher", key)]) or NA
        out[key] = row
    return out, reps


def bins(rows, key, width=50):
    acc = {}
    for r in rows:
        u, v = r.get("update"), num(r.get(key))
        if u is None or v is None:
            continue
        acc.setdefault(int(u) // width, []).append((u, v))
    return [(statistics.fmean(x[0] for x in b), statistics.fmean(x[1] for x in b)) for _, b in sorted(acc.items())]


def section_trend(metrics, dev_series, kick_end):
    start = kick_end or 0
    dev = [p for p in dev_series if p["update"] > start and p["progress"] is not None]
    fit_dev = per1000(ols([p["update"] for p in dev], [p["progress"] for p in dev]))
    key = "fresh_progress_mean" if any(r.get("fresh_progress_mean") is not None for r in metrics) else "progress_mean"
    tr = bins([r for r in metrics if (r.get("update") or 0) > start], key)
    fit_tr = per1000(ols([b[0] for b in tr], [b[1] for b in tr]))
    return {"after_update": start, "dev128": fit_dev or NA,
            "training": ({**fit_tr, "metric": key, "bin_updates": 50} if fit_tr else NA)}


def section_deaths(rep, top=8):
    if not isinstance(rep, dict) or not rep.get("games"):
        return NA
    c = Counter(str(g.get("cause") or "unknown") for g in rep["games"]
                if isinstance(g, dict) and g.get("result") != "win")
    n = sum(c.values())
    return [{"cause": k, "games": v, "share": v / n if n else None} for k, v in c.most_common(top)] or NA


def section_status(metrics, status, final, env):
    reasons = []
    if not metrics:
        reasons.append("no metrics.jsonl rows")
    if not status:
        reasons.append("no status.json")
    for key, label in SETS:
        for arm in ARMS:
            if final[key][arm] == NA:
                reasons.append(f"no final {arm} {label} evaluation")
    dl = num(env.get("DEADLINE_EPOCH"))
    last_t = None
    if metrics and metrics[-1].get("time"):
        try:
            last_t = calendar.timegm(time.strptime(str(metrics[-1]["time"])[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            last_t = None
    early = None
    if dl and last_t:
        early = (dl - last_t) / 3600
        if early > 1.0:
            reasons.append(f"training stopped {early:.1f} h before the deadline")
    return {"status": "complete" if not reasons else "partial", "reasons": reasons,
            "hours_before_deadline_at_last_update": early}


def verdict(final, trend):
    ab = final["ab512"]["paired_student_minus_teacher"]
    caveat = ("单次训练、单个随机种子：两次独立训练之间约 0.03 以内的差别分辨不出来，所以这里的结论只针对这一次训练出来的"
              "这个模型；要说“老师引导起步这个方法更好/更差”，需要重复训练。(A single run cannot resolve differences below "
              "about 0.03 between methods.)")
    if not isinstance(ab, dict) or not ab.get("ci95"):
        return "没有成对的 ab-512 最终评测，无法给出结论。" + caveat
    lo, hi = ab["ci95"]
    s = final["ab512"]["student"]; t = final["ab512"]["teacher"]
    head = (f"ab-512 上学生 {s['progress_mean']:.3f}，老师 {t['progress_mean']:.3f}，逐局成对差 {ab['delta_mean']:+.3f}"
            f"（95% 区间 {lo:+.3f} 到 {hi:+.3f}，{ab['n_pairs']} 局）。") if isinstance(s, dict) and isinstance(t, dict) \
        and s.get("progress_mean") is not None and t.get("progress_mean") is not None else ""
    if lo > 0:
        v = "学生模型明显超过老师（区间整体在 0 以上）。"
    elif hi < 0:
        v = "学生模型仍不如老师（区间整体在 0 以下）。"
    else:
        v = "学生与老师在这个评测上分不出高下（区间包含 0）。"
    tr = trend.get("dev128")
    if isinstance(tr, dict):
        lo2, hi2 = tr["ci95_per_1000"]
        v += (f" 模仿阶段结束后 dev-128 的斜率 {tr['slope_per_1000']:+.3f}/1000 次更新"
              f"（95% 区间 {lo2:+.3f} 到 {hi2:+.3f}）"
              + ("，结束时仍在上升。" if lo2 > 0 else "，没有可确认的上升。" if hi2 >= 0 else "，在下降。"))
    return head + v + caveat


# ------------------------------------------------------------------------------------------------ rendering
def f3(x, sign=False):
    x = num(x)
    if x is None:
        return "n/a"
    return f"{x:+.3f}" if sign else f"{x:.3f}"


def ci_s(c, sign=False):
    if not c or not isinstance(c, (list, tuple)) or len(c) != 2:
        return "n/a"
    return f"[{f3(c[0], sign)}, {f3(c[1], sign)}]"


def acts(a):
    if not isinstance(a, dict) or not a:
        return "n/a"
    return " ".join(f"A{k}:{v}" for k, v in sorted(a.items(), key=lambda kv: str(kv[0])))


def render(S):
    L = []
    st = S["status"]
    L.append(f"# 老师引导起步（kickstart）训练结果：{S['run']}")
    L.append("")
    L.append(f"生成时间 {S['generated_at']}。状态：**{'完整' if st['status'] == 'complete' else '不完整'}**"
             f"（{st['status']}）" + ("" if not st["reasons"] else "：" + "；".join(st["reasons"])) + "。")
    L.append("")
    L.append("## 结论")
    L.append("")
    L.append(S["verdict"])
    L.append("")
    L.append("## 最终评测：学生 vs 老师（贪心，breaker off，macros all）")
    L.append("")
    L.append("| 种子集 | 模型 | 平均进度 | 95% 区间 | 到达幕数 | 胜场 / 局数 |")
    L.append("| --- | --- | --- | --- | --- | --- |")
    for key, label in SETS:
        row = S["final"][key]
        for arm in ARMS:
            a = row[arm]
            if a == NA:
                L.append(f"| {label} | {arm} | {NA} | | | |")
            else:
                L.append(f"| {label} | {arm} | {f3(a['progress_mean'])} | {ci_s(a['progress_ci95'])} | "
                         f"{acts(a['act_reached'])} | {a['wins']} / {a['games']} |")
    L.append("")
    for key, label in SETS:
        p = S["final"][key]["paired_student_minus_teacher"]
        if p == NA:
            L.append(f"- {label} 逐局成对差（学生 - 老师）：{NA}")
        else:
            L.append(f"- {label} 逐局成对差（学生 - 老师）：{f3(p['delta_mean'], True)}，95% 区间 {ci_s(p['ci95'], True)}，"
                     f"{p['n_pairs']} 局（学生好 {p['better']} / 差 {p['worse']} / 平 {p['same']}），"
                     f"平均幕数差 {f3(p['act_delta_mean'], True)}")
    L.append("")
    T = S["totals"]
    L.append("## 训练总量")
    L.append("")
    if not T.get("updates"):
        L.append(NA)
    else:
        L.append(f"- 更新次数 {T['updates']}，环境步数 {T['env_steps']}，训练墙钟 {f3(T['wall_hours'])} h，"
                 f"平均每小时 {f3(T['updates_per_hour'])} 次更新，会话数 {T['sessions'] or 'n/a'}，参数量 {T['params'] or 'n/a'}")
        if T.get("time_split_s"):
            L.append("- 每次更新耗时（秒，均值 / 中位数）：" + "，".join(
                f"{k[2:-2]} {v['mean']:.2f} / {v['median']:.2f}" for k, v in T["time_split_s"].items()))
        if T.get("gpu_memory_last_row"):
            L.append("- GPU 显存（最后一行）：" + "，".join(f"{k} {v}" for k, v in T["gpu_memory_last_row"].items()))
        L.append(f"- 结束状态：{T.get('state') or 'n/a'}（{T.get('stop_reason') or 'n/a'}）")
    L.append("")
    I = S["imitation"]
    L.append("## 模仿阶段（老师引导）")
    L.append("")
    L.append(f"- 计划的系数表：{I['schedule_planned']}")
    sar = I["schedule_as_run"]
    L.append("- 实际运行：" + (NA if sar == NA else
             f"首行 u{sar['first_update']}，最大系数 {sar['max_coef']:g}，最后一次系数 > 0 在 u{sar['last_update_with_coef_above_0']}"))
    if I["kick_points"] == NA:
        L.append(f"- kick_kl / kick_agree：{NA}")
    else:
        L.append("")
        L.append("| 更新 | kick_coef | kick_kl | kick_agree |")
        L.append("| --- | --- | --- | --- |")
        for p in I["kick_points"]:
            L.append(f"| {p['update']} | {p['kick_coef'] if p['kick_coef'] is not None else 'n/a'} | "
                     f"{f3(p['kick_kl'])} | {f3(p['kick_agree'])} |")
        L.append("")
    h = I["first_update_dev128_within_0.01_of_teacher"]
    L.append(f"- dev-128 周期评测第一次达到“老师 dev-128 - 0.01”"
             + (f"（老师 {f3(I.get('teacher_dev128'))}）" if I.get("teacher_dev128") is not None else "")
             + f"：{h if h != NA else NA}")
    L.append("")
    L.append("## 模仿结束后的趋势")
    L.append("")
    tr = S["trend"]
    for key, label in (("dev128", "dev-128 周期评测"), ("training", "训练中的 fresh_progress_mean（50 次更新一档）")):
        x = tr[key]
        L.append(f"- {label}：" + (NA if x == NA else
                 f"斜率 {f3(x['slope_per_1000'], True)} / 1000 次更新，95% 区间 {ci_s(x['ci95_per_1000'], True)}，"
                 f"{x['n_points']} 个点（u{tr['after_update']} 之后）"))
    L.append("")
    L.append("## dev-128 周期评测序列")
    L.append("")
    if not S["dev128_series"]:
        L.append(NA)
    else:
        L.append("| 更新 | 进度 | 到达幕数 | 胜场 |")
        L.append("| --- | --- | --- | --- |")
        for p in S["dev128_series"]:
            L.append(f"| {p['update']} | {f3(p['progress'])} | {acts(p['act_reached'])} | {p['wins'] if p['wins'] is not None else 'n/a'} |")
    L.append("")
    L.append("## 学生 ab-512 主要死因")
    L.append("")
    if S["deaths_student_ab512"] == NA:
        L.append(NA)
    else:
        for d in S["deaths_student_ab512"]:
            L.append(f"- {d['cause']}：{d['games']} 局（{100 * (d['share'] or 0):.1f}%）")
    L.append("")
    return "\n".join(L)


def build(run):
    metrics = read_jsonl(os.path.join(run, "metrics.jsonl"))
    metrics = [r for r in metrics if isinstance(r, dict)]
    for r in metrics:   # one numeric type for "update" (a string or garbage update would break the sorts and filters)
        u = num(r.get("update"))
        r["update"] = int(u) if u is not None else None
    metrics.sort(key=lambda r: (r.get("update") or 0))
    evals = read_jsonl(os.path.join(run, "evals.jsonl"))
    status = read_json(os.path.join(run, "status.json"))
    status = status if isinstance(status, dict) else None
    config = read_json(os.path.join(run, "config.json"))
    config = config if isinstance(config, dict) else None
    env = read_env(os.path.join(run, "line.env"))
    final, reps = section_final(run)
    dev = dev_series_of(evals)
    td = final["dev128"]["teacher"]
    teacher_dev = td.get("progress_mean") if isinstance(td, dict) else None
    kp = kick_params(config, env)
    imit = section_imitation(metrics, kp, dev, teacher_dev)
    trend = section_trend(metrics, dev, imit.get("kick_end_update"))
    S = {"run": os.path.basename(os.path.abspath(run).rstrip("/")),
         "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
         "status": section_status(metrics, status, final, env),
         "totals": section_totals(metrics, status),
         "imitation": imit, "dev128_series": dev, "final": final, "trend": trend,
         "deaths_student_ab512": section_deaths(reps[("student", "ab512")])}
    S["verdict"] = verdict(final, trend)
    return S


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run"); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    try:
        S = build(a.run)
        md = render(S)
    except Exception as e:  # malformed input the sections did not anticipate: still leave a summary behind
        err = f"{type(e).__name__}: {e}"
        S = {"run": os.path.basename(os.path.abspath(a.run).rstrip("/")),
             "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
             "status": {"status": "partial", "reason": f"kick_report.py failed: {err}"}, "error": err}
        md = (f"# {S['run']}：结果报告（生成失败）\n\nkick_report.py 在构建报告时出错：`{err}`。\n"
              f"原始文件在运行目录里（metrics.jsonl、evals.jsonl、evals/final/*/report.json）。\n")
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(S, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "summary.md"), "w") as f:
        f.write(md)
    print(f"kick_report: {S['status']['status']} -> {os.path.join(a.out, 'summary.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
