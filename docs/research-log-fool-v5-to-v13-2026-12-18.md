# 愚者（THE FOOL）RL v5 → v13 + Apple MLX 完整探索与研究日志（2026-12-12 → 2026-12-18）

> **任务目标**：参照 `hack-balatro` RL v4.3 架构，在 `hack-sts2`（`v0.113.0` Route C 模拟器 `Sts2Sim.Vec`）上从零重新设计与训练愚者（THE FOOL）纯神经网络策略，挑战 Ascension 10（A10）高胜率（目标 50%），严格遵守信息对等、评测零搜索、`greedy-off`（关 loop-breaker）、不触碰盲测集 `fool-a10-ab2-s512.json`。
>
> **结果总表与模型下载**：见 [`docs/results-fool-a10-2026-12-18.md`](results-fool-a10-2026-12-18.md) 与 [`docs/results/evals-fool-v5-to-v13-2026-12-18.json`](results/evals-fool-v5-to-v13-2026-12-18.json)。
>
> **分支与提交范围**：`feat/fool-rl-v5`，基于 `integ/v4-search`（`d51ee53`），共 71 个研发提交（`c955cd6` → `51ba4df`）。

---

## 0. 起点审计：为什么旧愚者/静默猎手 A10 长期卡在 0% 胜率

在动手写第一行代码之前，我们并行审计了 `hack-balatro` RL v4.3、`hack-sts2` 现有训练栈与愚者模拟器实现，定位出旧线在 A10 取得 `0/512` 胜率（Fool Run 1 进度 `0.4586`、Silent A10 15.3 亿步进度 `0.500`）的五个根因：

1. **Act 2 Boss 奖励字面倒挂**：旧配置 `--boss-hp-bonus 0.1` 仅在死亡时发放、而 `--boss-bonus 0` 导致把 Act 2 Boss 打掉 90% 血再死拿 `+0.090`，反而高于击杀推进的 `+0.0208`；A10 第一只三幕 Boss 击杀进度增量为 `0.000`。
2. **信用分配地平线断裂**：一局 STS2 长达 400–700 步，`rollout=64` 的 PPO 需要跨 7–10 个 rollout 块做 GAE 自举，1–25 层的抓牌/跳过/删牌/锻造/路线构筑决策几乎收不到第 48–49 层胜负梯度。
3. **非战斗决策塌缩（Decision Freeze）**：旧模型在火堆、商店、选牌界面出现 `-73` 到 `-890` 的极端 logit，稀有动作（锻造、删牌、能力牌、跳过）概率跌至 `0.000`，此后 PPO 永远采样不到、永远无法修复。
4. **愚者专属观测陷阱**：`CardPreview` 对 0 箭时的 `Shoot` 卡仍显示满额伤害，未标明对无插箭目标打 `RECALL/UPROOT/WREST/NAIL` 会空放（fizzle），且缺少部分条件翻倍数值。
5. **工程吞吐与算力瓶颈**：旧 `StreamEnv` 重复 `NewRun` 与 CUDA 同步拖慢采样；此外我们在 Colab Linux 6.6.159+ 上通过 `gdb` 反汇编定位到上游 **.NET 9 `cgroup.cpp` 下溢 SIGSEGV**（解析 `/proc/self/cgroup` 路径 `0::/../../jupyter-children` 时发生偏移下溢），最终以单环境变量 `DOTNET_GCTotalPhysicalMemory=17179869184`（16 GiB）无改动绕过，打通了 L4 / A100 / Blackwell G4 全系 NativeAOT 加速。

---

## 1. Phase 1（2026-12-12 → 12-13）：Clean-Slate `fool_v5`（5.5M 精简架构，v5.0 → v5.5）

**提交**：`c955cd6` → `0895376`

### 做了什么
- 直接复刻 `hack-balatro` RL v4.3 范式，从零构建 `sim/tools/train/fool_v5/`：
  - `pack.py`：压缩观测（`7.2 KB/env`），显式修复愚者 `Shoot` 空放与条件翻倍陷阱；
  - `net.py`：`5.36M → 5.55M` `FoolNetV5`（57 实体 token + FiLM 候选编码 + 候选交叉/自注意力 + `15*tanh(raw/15)` soft-cap + `.detach()` 严格梯度防火墙解耦 Dual-Critic）；
  - `env_wrapper.py` & `ppo.py`：同种子 `G=8` RLOO/GRPO、单调无倒挂奖励、5 相位闭环熵控、Pivotal ReST/SIL、Frontier Snapshot 后期课程、`autopsy_tune.py` 轮末自动尸检调参；
  - `v5.1`（`fdc07c4`）：发现 **98.4% 的决策步 `cand_n <= 16`**，改为按长度分桶的 GPU 驻留 minibatch，L4 更新耗时直降 **-44%**（`18.1s → 10.1s`）；
  - `v5.4`（`ebd42a6` → `37a6b51`）：接入仓库自带的 v0.113.0 结构化牌效表 `EffectEncoder`（719 牌 / 316 遗物 / 69 药水 / 286 能力）+ `deck_bag`（48 槽）+ 将 `EffectEncoder` 移出 `torch.compile` 图（编译从 15 分钟降至 20 秒）+ 零泄露在线确定化 `CombatExpertIterator`（`combat_ei.py`）+ Dual-Clip PPO。

### 结果与失败复盘（为什么放弃继续深挖 5.5M 精简架构）
- **实测爬坡**：A0 `val-256` 从零开始 5 轮内从 `0.3994 (0/256)` → `0.4580` → `0.4769` → `0.4992` → **`0.5663 (2/256 首胜)`**（`dev-128` 最高 `0.5767`）；但在 `v5.4.3 / v5.5` 即使切上 Blackwell G4 跑满 45M 步，依然硬撞在 **`prog = 0.56–0.58`、`WR = 1–2%`** 的天花板。
- **反面教训与根因**：
  1. **强 off-policy 稀有动作 IS 破坏 PPO**：v5.3 同时叠加 6 路 `rare_*_eps` 后，`ratio = pi/beh` 在 Epoch 0 更新前就落到 `[0.84, 1.16]` 外，导致 PPO clip 把策略梯度清零（`pg` 暴跌 4×，`kl` 飙升至 `0.06`）。
  2. **负样本 `sil_bootstrap` 投毒**：用"打过二幕 Boss 但最终输掉的 0 能力牌对局"填满 32,768 帧 `sil_buf`，反而把策略拉回平庸打法。
  3. **观测截断与容量天花板**：`pack.py` 舍弃了抽牌/弃牌/消耗堆逐张牌身份、17 张完整表编码和 `inputs_v4` 解析触发特征（旋律/计数器距离/箭头），且 5.5M 容量仅为全观测 `large` 模型（16.9M）的 1/3；同期 3-epoch 高 KL（`0.015–0.022`）+ 强迫高熵下限也在持续稀释精细策略。
- **决策**：果断止损，保留 `fool_v5` 的自动阶梯、EMA、Multi-Alpha Soup、Raven 守护与硬件自适应体系，底座切换为 **Fool v6（`sts2train` 16.86M 全 17 表 + 全部 7 套输入系统）**。

---

## 2. Phase 2（2026-12-13 → 12-14）：Fool v6.0 → v6.5 —— 全观测 17M + `Macro-MC` + **同种多副本 `GRPO-Macro` 质变**

**提交**：`e14708a` → `2909333`

### 关键创新
1. **v6.0 全观测 16.86M + `fresh_outlet_init`（`e14708a`）**：
   - 一次性同时打开全部 7 套特征（`aux_heads`, `deck_counts`, `inputs_v2`, `inputs_effects`, `inputs_fool`, `inputs_v3`, `inputs_v4`）与 `mask_drop_potion=True`。
   - 发现上游 `model.py` 将 28 个输入出口（outlets）默认全零初始化（本用于旧权重迁移），从零训练时前期大量特征休眠；改为 `fresh_outlet_init=True`（正交 `gain=0.10`），从第 1 次更新即唤醒全部 7 套输入。
   - 引入 CPU 零显存开销 Polyak EMA、Multi-Alpha Checkpoint Soup（修复了 `ema/soup` 误插值 `inputs_v4` 持久化 buffer 导致哈希校验失败的 bug，`a653c7a`）、以及跨轮 `TORCHINDUCTOR_FX_GRAPH_CACHE`（将 A100 每轮编译从 **15.2 分钟降至 12–18 秒**，`b7f4dfc`）。
2. **v6.1 尸检驱动 Boss-Killer（`2f17b53`）**：
   - R2/R5 尸检显示 **88% 的败局死在三幕 Boss，但进 Boss 时血量中位数高达 91%–96%**。在 `val_prog >= 0.65` 后关闭 `acq_shaping`（止住牌组膨胀，Act 3 牌组从 `32.7 → 27.0` 张、跳牌率升至 `68.3%`），Harvest 聚焦纯 Boss 环 `boss2:1536,boss:512`。
3. **v6.2–v6.4 全程无自举 `Macro-MC`（`sts2train/macro_mc.py`）**：
   - 打破 64 步 PPO 的 8 跳 600 步构筑信用墙：仅记录 Floor-1 新开局的非战斗分支构筑决策，在整局真正结束时用精确无自举回报 `G_t = R_total - cum_r_before` 与胜负标签 `won` 直接回传梯度到 1–48 层所有构筑选择；v6.3/v6.4 加入**保胜分层采样 + 严格无偏重要性权重 `w_cal`**（保证 `E[w]=1.000000`, `E[w*won]=p_win_pop`）与按胜率选优 `best_metric="win_rate"`。
4. **v6.5 突破：同种多副本并行流（`G=4`）+ `GRPO-Macro`（`2909333`）**：
   - 源自用户直接提出的构想：既不背固定种子池（保持无限新种子流，零过拟合），又让每个新种子从第 1 层克隆 `G=4` 份并行跑出不同构筑路线，用同种子组内相对优势 `0.65*(R_k - mean(R_S)) + 0.35*(G_{k,t} - V_old)` 100% 消掉种子运气方差；同时 `pool warm` 提速 **4.8×**（`65.5s → 13.6s`）。

### 实测爬坡曲线（A0 `v6-val-a0-s256`，全部纯贪心 NN）
- R1（v6.0 65.5M 步，G4）：**`3.91%` (10/256)**，prog `0.6878`（首轮即远超 5.5M 全部努力）
- R2–R3（Harvest + EI）：`6.25%` → `8.20%`
- R4（v6.1 Boss-Killer）：`11.33%` (29/256)
- R5–R6（v6.2 `Macro-MC`）：`14.84%` (38/256)，prog `0.7972`
- R7–R8（v6.3 `IW-Macro-MC`）：`16.41%` → **`25.00%` (64/256)**（且 R7 零样本即在 A10 拿到首胜 `1/128`！）
- v6.4 R1–R2（`G=1`）：`29.30%` (+4.30%) → `32.81%` (+3.51%)
- **v6.5 R1（`G=4 GRPO-Macro` 首轮）**：**`33.20% → 42.19%`（108/256，单轮暴涨 `+8.99%`，提速 2.3×！）**，prog **`0.8113`**，进三幕 `168/256`，A0 毕业（`fool-a0-champion-v65-u2350.pt`），且零样本 A5 胜率翻倍（`12.5% → 23.83%`）、零样本 A10 进三幕翻倍（`12 → 26/128`）。

---

## 3. Phase 3（2026-12-14）：直冲 A10 的 `<2% WR` 死区陷阱与黄金阶梯（v6.6 → v6.9）

**提交**：`01499ab` → `40d4c8d`

### 关键实验与负结果（极具价值的经验）
1. **发现 `<2% WR` 死区陷阱（v6.6）**：
   - 将 A5 里程碑（`26.95%`）直接推上 A10 训练 2 轮，虽然 `fool-a10-ab-s512` 进度从 `0.4291` 升到 `0.5031 (2/512)`，但 R2 彻底停滞在 `0.4999 (0–1/512)`；跨难度回测惊现灾难性退化——直训 A10 反而把该模型的 **A7 胜率腰斩（`20.31% → 10.94%`）、A8 腰斩（`13.28% → 7.03%`）、A9 跌为 1/3（`2.34% → 0.78%`）**！
   - **根因**：当在线胜率低于 ~5% 时，`GRPO-Macro` 几乎没有 `mix` 胜负对照对（`w=0, mix=0`），PPO 只能靠短视地抓 Act 1 废牌多活几层换进度，亲手拆掉了 Act 3 成长构筑。
   - **解法（v6.7 黄金阶梯）**：从完好的 A0 冠军出发走 **`A8 (ToughEnemies) → A9 (DeadlyEnemies) → A10 (DoubleBoss)`**，把训练维持在胜率 `12%–30%` 的高信噪比对照区。A8 两轮后 `probe-a8-s128` 升至 `17.19% (22/128)`，且**零样本 A10 进度 `0.5036`（7 局杀入 49 层）已反超直训 A10**！
2. **三项经受控验证后放弃的负面尝试**：
   - `elite:512` Harvest 泛滥（每轮 +309 锚点冲刷导致熵塌缩）→ 改为纯 Boss 环。
   - `v6.8` 4× Macro-MC 过量（`cap=8192, lr_scale=0.35, lr=1.2e-4`）→ 胜率稀释、`ent` 飙至 `0.443`、A8 从 `14.06%` 回撤至 `12.11%` → 立即回退并修好 `est_upd` 估算 bug。
   - `v6.9` 战斗内 `HpShaping=0.12` → 反而让 Act 2+ 锻造数下降（`5.01 → 4.54`）、破坏 Soup（跌至 `8.2%`）、零样本 A10 从 `0.5036` 跌至 `0.4643` → 证实势能血量塑形会诱发保守偏置，自 `v7.0` 起永久关闭。

---

## 4. Phase 4（2026-12-14 → 12-15）：解耦双视界架构与 A8 冠军突破（v7.0 → v8.3）

**提交**：`e79cc78` → `7f7c8bb`

### 诊断发现与突破
1. **三幕 Boss 专项环与 Huber 价值稳压（v7.0–v7.2b）**：
   - 新增专用 `boss3` 环（仅收集 Act 3 Boss 与 A10 双 Boss）；把 `Macro-MC` 价值损失从原始 MSE 改为 **Huber Smooth-L1（`beta=1.0`, weight `<= 0.15`）**，立竿见影把 `Macro-MC vl` 压低 **14×**（`2.65 → 0.19`），消除共享主干震荡。
2. **发现「宏观决策冰封（Macro Decision Freeze）」**：
   - 32 局分场景熵审计揭露：虽然战斗保持 `mean_ent = 0.341`，但**全部非战斗界面已彻底冻结在 A0 习惯里**（`card_reward` 中位熵 `0.005`、`map_travel` `0.000`、`rest_site` `0.000`、`shop` `0.013`），导致同种子 `G=4` 四个副本几乎抓出完全相同的牌组！
   - `v7.2b` 引入**非对称宏观反事实探索**（Copy 0 纯策略，Copy 1..3 仅在非战斗菜单施压 `T=1.55, eps=0.06`，战斗零扰动）。
3. **v8.0–v8.3 解耦战斗-PPO + 纯战略 `Macro-GRPO`（重大架构定型）**：
   - **Free-Loot Shield（`StrategicMacroSpec`）**：绝不扰动白嫖动作（`ClaimReward`、`OpenChest`、`TakeTreasureRelic`、`DiscardPotion`），仅在真正战略分支（选牌/跳牌、商店、火堆、路线、事件、提示）探索；并用纯 GPU 向量化掩码把推理从 `17.5s` 砍至 `5.2s`（**3.4× 提速**，`bfad2d0`）。
   - **纯 Copy-0 Harvest（`slot_stride=4`）**：隔绝探索副本污染 Boss 锚点池。
   - **双视界梯度解耦（`macro_ppo_pg_weight = 0.0`）**：禁止 64 步近视 PPO 覆盖非战斗策略梯度，将宏观决策完全交由整局 `Macro-GRPO` 驱动，战斗由 PPO 独占。
   - **闭环自适应探索 + 对称 IS（`v8.2–v8.3`）**：发现非对称 IS（`adv < 0` 乘 `w_is` 而 `adv > 0` 不乘）在噪声下会产生正偏置导致宏观熵失控（`ment 0.24 → 0.54`），修正为严格对称 IS + 零均值居中。
- **里程碑**：**`v8.2` 创下 A8 历史冠军 `fool-a8-best-v82-u3650.pt`**——`v6-val-a8-s256` 达 **`17.97%`（46/256）**，R3 best 进三幕 **`44.9%`（115/256）**，独立未见集 `diag-unseen-a8-s128` 实测 **`16.41%`（21/128，prog `0.7229`，A2 Boss 70.8%）**（证实零过拟合），**零样本 A10 `dev-128` 跃升至 `prog = 0.5304`（30/128 进三幕，1 胜）**！

---

## 5. Phase 5（2026-12-15）：`Winner-SIL` 悖论、`GCME` 与 Boss 搜索上限探针（v9.0 → v10.3）

**提交**：`9bb4693` → `38a4aac`

### 四项关键科学发现
1. **`win_bonus = 5.0` 右偏压扁诅咒（v9.0b 证实）**：
   - 当胜率仅 15% 时，`win_bonus=5.0` 让回报分布极度双峰（85% 落在 `0.65`，15% 落在 `6.5`），致使 85% 的正常对局拿到巨额负优势，连续 7 轮把战斗熵压扁膨胀（`0.21 → 0.38`）并拖垮 `VAL last`；恢复 `win_bonus=2.0` 后 `ent` 立即稳回 `0.26`。
2. **`Winner-SIL` 的 `w_surp = 1 - p(a*)` 随机失误放大悖论（数学确诊）**：
   - 在一局 40 步获胜的 Boss 战中，38 步是高概率正确手（`p=0.95 → alpha=0.03 → ΔH=-0.004`），仅 2 步是碰巧没输掉的随机昏招（`p=0.05 → alpha=0.24 → ΔH=+0.39`，熵增幅度 **100×**！），导致每步期望熵漂移 `E[ΔH] = +0.0157 > 0`，反而把胜局里的随机失误放大 10 倍！因此在 `v10.3` 果断停用未过滤的 `Winner-SIL`。
3. **配对 32 局 Boss-Only FightSearch Oracle 探针（确定最大杠杆！）**：
   - 对 `a8_best_w.pt` 在 `v6-dev-a8-s128` 前 32 局做严格配对对照：**相同牌组**下，纯贪心 **`6/32 (18.75%)`**，仅在 Boss 战开 `FightSearch (K=6, R=8, unsure_p=0.90)` 飙至 **`9/32 (28.125%)`**（**单靠 Boss 战微操即 +9.38% 绝对胜率 / 相对 +50%！**），其中三幕 Boss 动作改写率高达 **`58.4%`**！
4. **工程大 Bug 定位与修复（v10.0–v10.2）**：
   - 试水 `GCME`（贪心战斗评估宏观构筑），发现并修复三处隐蔽 bug：Active-PG 加权优势归一化（`v10.1`）、`macro_mc.py` 中 `/pg_den` 在 `mix` 少时把梯度放大 **8×–20×**（`v10.2`）、以及 PPO 与辅助更新共享 Adam 动量串扰（引入独立 `opt_aux`，`PPO kl` 瞬间从 `0.0097` 降至 `0.0008`！）。

---

## 6. Phase 6（2026-12-15 → 12-16）：X-Ray 逐动作剖析确诊「Critic 尺度休克」与零空间锚定（v11.0 → v11.3）

**提交**：`9f2883e` → `3bb5c67`

### 本研究最干净的因果诊断之一
- 在抢到 **RTX PRO 6000 Blackwell G4（96 GB / 48 vCPU，15,000 sps）** 上线 `v11.0`（引入 **Null-Space Combat-KL 锚定 `ckl_beta=4.0`**，实测每轮战斗漂移 **`ckl = 0.0000`**）后，我们写了一套本地 0-CU 逐房间 **X-Ray 策略对比工具**，对比 `a8_best_w.pt` 与 100 次更新后的 `v11.0`，意外抓出连续 5 个版本（v9.0 → v11.0）前期必掉 3%–6% 战斗力的**真正元凶**：
  - `a8_best_w.pt` 是在 `win_bonus=5.0` 下训练的，其 `V(Act3 Boss) = 2.313`；续训改为 `win_bonus=2.0` 时未做 Critic 预热，前 80 次更新里 `V(Act3 Boss)` 从 **`2.313` 暴跌到 `1.126`（-1.19）**、`V(Act2 Boss)` 跌 `-0.20`，GAE 把这一巨额虚假负优势直接灌进战斗 PPO，导致 `Combat/A3/Boss KL = 0.5556`（21% 动作改写），`A2 Boss` 胜率从 `70.8%` 崩到 `56.2%`！
- **根治方案（v11.1–v11.3）**：
  - 实现 **Bit-Exact Critic-Only Warmup**（冻结除 `value_head`/`win_head`/`combat_head` 外全部参数，精确保证 **`KL === 0.000000`**，在 G4 上 40 次更新仅需 4 分钟，完成后清零 Critic 在主优化器中的旧动量）。
  - 完成 **2×2 析因对照（Critic Warmup × `win_bonus` × `GCME`）**：证实 `Critic Warmup=40 @ 4e-4` + `win_bonus=2.0` + 纯 on-policy `G=8` + `Null-Space ckl=0.0000`（`v11.3`）是最稳健的纯无模型底座（`ent` 锐化至 `0.179`，A8 `val-256` 刷新历史最高进度 `0.6767`、Act 3 到达 `107/256`）；同时也冷静确认了**纯无模型 PPO 在 A8 550M 步后已撞上 ~17.6–18% 平台**，必须引入训练期 Boss 搜索蒸馏。

---

## 7. Phase 7（2026-12-16）：Harvest 兼容 + 全分布零空间锐翻转 Boss FightSearch EI 直攻 A10（v12.0 → v12.1）

**提交**：`767b7d3` → `7591358`

### 两步拿下 A10 最佳记录
1. **v12.0（`767b7d3` / `56ada02`）打通 `Harvest + EI` 并存并证伪柔和混合**：
   - 为 `TrainingView` 补齐 `clone_determinized`，允许 Harvest 源源不断喂入 A3 Boss 锚点、同时由 FightSearch 在 Boss 战做确定化搜索蒸馏。
   - **独立 R32 增益审计首次在实战中证实搜索标签真实有效**：A8 整体 `+3.21σ`、**Act 3 Boss `+3.90σ`**！
   - 但 `v12.0` 仍导致 `ent` 从 `0.266` 涨到 `0.432`。拆解找到两个原因：(a) `ei_mix=0.25` 构造的目标 `0.75*prior + 0.25*onehot(best)` 根本翻不动 `argmax`（`0.75 > 0.25`），只把 Boss 战涂抹成 75/25 抛硬币；(b) 旧锚定排除了 Boss 状态，让 6 步蒸馏涂花全部未搜索 Boss 状态。
2. **v12.1（`0d9e2e9`）Sharp-Flip + 全分布零空间锚定直攻 A10**：
   - 改为 **`ei_mix = 0.85, ei_shrink = 1.5`**（仅接受 `>1.5σ` 强改写，干脆翻转 `argmax` 至 85% 胜手）+ **全分布零空间 KL 锚定**（覆盖 Boss + 精英 + 常规 + 宏观，`beta = 6.0`，`ns_ckl = 0.00003–0.00004`）。
   - 在 G4 Blackwell 上直训 A10 4 轮（约 240M 步，直至 Colab 算力归零 `0.00 CU`）：
     - 独立 R32 Boss 搜索增益高达 **`+35.26σ` ~ `+50.97σ`**；
     - 彻底消除熵膨胀（`ent` 锁死在 `0.200–0.213`）；
     - **`fool-a10-ab-s512` 从零样本 `5/512 (0.98%, prog 0.5060)` 推进至 `8/512 (1.56%, prog 0.5255, Act3 106/512)`**（`fool-a10-best-v121-u4450.pt`）；
     - **`fool-a10-dev-s128` 峰值 `u4500` 达到 `prog = 0.5624`, `3/128`（G4 在线 `4/128, 0.5625`）, Act3 `31/128`**（`fool-a10-live-peak-v121-u4500.pt`）。
   - 同时永久修复了 `CheckpointRing.prune(protect=path)` 在原位重启保存较低编号检查点时误删新文件的 bug（`7591358`）。

---

## 8. Phase 8（2026-12-16）：A10 512 局法医级尸检、v13 架构升级与 Apple Silicon MLX 全栈迁移

**提交**：`45a9b4e` → `51ba4df`

Colab 余额用尽后，我们转回本地 **Apple M5 Pro（64 GB 统一内存）**，先做零成本法医尸检，再连推四版结构与工程升级：

1. **A10 三大结构性病灶确诊**：
   - **病灶 #1（卡池大面积死锁 + Logit 鸿沟）**：`fool_card_autopsy` 揭露 35+ 张核心成长/箭矢牌抓取率 `0.0%`，其中 20+ 张被压在最优动作下方 **`7.0–17.88` 个 logit**（如 `GROWTH 17.88`, `FLORESCENCE 16.51`, `TUNE 11.61`, `BLOSSOM_SHOT 10.02`, `ARCHERY 7.52`, `ENCORE 7.08`）。`probe_best_of_8` 同时证明：若只强迫抓箭矢/能力牌而不重训战斗策略，Best-of-8 胜率仅 `2/64 (3.12%)`——说明**宏观构筑与战斗微操必须同步协同演化**。
   - **病灶 #2（缺乏候选 ↔ 逐张卡组/遗物交叉注意力）**：原 `Policy` 仅对 17 张表做均值池化后用 2 层 MLP 独立打分候选，候选牌看不到牌组内具体单卡或具体遗物的协同。
   - **病灶 #3（A10 双 Boss 激励缺位）**：原 `objective.py` 对 Act 1 Boss 和 A10 第一只三幕 Boss 均给 `0.0` 额外奖励。
2. **Fool v13.0 → v13.2（`45a9b4e`, `0645387`, `34f40a6`）**：
   - **零误差 `CandSynergyBlock`**：为 `Policy` 新增 `Cand → Deck+Relic` 多头交叉注意力 + `Cand ↔ Cand` 多头自注意力（`16.86M → 18.07M`，零初始化输出投影，迁移到 A10 冠军验证 **`0.00e+00`** 逐位等价！），并在 `opt_aux` 内配 `4.0×` 独立学习率。
   - **A10 双 Boss / Act 1 Boss 奖励 + `elite2` / `boss3` 优先 Harvest**（`boss3:512, boss2:256, elite2:128, boss:128`）。
   - **唤醒死卡三件套的迭代纠偏**：
     - `v13.0` 发现 `macro_mc.py` 中旧 `ref_logp = max(old_logp, beh_logp - 2.0)` + `clamp(-2.5, 2.5)` 会让 `old_logp < -6` 的所有死卡梯度**严格为 0**（已在 `v13.1` 彻底修复）；
     - `v13.0/v13.1` 的非对称 `discovery_is_floor = 0.25` 导致 `ab-512` 出现熵膨胀回撤（`8/512 → 4/512`，尽管 `dev-128` 升至 `0.5561`）；`v13.2` 立即修正为**严格对称 IS 下限 `0.08` + Margin-Hinge Logit L2（仅对 `|lg| > 5.0` 施压，健康区间零梯度）+ Gap-Aware UCB**，在 30 分钟短跑中将 `ent` 稳稳锁在 `0.198`、`ckl = 0.0000`。
3. **本地 M5 Pro 两级工程加速（v13.3 MPS → Apple MLX）**：
   - **`v13.3`（`6a495d1`, `898bdcb`）**：在 PyTorch MPS 上消除 `CandSynergyBlock` `.tolist()` 硬同步、CPU 侧预裁剪 `deck`/`relics`、清理热路径 `arange`/`clone` 并扩展至 `envs=1024, mb=1024`，纯 PPO 从 `780 → 1,012 sps`，`dev-128` 从 `63.5s → 52.2s`（同时实测确认 PyTorch 2.15 MPS `torch.compile` 不可用）。
   - **Apple Silicon MLX 全栈迁移（`51ba4df`）**：完整重写 `sts2train/mlx_backend/` 8 个模块（v3/v4/EffectEncoder/Policy+CandSynergyBlock/双向 `.pt` 权重桥/零拷贝分桶 RolloutStore/全路径 `mx.compile` 训练与评测引擎），并在测试中抓获修复了 MLX 只读 `@mx.compile` 必须显式传入 `inputs=model.state` 的隐蔽陷阱（加入回归测试），最终以 `53/53` 单测通过、`8.11e-06` 前向误差、`2.67e-08` 梯度误差实现 **`2,068 sps`（纯 PPO）/ `1,752 sps`（全套 PPO+Macro-MC+CKL）/ `23.9s`（`dev-128` 评测）/ `8.57 GB` 峰值内存**，相比原 MPS 提速 **2.0×–2.7×**！

---

## 9. 经验总汇与迈向 A10 ≥ 50% 的后续路线图

### 经过严格对照验证「确实有效」的方法
1. **全 17 表 + 全部 7 套输入（尤其 `inputs_v4` 解析触发与 `EffectEncoder`）+ `fresh_outlet_init`**（突破 5.5M 0.58 天花板的决定性前提）。
2. **无限新种子流 `G=8` 同种多副本 + 解耦双视界 `Macro-GRPO`**（零过拟合，A0 单轮提速 2.3×，A8 零样本与未见集同步提升）。
3. **Bit-Exact Critic-Only Warmup（`KL === 0.000000`）+ Null-Space Combat-KL Anchor（`ckl = 0.0000`）**（根治续训/改奖/升阶时的 Critic 尺度休克与跨任务干扰）。
4. **Sharp-Flip（`ei_mix=0.85, shrink=1.5`）+ 全分布零空间锚定的 `Harvest + Boss FightSearch EI`**（独立 R32 增益 `+35σ..+51σ`，A10 `ab-512` 首次稳定拿到 8/512）。
5. **对称 IS + Margin-Hinge Logit L2（`|lg|>5`）+ 隔离 `opt_aux` + `win_bonus=2.0–2.5` + Apple MLX 算子融合**。

### 经过严格验证「有害或低效」的坑（后续避免重踩）
- 非对称 IS（`discovery_is_floor` 只给正优势）或 `Winner-SIL` 的 `w_surp = 1 - p(a*)`（必然引起熵膨胀）；
- 柔和混合 `ei_mix = 0.25` 或排除 Boss 的不完整 KL 锚定；
- 未做 Critic Warmup 直接改 `win_bonus` / 升阶；
- 在 `<2% WR` 死区长期纯无模型 PPO 训练（破坏后期构筑，需靠 Boss EI 或高胜率阶段维持对照信号）；
- 势能 `HpShaping`（削弱火堆锻造与 Soup）与 `elite` 锚点泛滥。

### 下一步冲击 A10 ≥ 50% 的最清晰杠杆
1. **基于 `fool-a10-best-syn-v130-init-u4450.pt` 跑长程 MLX / G4 训练**：目前 `v13.2/v13.3` 与 `MLX` 只做了 30 分钟与 4-update 验收，尚未给 `CandSynergyBlock` + 零膨胀死卡唤醒（Gap-Aware UCB + Margin-Hinge L2）留足 500–2,000 updates 的协同演化窗口。
2. **将 `v12.1` Sharp-Flip Null-Space Boss FightSearch EI 叠加到 `v13.2+`（尤其是 Act 3 DoubleBoss 环）**：目前 MLX 后端已完整内置 `ei_nullspace_step`；当死卡复苏带来新构筑后，Boss EI 负责教会战斗网络驾驭箭矢/能力新引擎并突破 Act 3 双 Boss（当前 31/78 → 8/31 转换率是最大缺口）。
3. **从头训练（Scratch）带 `CandSynergyBlock` + `v13.2` 全套防塌缩机制的新谱系**：彻底避免从已有 `-17` logit 鸿沟的旧权重上“解冻”，直接让 18.07M 网络在 A0/A8 黄金阶梯上原生学会完整愚者卡池（旋律 + 箭矢 + 能力三引擎）。
