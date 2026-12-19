# 愚者（THE FOOL）RL v5 → v13 + Apple MLX 训练结果与模型清单（2026-12-18）

> 本分支（`feat/fool-rl-v5`，基于 `v0.113.0` Route C 模拟器 `Sts2Sim.Vec`）从零随机权重出发，历时 4 天（2026-12-12 → 2026-12-16，71 个研发提交 `c955cd6..51ba4df`），系统探索了从 5.5M 精简网络到 18.07M 全观测架构 + Paired-Seed GRPO-Macro + Null-Space Combat-KL + Bit-Exact Critic Warmup + Sharp-Flip Boss FightSearch EI + CandSynergyBlock + Apple Silicon MLX 的完整路线。
>
> - **机器可读完整评测集**：[`docs/results/evals-fool-v5-to-v13-2026-12-18.json`](results/evals-fool-v5-to-v13-2026-12-18.json)（收录 39 份已验证 `report.json`）
> - **完整中间探索与尸检复盘日志**：[`docs/research-log-fool-v5-to-v13-2026-12-18.md`](research-log-fool-v5-to-v13-2026-12-18.md)
> - **模型权重与 39 份原始评测报告下载（GitHub Release）**：[`fool-rl-v13-mlx-2026-12-18`](https://github.com/Alchemist-X/hack-sts2/releases/tag/fool-rl-v13-mlx-2026-12-18)

---

## 一句话总结

在**纯神经网络、评测零搜索、关 loop-breaker（`greedy-off`）、完整 v0.113.0 规则（`macros=all`, `mask_drop_potion=True`）、零合法性错误、零卡死、100% 可回放**设定下：

- **A0**：从零随机权重训至 **`42.19%`（108/256），平均进度 `0.8113`，进三幕 `65.6%`（168/256）**（历史基线 Run 1 为 `13.3%`）。
- **A5**：升阶至 **`26.95%`（69/256）**。
- **A8**：升阶至 **`17.97%`（46/256）**，独立未见测试集 `diag-unseen-a8-s128` 验证 **`16.41%`（21/128），进度 `0.7229`，进三幕 `49.2%`（63/128）**。
- **A10（双三幕 Boss）**：
  - 官方冻结验证集 **`fool-a10-ab-s512`**：从零样本 `0.98%`（5/512，进度 `0.5060`，进三幕 93）推至 **`1.56%`（8/512，95% Wilson CI `[0.79%, 3.05%]`），平均进度 `0.5255` `[0.5034, 0.5477]`，平均层数 `27.15`，进三幕 `106/512`（20.7%）**（对比仓库历史 Silent A10 15 亿步 `0/512` / 进度 `0.500`、Fool Run 1 7.5 亿步 `0/128` / 进度 `0.4586`）。
  - 官方开发集 **`fool-a10-dev-s128`**：最高单点 `a10_live_best` 达 **`2.34%`（3/128；G4 在线评测 4/128），平均进度 `0.5624` `[0.5166, 0.6081]`，平均层数 `28.92`，进三幕 `31/128`（24.2%）**；v13.0 `CandSynergyBlock` 本地首轮达 `0.5561`（3/128）。
  - **严格保留未动**：最终考试盲测集 `sim/tools/eval/seedsets/fool-a10-ab2-s512.json` **全程零触碰**。
- **本地 Apple Silicon MLX 迁移**：完成 18.07M 全栈向原生 **Apple MLX（`mx.compile` + bf16 激活流）** 的等价迁移（53/53 单测通过，前向 fp32 误差 `8.11e-06`，反向全局梯度相对误差 `2.67e-08`，与 PyTorch `.pt` 权重哈希逐位一致），在 M5 Pro 64 GB 上将训练提速至 **`2,068 sps`（纯 PPO）/ `1,752 sps`（全套 PPO+Macro-MC+Combat-KL）**，将 `dev-128` 评测从 `52.2s` 压至 **`23.9s`（2.18×–2.66× 加速）**，内存峰值仅 `8.57 GB / 64 GB`。

---

## 评测口径与公平性声明

- **协议**：Protocol v0.2（`sim/tools/eval/sts2eval/progress.py`），胜利 = `1.0`，否则 `((a - 1) + min(c, L_a - 1) / L_a) / 3`。
- **主读数**：`greedy-off`（确定性 `argmax`，`loop_breaker=off`，评测期 **0 搜索**、不读取隐藏牌序/敌人隐藏意图）。
- **数据隔离**：训练全程采用无限新种子流（`StreamEnv`），自动隔离仓库内全部 14–28 个冻结评测种子集；最终考试集 `fool-a10-ab2-s512.json` 从未评测。
- **可复现性**：所有官方评测均为 `0` 非法动作、`0` 卡死（`stuck=0`）、`0` 步数截断（`capped=0`）、`100%` 完整对局可回放。

---

## 1. 发布的里程碑模型清单（GitHub Release）

全部权重均为精简 `weights-only` `.pt`（71–76 MB），同时兼容 **PyTorch（CUDA / MPS / CPU）** 与 **Apple MLX（`--device mlx`）**，托管在 Release [`fool-rl-v13-mlx-2026-12-18`](https://github.com/Alchemist-X/hack-sts2/releases/tag/fool-rl-v13-mlx-2026-12-18)（附 `SHA256SUMS` 与 `MANIFEST.json`）：

| 文件名 | 大小 | 参数量 | 训练阶段 / Update / 步数 | `weights_hash` | SHA-256 前 12 位 | 代表评测成绩（纯 NN `greedy-off`） |
|---|---:|---:|---|---:|---:|---|
| **`fool-a10-best-v121-u4450.pt`** | 71.0 MB | 16,857,808 | A10 v12.1 · u4,450 · 583.3M | `f61425e36d030d2b` | `b5dd12de2012` | **A10 `ab-512` 冠军**：**8/512 (1.56%)**, prog **0.5255**, flr 27.15, Act3 106/512 |
| **`fool-a10-best-syn-v130-init-u4450.pt`** | 75.9 MB | 18,068,944 | A10 v13.0 零误差扩展起点 · u4,450 | `42d911d3b2ea4d6d` | `958d4c8b3154` | 与 A10 冠军 **0.00e+00 逐位等价**（已植入 `CandSynergyBlock`，推荐作为后续 MLX/CUDA 续训基座） |
| **`fool-a10-live-peak-v121-u4500.pt`** | 71.0 MB | 16,857,808 | A10 v12.1 · u4,500 · 589.8M | `e10f83140346b0c2` | `52877bd0e3de` | **A10 `dev-128` 最高**：**3/128 (2.34%)**（G4 4/128）, prog **0.5624**, flr 28.92, Act3 31/128 |
| **`fool-a10-v130-syn-u4530.pt`** | 75.9 MB | 18,068,944 | A10 v13.0（已训练 `CandSynergyBlock`）· u4,530 | `76e44c29258ccbae` | `8b8f12526698` | A10 `dev-128` **3/128**, prog **0.5561**；`ab-512` 4/512, prog 0.5162 |
| **`fool-a10-v133-syn-ema-u4482.pt`** | 75.9 MB | 18,068,944 | A10 v13.3 M5 Pro 30m EMA · u4,482 | `e0db6c4cb3cfff5d` | `d08c0366e6ee` | A10 `ab-512` **6/512 (1.17%)**, prog 0.5133（`v13.3` 首轮 30 分钟短跑） |
| **`fool-a8-best-v82-u3650.pt`** | 71.0 MB | 16,857,808 | A8 v8.2 · u3,650 · 478.4M | `03b86ef775f8df26` | `4d132cafab23` | **A8 冠军**：val **46/256 (17.97%)**；未见 A8 **21/128 (16.41%)**, prog **0.7229**；ZS A10 prog 0.5304 |
| **`fool-a5-soup-v65-u2550.pt`** | 71.0 MB | 16,857,808 | A5 v6.5 Soup · u2,550 · 334.2M | `c54af529698d4e67` | `b779881fd56d` | A5 里程碑：val **69/256 (26.95%)**；ZS A10 prog 0.4532 (1/128) |
| **`fool-a0-champion-v65-u2350.pt`** | 71.0 MB | 16,857,808 | A0 v6.5 GRPO-Macro · u2,350 · 308.0M | `74db062e3e020110` | `11dbbce28837` | **A0 冠军**：val **108/256 (42.19%)**, prog **0.8113**, Act3 168/256；ZS A7 20.3%, A8 13.3% |

此外 Release 附带 `eval-reports-fool-v5-to-v13.tar.gz`（273 KB，含全部 39 份逐局 `report.json` 与 `report.md`）。

---

## 2. 跨难度与跨阶段核心评测总表

### 2.1 A10 核心评测演进（`fool-a10-dev-s128` & `fool-a10-ab-s512`，纯 NN `greedy-off`）

| 阶段 / 模型 | 种子集 | 局数 | 胜率（胜/局） | progress v0.2 [95% CI] | 平均层数 | 到达 Act 1 / 2 / 3 | 备注 |
|---|---|---:|---:|---:|---:|---|---|
| 历史基线：Fool Run 1（750M 步） | `fool-a10-dev-v1` | 128 | 0.00% (0/128) | 0.4586 | — | 进 Act3: 12/128 | `docs/fool-run2-plan-2026-11-15.md` |
| 历史基线：Silent A10（1.53B 步） | `silent-a10-ab-v1` | 512 | 0.00% (0/512) | 0.500 | — | — | `docs/results-silent-a10-2026-11-06.md` |
| v6.3 R7 A0 模型零样本 | `fool-a10-dev-v1` | 128 | 0.78% (1/128) | 0.4060 [0.3690, 0.4431] | 21.35 | 80 / 40 / 8 | 从零训练 208M 步即首破 A10 双 Boss |
| v6.5 A0 冠军零样本（`u2350`） | `fool-a10-dev-v1` | 128 | 0.78% (1/128) | 0.4923 [0.4451, 0.5395] | 25.52 | 61 / 41 / 26 | `GRPO-Macro` 令 A10 三幕率翻倍（12→26） |
| v6.6 直接训 A10 R1（`ab-512`） | `fool-a10-ab-v1` | 512 | 0.39% (2/512) | 0.5031 | — | 进 Act3: 77/512 | 陷入 `<2%` 死区，反而令 A7/A8 胜率腰斩 |
| v6.7 A8 R2 零样本 | `fool-a10-dev-v1` | 128 | 0.00% (0/128) | 0.5036 [0.4587, 0.5485] | 26.09 | 61 / 45 / 22 | 黄金阶梯 A8 零样本即追平直训 A10 |
| v8.1 A8 R1 零样本 | `fool-a10-dev-v1` | 128 | 1.56% (2/128) | 0.5265 [0.4814, 0.5715] | 27.20 | 56 / 45 / 27 | 解耦 Combat-PPO + Pure-Strategic Macro-GRPO |
| v8.2 A8 冠军零样本（`u3650`） | `fool-a10-dev-v1` | 128 | 0.78% (1/128) | 0.5304 [0.4836, 0.5771] | 27.38 | 57 / 41 / 30 | 零样本进三幕 23.4%；`ab-512` 零样本 5/512 (0.5060) |
| **v12.1 A10 冠军（`u4450`）** | **`fool-a10-ab-v1`** | **512** | **1.56% (8/512)** | **0.5255 [0.5034, 0.5477]** | **27.15** | **218 / 188 / 106** | **全系列 A10 `ab-512` 最佳（+3 胜，+0.0195 进度，+13 三幕）** |
| **v12.1 A10 冠军（`u4450`）** | `fool-a10-dev-v1` | 128 | 1.56% (2/128) | 0.5388 [0.4942, 0.5835] | 27.79 | 50 / 50 / 28 | 同模型在 dev-128 读数 |
| **v12.1 A10 峰值（`u4500`）** | **`fool-a10-dev-v1`** | **128** | **2.34% (3/128)** | **0.5624 [0.5166, 0.6081]** | **28.92** | **49 / 48 / 31** | **全系列 A10 `dev-128` 最高进度（G4 CUDA 同点 4/128, 0.5625）** |
| v13.0 `CandSynergyBlock`（`u4530`） | `fool-a10-dev-v1` | 128 | 2.34% (3/128) | 0.5561 [0.5143, 0.5978] | 28.62 | 45 / 56 / 27 | 本地 M5 Pro 首轮，后在 `ab-512` 降至 4/512 (0.5162) |
| v13.3 M5 Pro 30m 最佳（`u4470`） | `fool-a10-dev-v1` | 128 | 2.34% (3/128) | 0.5524 [0.5070, 0.5978] | 28.44 | 50 / 47 / 31 | 30 分钟短跑（仅 20 次 post-warmup 更新） |
| v13.3 M5 Pro 30m EMA（`u4482`） | `fool-a10-ab-v1` | 512 | 1.17% (6/512) | 0.5133 [0.4918, 0.5348] | 26.56 | 229 / 193 / 90 | 短跑 30 分钟，验证 v13.2/v13.3 零熵膨胀与零同步提速 |

### 2.2 A0 / A5 / A7 / A8 / A9 阶梯里程碑

| 难度 | 代表模型 | 种子集 | 局数 | 胜率（胜/局） | progress v0.2 | 平均层数 | 到达 Act 1 / 2 / 3 |
|---|---|---|---:|---:|---:|---:|---|
| **A0** | v5.4.2（5.5M 精简网络） | `val-a0-s256` | 256 | 0.78% (2/256) | 0.5663 | 29.0 | — |
| **A0** | v6.0 R1（16.9M 全观测，65.5M 步） | `val-a0-s256` | 256 | 3.91% (10/256) | 0.6878 | 34.7 | 进 Act3: 90/256 |
| **A0** | v6.2 R5（引入 `Macro-MC`，158M 步） | `val-a0-s256` | 256 | 14.84% (38/256) | 0.7904 | 39.3 | 进 Act3: 144/256 |
| **A0** | v6.4 R2（`IW-Macro-MC`，G=1） | `val-a0-s256` | 256 | 32.81% (84/256) | — | — | — |
| **A0** | **v6.5 A0 冠军（`G=4 GRPO-Macro`）** | **`val-a0-s256`** | **256** | **42.19% (108/256)** | **0.8113** | — | **35 / 53 / 168** |
| **A5** | v6.5 A5 Soup（`u2550`） | `val-a5-s256` | 256 | **26.95% (69/256)** | — | — | — |
| **A7** | v6.5 A0 冠军零样本 | `probe-a7-s128-v1` | 128 | **20.31% (26/128)** | 0.7107 | 35.41 | 31 / 33 / 64 |
| **A8** | v6.7 A8 R2（`u2750`） | `probe-a8-s128-v1` | 128 | 17.19% (22/128) | 0.6707 | 33.61 | 34 / 42 / 52 |
| **A8** | **v8.2 A8 冠军（`u3650`）** | **`val-a8-s256`** | **256** | **17.97% (46/256)** | 0.6647 | — | (R3 best prog 0.6825, Act3 115/256) |
| **A8** | **v8.2 A8 冠军（未见诊断集）** | **`diag-unseen-a8-s128-v1`** | **128** | **16.41% (21/128)** | **0.7229** | **36.08** | **24 / 41 / 63** |
| **A8** | **Boss-Only FightSearch Oracle（对比探针）** | `v6-dev-a8-s128` 前 32 局 | 32 | **28.13% (9/32)** vs 贪心 18.75% (6/32) | — | — | 同牌组仅改 Boss 战操作即 **+9.38%（相对 +50%）** |
| **A9** | v6.5 A0 冠军零样本 | `probe-a9-s128-v1` | 128 | 2.34% (3/128) | 0.4197 | 21.92 | 76 / 39 / 13 |
| **A9** | v6.7 A8 R2 零样本 | `probe-a9-s128-v1` | 128 | 0.78% (1/128) | 0.4626 | 24.04 | 68 / 47 / 13 |

---

## 3. A10 512 局深度死亡漏斗与卡池诊断（`fool-a10-best-v121-u4450.pt`）

在 `fool-a10-ab-s512`（512 局）上的逐阶段存活漏斗与进房平均血量：

| 阶段 | 进入局数 | 通过局数 | 通过率 | 进 Boss 平均血量 | 主要死因（Top Killers） |
|---|---:|---:|---:|---:|---|
| Act 1 常规/精英 | 512 | 462 | 90.2% | — | `TERROR_EEL_ELITE`、`BYGONE_EFFIGY_ELITE` 等 |
| **Act 1 Boss** | 462 | 294 | **63.6%** | **83.2%** | `WATERFALL_GIANT` (41), `VANTOM` (35), `LAGAVULIN_MATRIARCH` (30), `CEREMONIAL_BEAST` (27) |
| Act 2 常规/精英 | 294 | 190 | **64.6%** | — | Act 2 精英 59 死 + 常规 45 死（`ENTOMANCER` 28, `INFESTED_PRISMS` 19, `DECIMILLIPEDE` 12） |
| **Act 2 Boss** | 190 | 106 | **55.8%** | **80.1%** | `KNOWLEDGE_DEMON` (31), `KAISER_CRAB` (31), `THE_INSATIABLE` (22) |
| Act 3 常规/精英 | 106 | 78 | 73.6% | — | Act 3 常规/精英 28 死 |
| **Act 3 Boss #1** | 78 | 31 | **39.7%** | **87.7%** | `TEST_SUBJECT` (18), `QUEEN` (17), `AEONGLASS` |
| **Act 3 Boss #2（A10 双 Boss）** | 31 | **8** | **25.8%** | **42.3%** | 连续双 Boss 间零回血，残血被第二 Boss 数值碾压 |

**核心病灶**（`fool_card_autopsy` 128 局审计）：模型进每一幕 Boss 时几乎满血（**80%–88%**），却因 **卡池高度塌缩** 在后期缺乏指数级成长（Scaling）：35+ 张愚者核心成长/箭矢体系牌（如 `ENCORE 0/64`, `ARCHERY 0/98`, `TUNE 0/103`, `GROWTH 0/114`, `EXPLOSIVE_ARROWS 0/49`, `QUIVER 0/30`, `BLOSSOM_SHOT 0/112`, `TRICK_SHOT 0/91`, `CHO_CHORUS 0/57`, `KI_VERSE 0/34`, `ENNUI 0/39`, `HONING 0/47`）抓取率为 **`0.0%`**，其 logit 被固化在最优选项下方 **`7.0–17.88`**，形成传统熵正则无法翻越的 **Logit 鸿沟**；这就是 v13.0–v13.2 引入 `CandSynergyBlock` + Gap-Aware UCB + Margin-Hinge Logit L2（`|lg|>5`）的直接动因。

---

## 4. Apple Silicon MLX 迁移实测与等价性验证（M5 Pro 64 GB，18.07M 参数）

| 指标 | PyTorch MPS `v13.0` (`512/512`) | PyTorch MPS `v13.3` (`1024/1024`) | **Apple MLX (`1024/1024` bf16 + `mx.compile`)** | 加速比（相对 `v13.3` / `v13.0`） |
|---|---:|---:|---:|---:|
| Critic Warmup (`kl=0.0000`) | — | ~2,552 sps | **4,457 sps** (`infer=7.1s, upd=7.0s`) | **1.75×** |
| 纯 PPO 吞吐 (`kl=0.0038`) | ~780 sps | ~1,012 sps | **2,068 sps** (`infer=7.1s, upd=24.1s`) | **2.04× / 2.65×** |
| 全栈 PPO + Macro-MC(`2048`) + Combat-KL + Harvest | ~650 sps | ~900 sps | **1,752 sps** (`kl=0.0010, ckl=0.0001`) | **1.95× / 2.70×** |
| `fool-a10-dev-s128` 精确 fp32 评测 | 63.5 s | 52.2 s | **23.9 s** | **2.18× / 2.66×** |
| 进程峰值 RSS / Metal 峰值 | ~4.5 GB | ~6.5 GB | **8.57 GB RSS**（13.4% RAM）/ 7.9–10.2 GB Metal | 内存安全充裕（硬限 33.7 GB） |

- **数值与测试验收**：`53 / 53` `pytest` 全部通过（`tests/test_mlx_backend.py` + `test_paired_grpo_macro.py` + `test_harvest.py` + `test_perf.py`）；`CPU fp32` 前向最大误差 `8.11e-06`（logits）/ `1.79e-07`（value）、argmax `100.0%` 一致、反向全局梯度范数相对误差 `2.67e-08`、`.pt` 双向导出 `weights_hash` 逐位一致。

---

## 5. 复现评测与继续训练命令

```bash
cd sim/tools/train

# 1. 下载 Release 模型后，在 Apple Silicon 上用 MLX 快速评测（23.9s 跑完 dev-128）
STS2_EFFECTS_DIR=../effects/out/v0.113.0 \
  .venv/bin/python -m sts2train.cli eval \
  --checkpoint /path/to/fool-a10-best-syn-v130-init-u4450.pt \
  --seedset ../eval/seedsets/fool-a10-dev-s128.json \
  --out /tmp/eval_fool_a10_dev \
  --device mlx --threads 12 --macros all --loop-breaker off

# 2. 基于 18.07M 零误差扩展基座，在本地 Apple Silicon（MLX）或云端 CUDA 上续训
.venv/bin/python -m fool_v5.gauntlet \
  --backend auto --engine v6 --stages 10 --start-asc 10 \
  --init-ckpt /path/to/fool-a10-best-syn-v130-init-u4450.pt \
  --work-dir ../../runs/fool_a10_continue \
  --seedsets-dir ../eval/seedsets \
  --stream-group-size 8 --round-minutes 90
```
