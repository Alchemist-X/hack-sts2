# 游戏版本迁移手册（playbook）

目的：游戏大版本更新后，把整套栈（反编译真值 → sim → 差分闸 → 评测
harness）在 **≤1–2 天**内迁到新版本。由 v0.107.1→v0.111.0 搬迁沉淀
（2026-10-30）；每次迁移后回填教训。

## 触发与检测

- recorder 每局 manifest 记录游戏版本——新版本首次出现即触发本手册。
- CLAUDE.md 既有规则：游戏更新后重建 recorder 并对 fresh decompile 复核
  钩子（docs/hook-map.md 漂移流程）。

## 工具（2026-11-01）

```bash
# 一条命令看清迁移面：双树 diff → 变更文件 / 模型 id / sim 文件 / 规格条文 / 测试 / 重跑计划
python3 scripts/version_delta.py <旧树> <新树> --old-version A.B.C --new-version X.Y.Z \
    [--out tmp/version-delta/<名>] [--cite-tree <规格引用的树>]
# 清单执行器：默认 dry-run 只打印；--run 依次执行可自动的步骤，首个失败即停
scripts/version_update.sh <旧树> <新树> --new-version X.Y.Z [--old-version A.B.C] \
    [--bundles <G0 bundle 目录>] [--bundles-v2 <G3 目录>] [--run]
python3 -m unittest discover -s scripts -p 'test_*.py'      # version_delta, kernel_map, version_stubs, hook_drift
# 逐模型工作包（差分 manifest → packets/INDEX.md + 每模型一页；新模型带骨架，--check-skeletons 编译验证）
python3 scripts/version_stubs.py <out>/manifest.json --out <out> [--check-skeletons] [--trimmed-index F --top N]
# 录像钩子漂移：docs/hook-map.md + mod/src 的目标对一棵反编译树逐个核对（退出码 1 = 有漂移）
python3 scripts/hook_drift.py --tree <新树> [--json F] [--md F]
# 合成"新版本"树（无真实新版本时演练整条流程）
python3 scripts/version_synthetic.py <源树> <目标目录> [--force]
# 内核映射：反编译内核文件 → sim 文件（version_delta 读它）；新树上先重生成，--check 只校验不写
python3 scripts/kernel_map.py [--tree <新树> --tree-version X.Y.Z] [--unmapped] [--check]
```

- **内核映射 `sim/specs/kernel-map.json`**（`scripts/kernel_map.py` 生成，2026-11-02）：内核没有内容那样的
  `Defs/<Class>.cs` 一一对应，靠这张表回答"这个内核文件变了，要动哪些 sim 文件"。键是相对树根的反编译路径
  （`MegaCrit.Sts2.Core.Commands/PowerCmd.cs`），`key` 是规格引用形式。三类派生来源逐文件记在 `via`：
  `type`（sim Core 声明同名类型，或固定改名 `<T>State`、`<X>Model → <X>Def`；内容 Defs 不算）、`cite`（sim
  源码注释里的 `文件:行`）、`spec`（规格 / sim-port 文档里同一行既引用反编译文件又点名 sim 符号，至少 2 行；
  若该符号同时是游戏类型，只算它自己的文件）。其余靠手工：`curated`（单文件记录，`replace` 可覆盖派生结果）
  与 `patterns`（按命名空间 glob，如 `Saves/*` → `no_port`）；脚本重生成时保留这两块。状态：`mapped`
  （列出 sim 文件）/ `no_port`（有意不移植，必须写 reason）/ `unmapped`（待评审）。v0.111.0 Linux 树：564 个
  内核文件，mapped 374、no_port 190、unmapped 0（派生：type 201、spec 79、cite 23；手工：pattern 116、
  curated 66 个文件）。`version_delta.py` 对 kernel 文件把映射里的 sim 文件并入 `sim_files`，报告新增
  "Kernel map coverage" 一节（变更内核文件的 mapped / no_port / unmapped 计数、unmapped 文件及行数、
  no_port 文件及理由），unmapped 进入重跑计划的 notes。树里新增、表里没有的内核文件按 `patterns` 兜底，否则
  记 `unmapped`。

- `version_delta.py`（纯 stdlib）：两种目录布局（嵌套 `MegaCrit/sts2/Core/Models/Cards/X.cs` 与扁平
  `MegaCrit.Sts2.Core.Models.Cards/X.cs`）统一成规格引用的键 `Models.Cards/X.cs`；去注释、空白、换行、
  `using` 后再比，纯格式变化记 `cosmetic`；同名跨命名空间记 `moved`。分类：content（卡/遗物/药水/能力/
  怪物/遭遇/事件及其余模型种类）、kernel（Commands、Hooks、Combat/Entities、Random、Map、Rewards、Rooms、
  Runs、Saves 等）、out_of_scope（Nodes/UI/VFX/联机/平台/开发工具）。映射：`sim/specs/inventory/<kind>.json`
  的 `file → model_id`（缺省按 Slugify 推）、`Defs/<Class>.cs` 与同名 sim 文件、sim 源码里的反编译路径引用；
  规格条文：`sim/specs/**/*.md` 与 `docs/sim-port/*.md` 中每条 `文件:行` 引用在 `--cite-tree`（默认
  Linux 真值树）里落到成员（方法/属性；状态机与 lambda 归其源方法，重载按参数类型区分），命中级别
  `line` / `member` / `added` / `removed`；测试：`Sts2Sim.Tests` 里提到模型 id、类名或映射 sim 类的方法。
- **批量改动识别**：同一编辑模式（类名掩码后）出现在 ≥8 个文件即为 bulk（如 `FromCard(this)` →
  `FromCard(this, cardPlay)` 一处签名变更覆盖 178 个文件）；只含 bulk 的文件标 `bulk only`，其余才是逐文件
  移植清单。
- **反编译设置不一致检测**：一棵树把 async 方法输出为 `IAsyncStateMachine` 结构体、另一棵输出 `async
  Task` 时，报告顶部告警（这种对比几乎每个文件都"变"）——先用相同 ILSpy 设置重反编译。
- 输出：`<out>/report.md`（汇总表、重跑计划、bulk 表、逐文件表、需重读的规格条文、逐文件规范化 diff，行号
  为原文件行号）+ `<out>/manifest.json`（`sts2sim.version-delta/v1`）。全树对比约 10 s（设置不一致时
  约 25 s）。
- 重跑计划规则：任一 kernel 变更 ⇒ 全量测试 + run soak；内容按种类映射 content soak（卡/能力/附魔/苦难/
  充能球 → `EveryCard`，怪物/遭遇/能力 → `EveryEncounter`，遗物 → `EveryRelic`，药水 → `EveryPotion`）；
  战斗内核或战斗内容变更 ⇒ G0；任何范围内变更 ⇒ G3；rng/save 变更 ⇒ 先查 `Saves.Migrations`；版本号
  变化 ⇒ `GameVersions.Default` 与 `knowledge/source/v<ver>` 必须迁移，增删模型列为 `VersionExclusive`
  候选。
- 演示：[v0.107.1 → v0.111.0 报告摘要](version-delta-demo-2026-11-01.md)（content 546 / kernel 134，
  其中 228 个内容文件只含 bulk 改动；W0 人工清单的 171 个 `changed` 全部命中；变更内核文件有 sim 文件的
  由 45 升到 95 / 134，其余 39 个是 `no_port`）。
- **W0 清单补漏**：`version_delta.py` 找到、W0 两个来源都漏掉的"唯一改动"内容文件，逐个人工判定后写入
  `sim/tools/inventory/classify/version-deltas/triage.py` 的 `MANUAL_VD`，`build.py` 把它们并入
  `sim/specs/inventory/version-deltas.json`（`sources: version_delta`）。迁移到新版本时同样处理：报告里
  "有唯一改动但不在 W0 清单"的文件必须判定，否则 taint 过滤会把真改动的旧录像当成可比。

## 一键执行器：差分 → 工作包 → 钩子漂移 → 构建 → 测试 → 闸门（2026-11-02）

版本更新现在是一份基本自动跑完的清单：`scripts/version_update.sh` 默认 dry-run（只跑写入 `<out>` 的分析三步，
其余步骤打印命令），`--execute` 依次执行全部可自动步骤，首个失败即停；结尾打印并写出 `<out>/CHECKLIST.md`
（每步状态 + 剩余人工项）。

| 步 | 内容 | 自动化 | 产物 |
| --- | --- | --- | --- |
| 1 | 反编译新版本 | 人工 | 新树 + 指纹 |
| 2 | `version_delta.py`（内核映射未覆盖、反编译设置不一致会生成 action 项） | dry-run 也跑 | `manifest.json`、`report.md` |
| 3 | `version_stubs.py`：每个变更/新增/删除内容模型一个工作包；`--check-skeletons` 把新模型骨架放进 sim Core 编译一遍（仅 execute） | dry-run 也跑 | `packets/INDEX.md`、`packets/<kind>/<ModelId>.md`、`index.json` |
| 4 | `hook_drift.py`：`docs/hook-map.md` 最新附录的 Patched members 表、Events、FieldRefs 段，加 `mod/src` 里每个 `patch:`/`event:`/`fieldref:` 目标，逐个对新树查文件、类型、成员、返回类型、参数类型与参数名（Harmony 按名绑定） | dry-run 也跑；漂移不致命，生成 action 项 | `hook-drift.md/json` |
| 5 | inventory 重生成 | 人工（会改 `sim/specs/inventory`） | |
| 6 | `GameVersions.Default` / `[VersionExclusive]` | 人工 | |
| 7 | 知识导出 | 提醒（`--export-knowledge` 且装有新版游戏才自动） | `knowledge/source/v<ver>` |
| 8 | 构建 `--no-incremental`，0 警告 0 错误 | execute | `logs/build.log` |
| 9 | 受影响测试（delta 的测试过滤 + content soak + run soak）；`--full-tests` 跑全量 | execute | `logs/tests.log` |
| 10 | selftest 300 局 | execute | `logs/selftest.log` |
| 11 | G0（`--bundles` 或环境变量 `STS2SIM_G0_BUNDLES`） | execute | `g0.json` |
| 12 | G3（`--bundles-v2`） | execute | |
| 13 | harness 搬迁（recorder/MCP 重建、规则证据、存档基线、benchmark minor bump；逐步清单见附录 A） | 人工 | |

工作包内容见 [`docs/version-stubs-demo-2026-11-02.md`](version-stubs-demo-2026-11-02.md)（v0.107.1 → v0.111.0：
546 个包，新增 36 / 删除 3 / 唯一改动 279 / 纯批量 228，23 个骨架全部编译通过）。钩子检查在当前 v0.111.0 树上
0 漂移（59 个 hook-map 目标 + 57 个 mod 目标全部 ok，0.3 s），在 v0.107.1 树上也是 0 漂移（26 个行号移动，仅提示）。

### 合成版本对的实跑记录

没有第二个真实新版本时，用 `scripts/version_synthetic.py` 从规则真值树造一棵"新版本"树：演示文档的五处规则改动
（`Bash` 伤害 8 → 9、`LeafSlimeM` ClumpDamage 9 → 10、`Anchor` 格挡 10 → 12、`PowerCmd.Apply<T>` 单目标
`amount == 0` 提前返回、`StandardActMap.maxElites` 15 → 16）+ 一处钩子签名改动（`RunManager.OnEnded(bool)` →
`OnEnded(bool, bool)`）+ 一个新增模型（`SyntheticBash`，`Bash` 改类名）。每处改动必须在源树里恰好命中一次。

```bash
T=/Users/Aincrad/dev-proj/hack-sts2/output/server-bootstrap/linux-decompiled
S=<scratch>/version-update        # 本次：会话 scratchpad 下的 version-update/
python3 scripts/version_synthetic.py "$T" "$S/tree-v0.111.1-synthetic" --force          # 7 处改动，约 2 s
scripts/version_update.sh "$T" "$S/tree-v0.111.1-synthetic" --old-version 0.111.0 --new-version 0.111.1 \
    --out "$S/dry-run"                                                                    # dry-run
STS2SIM_G0_BUNDLES=/Users/Aincrad/dev-proj/hack-sts2/.claude/worktrees/sim-source-recreation-9392df/tmp/handoff/diff-bundles/bundles \
scripts/version_update.sh "$T" "$S/tree-v0.111.1-synthetic" --old-version 0.111.0 --new-version 0.111.1 \
    --out "$S/execute" --execute --check-skeletons                                        # execute
```

结果（2026-11-02，Mac M4 Pro，机器同时在跑 E3 农场，负载 10–50；代码即本提交）：

| 步 | dry-run（3 s） | execute（476 s，退出码 0） |
| --- | --- | --- |
| 2 差分 | content 4、kernel 3（`PowerCmd`、`StandardActMap` 改动；`RunManager` 只动签名），内核映射 unmapped 0；计划：全量测试、content soak（卡/遭遇/遗物）、run soak、G0、G3 | 同左（2 s） |
| 3 工作包 | 4 个：`CARD.SYNTHETIC_BASH` 新增（骨架）、`CARD.BASH` "DamageVar 8 -> 9"、`RELIC.ANCHOR` "BlockVar 10 -> 12"、`MONSTER.LEAF_SLIME_M` "DeadlyEnemies 9 -> 10"（A9+ 值） | 同左 + 骨架在 sim Core 内编译通过（0 诊断，3 s） |
| 4 钩子 | DRIFT 1：`patch:RunManager.OnEnded` signature_changed（文档 `SerializableRun OnEnded(bool isVictory)`，树上 `OnEnded(bool isVictory, bool isAbandoned)`）；其余 115 个目标 ok | 同左 |
| 8 构建 | 打印命令 | 0 警告 0 错误 |
| 9 测试 | 打印过滤串（93 个测试类 + 3 个 content soak + run soak；`PowerCmd` 牵动大半测试） | 1057/1057 通过，PENDING 0（451 s，含 `SelfConsistencyTests` 的 F2/F7） |
| 10 selftest | 打印命令 | 300/300 完成，0 崩溃，0 封顶，0 服务端错误 |
| 11 G0 | 无 bundle 记为 skipped | 4/4 bundle，69/69 决策一致 |
| 12 G3 | skipped（无 v2 bundle） | skipped |

两次都以清单收尾，剩余人工项：反编译指纹；移植 4 个工作包；修 `OnEnded` 钩子（mod + hook-map 新附录 + 重建
recorder）；inventory 重生成；`GameVersions.Default` → 0.111.1；导出 `knowledge/source/v0.111.1`；按计划跑全量
测试（或 `--full-tests`）；录 1–2 局新版本对局补 G0/G3；harness 搬迁。合成树上 sim 没有移植改动，所以测试与 G0
全绿只说明执行器本身走通，不说明 sim 已跟上 0.111.1——那正是工作包要做的事。

## 五步流水线

1. **反编译新版本**（带引用程序集）→ `output/.../<ver>` 树 + manifest
   指纹（版本、commit、sts2.dll SHA-256）。旧树保留，永不覆盖。
2. **双树 diff → 任务清单**（最大提速器；先 `scripts/kernel_map.py --tree <新树>` 重生成内核映射并处理
   unmapped，再 `scripts/version_delta.py`）：对"已移植文件集合"做新旧树
   diff——sim/specs/*.md 里每条规则都带反编译 `文件:行` 引用，已移植文件
   清单可机器提取。命中的文件 = 本次移植任务列表；未命中 = 免检。种子
   算法/存档 schema 类变更会在 `Saves.Migrations` 命中（v18→v19 即先例）。
3. **sim 对齐**：file-per-change 的 opus 批量代理只改命中文件；全测试绿。
4. **差分闸回归 = 迁移验收器**：旧版本语料按旧 seeding 继续重放（历史
   资产永不作废）；新版本攒 1–2 局录像（正常游玩即可）→ 新 seeding 路径
   重放全绿 = 迁移通过。
5. **harness 搬迁**（逐步清单见附录 A）：MCP 重建（`scripts/build_selection_mcp.sh`，
   按 `config/sts2mcp.lock.json` 构建）→ 规则证据重导（`export_sts2_rule_evidence.py`
   → `knowledge/source/<ver>/`）→ 冻结存档基线重切（make_unlocked_save +
   baseline manifest SHA-256）→ stub 策略 `run_bench` 冒烟。
   清单执行器 `scripts/version_update.sh` 已把第 2–4 步的可自动部分（delta、知识导出、构建、受影响测试 /
   全量测试、selftest、G0、G3）串起来，第 1、5 步与 inventory 重生成、注册表版本改动打印为人工步骤。

## 版本治理

- 成绩按游戏版本 pin，永不跨版本混排；`knowledge/source/` 与反编译树按
  版本并存。
- benchmark semver：游戏版本变更 ⇒ minor bump + 规则漂移说明（来自第 2
  步 diff 报告）。
- **完成定义**：新版本上 stub 基线跑通 + replay 认证通过 + 差分闸全绿。

## Gating old rules（旧版本规则门控，2026-11-14）

新版本迁移时**不得原地改写**模型：旧版本的录像、golden 和评测（`STS2_GAME_VERSION=0.111.0`）必须逐位复现迁移前的 sim。
v0.111.0 → v0.113.0 首波内容移植原地改了 102 个文件，旧规则 128 局评测只剩 53 局逐位一致；根因排名见
`scripts/analysis/drift_finder.py` 的输出。规则（完整版与示例：分支 `env/v0113-gates` 上的 `V0111GatesTests.cs` 与下列文件）：

1. **读哪个版本标志**：战斗代码 `cs.IsV0113`；局内代码 `rs.IsV0113` / `rs.GameVersion`；无状态处（`CanonicalVars`、静态辅助）
   `GameVersions.CurrentIsV0113`。注册表原型（`CardDef`、`MonsterDef` 等）的构造参数只构造一次，不能在构造函数里读版本。
2. **小差异 → 内联分支**：保留新常量，旁边加 `XxxV0111` 常量并引用旧反编译行号，按版本选择（`Speedster`、`PhantomBlades`、
   `Tunneler`、`DoorsOfLightAndDark.Light` 旧分支在前、`SpoilsMap` 保真注记）。内联分支不得给类型新增钩子 override。
3. **大改 / 原型数据改 / 钩子集合改 → 冻结副本**：`git show 06a2c25:<旧文件>` 放到 `Defs/V0111/<同名>.cs`，类名加 `V0111`，
   标 `[RulesUntil(GameVersions.V0111)]`。注册表（`Registries.cs`：`RulesUntilAttribute`、`FrozenCopies`）只在
   `GameVersions.Current` 落在区间内时让 `Get/TryGet/Create/TypeOf` 返回副本；`Current == Default` 时从不查副本，id、词表、
   pins、`AllIds` 不变；副本 id 必须对应一个现行模型。示例：`Cards/Defs/V0111/MementoMori.cs`、
   `Powers/Defs/V0111/PhantomBladesPower.cs`。陷阱：懒加载缓存只存现行模型、出口处 `Resolve`（卡池、卡目录、`CardInstance`
   构造已做；遗物 `RelicCatalog.CanonicalModels`、幕的遭遇缓存在第一个遗物 / 遭遇副本前要补）；`is Foo` / `GetPower<Foo>()`
   类型判断对副本不成立，先 grep。
4. **规范状态（state hash）**：写进 `WriteCanonical` 的东西都算行为——保真注记文本、AI 招式 id、序列化字段布局对旧规则保持原样；
   新内核字段只在 v0.113.0 下写。
5. **数据表**：生成表输出最新表 + 每个旧版本的差量（`gen_event_option_vars.py` 的 `OlderVersions`，消费方按
   `rs.GameVersion` 查）；卡池新增用 `CardPools.AddedInV0113` 过滤、删除要按原位置补回（顺序影响 RNG）；已移植模型的目录行
   仅作信息；词表只追加，不门控。
6. **测试**：每个门控模型配一个 `[RulesVersion("0.111.0")]` 旧期望测试，放在 v0.113.0 测试旁；被首波覆盖的旧测试从 06a2c25 恢复。
7. **确属移植 bug 修复**（旧反编译证明 v0.111.0 也应如此）则不门控，列出证据；对应种子与基线的差异须逐个解释。
8. **核对**：`scripts/analysis/eval_seed_diff.py`（逐种子一致 / 仅哈希 / 首个不同步）→ `scripts/analysis/drift_finder.py`
   （两套构建逐步重放基线动作，报首个不同步、在场内容与规范字节差；基线树需拷入调试用 `sim/Sts2Sim.Vec/DebugCanonical.cs`）
   → 两套 schema 的 `card_static` 在旧规则下逐行比对（模型每步都读）。

### Outcome of the v0.111.0 gating (2026-11-14, branch env/v0113-gates)

**How the old rules are kept.** The process rules version is one switch, `GameVersions.ProcessDefault`
(`sim/Sts2Sim.Core/Registry/Registries.cs`). It reads `STS2_GAME_VERSION` and, as a second accepted name, `STS2SIM_GAME_VERSION`
(the name the model/v0113-effects scripts use); a leading `v` is accepted, an unknown version or two different values fail
loudly. Unset means `GameVersions.Default` (v0.113.0). Inside a process, `GameVersions.Use(...)` and `RunConfig.GameVersion`
still override it (tests: `[RulesVersion("0.111.0")]`). Old content is selected in two ways, both keyed on the current version:
inline branches (`cs.IsV0113`, `rs.IsV0113`, `GameVersions.CurrentIsV0113`) and frozen 06a2c25 copies under `Defs/V0111/`
marked `[RulesUntil(GameVersions.V0111)]` (cards DOWSING, ENLIGHTENMENT, EXPECT_A_FIGHT, MEMENTO_MORI; enchantments SOWN,
SWIFT; powers DRAW_CARDS_NEXT_TURN_POWER, JUGGLING_POWER, PHANTOM_BLADES_POWER, SIC_EM_POWER). Every gated model has a
`[RulesVersion("0.111.0")]` test with the old expectation (`V0111GatesTests.cs`, `V0111GatesCardsTests.cs`,
`V0111RelicGatesTests.cs`, `V0111GatesGroupCTests.cs`). No in-place edit of the first wave turned out to be a port fix: every
one matched a real game change between the v0.111.0 and v0.113.0 decompiles, so all were gated.

**The gate (acceptance).** 128-game dev evaluation of `student-k20-u4440.pt` on old rules, compared per seed with the
pre-migration simulator (06a2c25): **128 of 128 identical** in actions, result, progress, floor, fights and final state hash
(mean progress 0.489506578125 on both). New rules: the same evaluation without the variable is identical per seed to the
evaluation at 8a47aa3 (128 of 128, mean progress 0.542365390625 on both). `RecordingParityTests` against the real v0.113.0
recordings passes with no DIFFERENT item. The SelfConsistency F2 seed-4 golden is back at its 06a2c25 pin
(`4:400:BE4777CCA5361B81`); no other golden was re-pinned for v0.113.0 content on the v0.111.0 path.

**Commands** (from the worktree; heavy commands through the memory guard):
```
# old rules: evaluation, then per-seed comparison with the 06a2c25 baseline run directory
STS2_GAME_VERSION=0.111.0 sim/tools/train/.venv/bin/sts2train eval --seedset silent-a10-dev-s128 --checkpoint CKPT \
  --out OUT_V111 --threads 5 --device cpu --loop-breaker off --macros all --policy greedy
python3 scripts/analysis/eval_seed_diff.py BASE_V111 OUT_V111            # must print identical 128
# new rules: the same without STS2_GAME_VERSION, compared with the run from the commit before the change
python3 scripts/analysis/eval_seed_diff.py BEFORE_V113 OUT_V113          # must print identical 128
# while seeds differ: first divergent step, decoded observation and content in play
python3 scripts/analysis/drift_finder.py --base-wt BASE_WT --new-wt NEW_WT --run-dir BASE_V111 --out DRIFT \
  --seeds $(python3 scripts/analysis/eval_seed_diff.py BASE_V111 OUT_V111 --list nonidentical)
# parity with the real v0.113.0 recordings (never committed)
STS2SIM_V0113_RECORDINGS=DIR dotnet sim/Sts2Sim.Tests/bin/Release/net9.0/Sts2Sim.Tests.dll RecordingParityTests
```

**Parity tool and the Fool guard.** The recordings are Fool runs, so their profile reveals `FOOL1_EPOCH`, which
`UnlockProfile.EnsureSupported` refuses on v0.113.0 rules. `RecordingParity.GenerateRunStart` therefore builds the proxy run
with the Fool locked and puts the recorded profile back for the Neow check only. Kaleidoscope, NeowsBones and Neow's
KALEIDOSCOPE case now count unlocked characters instead of character card pools (the game defines the pools as
`Characters.Select(c => c.CardPool)`, `Unlocks/UnlockState.cs:77`, so the two counts are always equal for every profile the
simulator accepts); that form also answers for a Fool-unlocked profile without the unported Fool pool.

**Known leftovers.** `sim/Sts2Sim.Core/Choice/PromptSites.g.cs` is stale (the generator would add the v0.113.0 event
WUPPY_IN_TROUBLE and move line numbers); it was already stale on env/v0113-next and was left as is so that the v0.113.0
behaviour stays bit-identical. Regenerate it in a separate, separately evaluated change.

## 已知陷阱（历史教训）

- **RNG 种子算法可整体更换**（v0.107.1 HashOld 相加 → v0.110+ XXH64）：
  `Saves.Migrations` 是第一检查点；sim 保留双实现按版本选择。
- 反编译 async/局部函数体可能缺失（Neow OnChosen 先例）：关键规则读不到
  时查 sts2.dll IL，禁止臆测补全。
- `build_selection_mcp.sh` 的默认 STS2MCP 源码路径曾按脚本所在仓库根的兄弟
  目录解析，worktree 里必须显式传 `STS2_MCP_SOURCE_REPO`。现由
  `scripts/mcp_build_env.sh` 经 `.git` → `commondir` 找到主检出旁的 STS2MCP，
  worktree 内无需再传（传了仍然优先）。
- 静态字段按进阶一次性初始化（CardRarityOdds 等）的进程内复用陷阱，迁移
  后重验。
- recorder 的 `context_model` 标签粘滞（PushModel 不出栈）：升级 recorder
  时考虑补 PopModel 钩子。

## 状态

- 2026-11-14（parity）：**首批真实 v0.113.0 录像核对**（Fool A0 通关 62HT28MSUWTR 7 段 + Fool A1 E7CN98EFUTH6 开局）。新工具
  `Sts2Sim.Diff parity <会话目录> [--report F] [--rules 0.113.0,0.111.0] [--predict]`（`sim/Sts2Sim.Diff/Run/RecordingParity.cs`）：
  用录像里复制的 `native/saves/*.save` 与 states/events/actions，按种子 + 存档 rng 计数核对选幕、各幕房间列表、遗物袋、up_front
  计数、三幕地图、Neow/Darv/Vakuu 选项、每个存档恢复进入的房间（战斗开局怪物/HP/能力/首意图、事件、宝箱、商店货架与价格、战后奖励）；
  未移植角色用 IRONCLAD 代理导入（丢弃未移植卡/遗物，角色药水纪元未解锁时同步锁住代理药水池，Fool 遗物袋按 FoolRelicPool 模拟）。
  结果：v0.113.0 规则全部 IDENTICAL（无 DIFFERENT），v0.111.0 规则下地图/房间/遗物袋全变（闸门有牙）。测试
  `RecordingParityTests` 读 `STS2SIM_V0113_RECORDINGS`，无录像时 SKIP。`Sts2Sim.Diff run` 现接受 schema 21 存档与 v0.113.0 `.run`，
  按记录版本选规则。
- 2026-11-14：**v0.111.0 → v0.113.0 迁移**（分支 `env/v0113`，记录 [version-migration-v0113-2026-11-14.md](version-migration-v0113-2026-11-14.md)）。
  新机制：`GameVersions.Current` / `GameVersions.Use(ver)`（AsyncLocal 作用域，规则默认值跟随它；注册表仍按 `Default`）；
  测试属性 `[RulesVersion("0.111.0")]` 让 v0.111.0 golden / 录像测试留在旧规则路径；Diff 工具按每个 bundle 的录制版本
  选规则（`BundleRunner.RulesVersionFor`）；RNG 流的搬家（洗牌、NonCombatGeneration、Transformations、事件自带 rng 抽稀有度
  等）一律按 run 的版本切换，纯规则/数值改动不切换、记入 taint 表 `sim/specs/inventory/version-deltas-v0113.json`；词表钉死
  （`scripts/vocab_pins.py` → `sim/Sts2Sim.Vec/VocabPins.g.cs`，旧 id 不动、新 id 追加），`sts2train` 把钉死词表的增长当
  widening（新行为 0）。教训：porter 把 RNG 流改动写成无条件改动会让旧录像在 G3 里提前分叉——集成时用 g3 二分
  （`scripts/g3_at_commit.sh <commit> <v2 bundles>`，每个提交本地 nice 构建 + 2 s 重放）逐个找回并加版本开关。
- 2026-11-02（波次 J）：`version_stubs.py`（工作包 + 可编译骨架）、`hook_drift.py`（录像钩子漂移）、
  `version_synthetic.py`（合成版本对）；`version_update.sh` 改为 dry-run 也跑分析三步、`--execute` 跑到 G0、结尾
  输出清单；Linux 容器门 `scripts/ci_linux.sh`（`docs/gates.md` "Linux CI"）。单元测试 53 个。
- 2026-11-02：内核映射 `sim/specs/kernel-map.json` + `scripts/kernel_map.py`（564 个内核文件全部判定：
  mapped 374、no_port 190）；`version_delta.py` 读映射并报告内核覆盖（变更内核文件有 sim 文件 45 → 95 / 134）；
  W0 清单补入 28 个漏判内容文件（27 `refactor_only`，`MusicBox` 为 `changed`）；单元测试 30 个
  （`test_version_delta.py` 21、`test_kernel_map.py` 9）；闸门脚本 `scripts/gates.sh`（`docs/gates.md`）。
- 2026-11-01：`scripts/version_delta.py` + `scripts/version_update.sh` 落地（19 个单元测试）；
  v0.107.1 → v0.111.0 演示见 `docs/version-delta-demo-2026-11-01.md`。
- 2026-10-31（a10 分支 `f713da2`，2026-11-02 合入）：第 5 步（评测 runner
  v0.107.1→v0.111.0）完成：锁文件驱动的 MCP 构建（沙盒 DLL `83fc6828…`）、
  `knowledge/source/v0.111.0` 的规则证据与 source 块、基线 v2 `c45ec7a9…` /
  v2-a10 `27c009af…`、bench 配置 v1.1；A0/A10 stub 冒烟、双实例并行与确定性
  检查通过。清单与实测笔记见附录。
- 2026-10-30：手册首版。

## 附录 A：harness 搬迁清单（第 5 步 / 执行器第 13 步）

来自 v0.107.1 → v0.111.0 的实测（a10 分支 `f713da2`，2026-10-31）。版本相关的东西只在三处：
`config/sts2mcp.lock.json`、`knowledge/source/<ver>/`、`config/bench/*.json`；
`sts2rec/tests/test_bench_runner.py::test_bench_configs_match_the_pinned_game_and_knowledge`
检查三者一致。

1. **触发**：`scripts/build_selection_mcp.sh` 因游戏版本或 sts2.dll sha256 与锁文件 `game` 段不符而拒绝
   构建——这就是信号。`STS2_MCP_ALLOW_UNPINNED_GAME=1` 再跑一次，拿到编译错误清单（只用于迁移）。
2. **MCP 补丁与锁文件**：编译漂移写成新补丁 `patches/sts2mcp-v<ver>-compat.patch`（参照
   `sts2mcp-v0111-compat.patch`：每处照抄引擎自己的新调用、保持输出 schema 不变），追加进锁文件
   `patches`（带 sha256）；更新 `game` 段（version、commit、各程序集目录 sts2.dll sha256、
   `knowledge_source`）。构建通过后把沙盒 DLL sha256 记入 `sandbox_build.dll_sha256`（构建可复现，换目录或
   换提交结果不变）。不要再往构建脚本里加内联替换。
3. **知识与规则证据**：表文件由执行器第 7 步的 `export_sts2_localization.py` 写入 `knowledge/source/<ver>/`
   （sim 的 RulesText 读它）。harness 另需 `export_sts2_knowledge.py --offline` 的 source 事实：它拒绝写入
   localisation 导出目录（`--overwrite-localization-export` 才放行），所以导出到草稿目录，再把
   `model_id`/`source` 按 `id` 并入表行、`mechanics.jsonl` 原样拷入、manifest 补 `sources`/`coverage`
   （做法见 `knowledge/README.md`）。然后 `export_sts2_rule_evidence.py --output knowledge/source/<ver>`
   写 `rule-evidence.json`；新版本须先列入它的 `REVIEWED_VERSIONS`（重读每个被引文件，含义变了就写
   覆盖）。反编译树需带引用程序集。
4. **冻结存档基线**：`STS2_HEADLESS_FRESH_PROFILE=1 scripts/headless_provision.sh` 建新池（新档，不读
   人类存档；默认模式会从人类存档复制设置并播种解锁）→ 启动一次让游戏写出 progress.save →
   `make_unlocked_save.py` → `baseline.py freeze` 冻结 v2 / v2-a10 到 `$STS2_BENCH_BASELINE_ROOT/<ver>/`
   （命令见 `docs/benchmark.md`）。新档 `unique_id` 随机，基线无法逐字节重做，**文件必须保留**。
5. **bench 配置**：`config/bench/*.json` minor bump、`game_version` / `game_commit`、新基线名与 sha256。
6. **验收**：stub `run_bench`（`--start-method eval`）+ `--determinism SEED --starts 2`；seed_evidence
   三源（game.log、current_run.save、MCP readback）一致，每步 `authority_verified`。

TODO：把 1–6 的可自动部分接进 `scripts/version_update.sh` 第 13 步。

## 附录 B：v0.111 harness 实测笔记

- 评测 API、seeded-embark、action-receipts 三个补丁原先只在私有 hack-sts2-cloud 仓库，本仓库脚本只打
  两个补丁；现已全部纳入 `patches/` 并由锁文件列出。补丁不在本仓库 = 迁移时找不到。
- 未打补丁的 upstream 在新版不编译（v0.111.0 删了 `StartRunLobby.MaxPlayers` 和
  `LoadRunLobby.ConnectedPlayerIds`）；`headless_provision.sh` 已不再构建它，`build_upstream_mcp.sh`
  只认它锁定的旧版本。
- macOS 工作进程存档在 `home/Library/Application Support`，不是 Linux 的 `home/.local/share`；基线还原、
  current_run.save、history 查找都按实例自动选路径。
- `run_bench` 必须把配置的 `game_version` 传给 `sts2_live start`，否则悄悄用 v0.107.1 的规则知识
  （`sts2_live` 的 `--game-version` 默认仍是 v0.107.1）。
- `make_unlocked_save.py` 依赖的源码标记会搬家（v0.111 的 epoch 列表移进 `EpochModel` 静态构造与
  `AgnosticUnlocks`，progress schema 21 → 24）：先跑不带 `--saves-dir` 的计数核对。
- 合成的 settings.save 要写 `language: eng`，否则工作进程跟随主机语言（中文系统会得到中文卡面文本）。
- .NET SDK 默认 SourceLink 把外层仓库 HEAD 写进 MCP DLL，sha256 随提交变化；构建已关闭
  （`EnableSourceLink=false` 等）并加 PathMap，可以固定 pin。
- Steam 当前在 public-beta 分支且 AutoUpdateBehavior=1（启动即更新）：大版本可能在任何一次启动后到来，
  锁文件的版本闸会第一时间拦下。

## 附录 C：v0.113 recorder / harness 实测笔记（2026-11-14）

- `hook_drift.py` 只看 Harmony 目标与字段名，看不到编译期断裂：v0.113.0 上它报 5 处漂移，而 recorder 实际还有
  两处编译错误（`MerchantRoom.GetLocalInventory` 移到 `RunManager.MerchantSynchronizer`，`GameMode.Custom`
  删除、改为 `Standard` + `IsCustomGame`）。recorder 必须对新 `sts2.dll` 实编译一次，再跑
  `scripts/RecorderContractCheck`（v0.113.0：PASS 54/26）。
- 商店购买改为同步：`MerchantEntry.OnTryPurchaseWrapper` 与卡牌移除的隐藏重载都没了，唯一执行入口
  `MerchantEntry.OnTryPurchaseUnsynchronized` 在每台机器上为每个玩家运行，recorder 按 `entry.Player` 过滤本地玩家；
  MCP 的购买改走 UI 自己的 `MerchantSynchronizer.PurchaseLocalEntry`（`patches/sts2mcp-v0113-compat.patch`）。
- 知识导出必须用带引用程序集的反编译树（`ilspycmd -p -r <data dir>`，得到 XML 文档注释与 async 正文）；
  规则真值树（无引用）不能用于 `rule-evidence.json`。树放 `artifacts/knowledge/decompiled-<sha8>`。
- `knowledge/source/<新版本>` 一落盘，`RulesText` 与 `gen_event_option_vars.py` 就读最新版本：
  `sim/Sts2Sim.Vec/EventOptionVars.g.cs` 立即过期（vec 测试 `test_generated_table_is_up_to_date` 失败），须与
  sim 移植一起再生成并核对编码器兼容。
- 锁文件改到新版本后 `test_bench_configs_match_the_pinned_game_and_knowledge` 在 bench 配置重切前必然失败
  （配置仍指向旧基线），这是附录 A 第 4–5 步的信号，不要改测试。
- v0.113.0 progress.save schema 仍为 24（无新迁移）；`make_unlocked_save.py` 计数：6 角色、717 卡、316 遗物、
  69 药水、62 事件、66 纪元、17 FTUE（v0.111.0：5/596/299/66/57/57/15）。

## 附录 D：unlock profile on v0.113.0（MODEL-01，2026-11-14）

结论：**真实游戏必须用"愚者（Fool）锁定、其余全部解锁"的存档**，才与模拟器一致。

- 游戏规则：v0.113.0 `ModelDb.AllCharacters`（`Models/ModelDb.cs:130-138`）变为 6 个角色，Fool 排最后；
  `UnlockState.Characters` / `CharacterCardPools`（`Unlocks/UnlockState.cs:31-58,79`）在 `FOOL1_EPOCH` 未揭示时去掉 Fool。
  依赖"全部角色 vs 已解锁角色"的规则点：Kaleidoscope 的 Neow 资格（`Models.Relics/Kaleidoscope.cs:120`，
  已解锁角色卡池数 == AllCharacters 数，v0.113.0 为 6）、Orobas 海玻璃角色抽取（`Models.Events/Orobas.cs:226`）、
  PrismaticGem（`:47`）、Splash（`:76`）、Kaleidoscope 奖励（`:56`）、ColorfulPhilosophers（`:110,117`）、
  TheLovers（`:46`）、BottledSong（`Models.Potions/BottledSong.cs:85`，sim 未移植）、Ocarina（Fool 遗物池，sim 未移植）。
  其余 `AllCharacters` 使用者（YummyCookie 图标、Dread 轮换、Blitz 商店、大厅随机角色、存档统计、Modifier）不影响标准单人模式。
- 模拟器：`UnlockProfile.All`（所有运行的默认值）= v0.111.0 的 57 个纪元 = "Fool 锁定、其余全部解锁"；
  `UnlockProfile.FoolUnlocked`（= `FOOL1_EPOCH` 已揭示）是显式开关，默认 false；`UnlockProfile.AllIncludingFool`
  = 游戏的 `UnlockState.all`（66 纪元）。Fool 的卡池 / 卡牌 / 遗物 / 药水 / 能力尚未移植，所以 v0.113.0 运行若
  `FoolUnlocked` 为真会在建局时抛 `NotSupportedException`（`RunLoop.CreateForNewRun`、`RunState.CreateForNewRun`、
  `RunImporter`）。v0.111.0 没有 Fool 纪元，忽略该开关，行为不变。
- 由此在 v0.113.0、Fool 锁定下：Neow **从不**提供 Kaleidoscope（5 != 6）；Orobas 海玻璃在 4 个其他角色中抽取；
  PrismaticGem 等只看到 5 个角色卡池。
- 其余 9 个改动的纪元文件只改 `EraPosition` / 时间线 UI（Darv、Defect1/2/5、Necrobinder2/4/7、Neow、Regent3、
  Relic2、Silent1）；新增纪元 BLITZ / DREAD 只开菜单模式，FOOL2..FOOL7 只控制 Fool 自己的卡池 / 遗物池 / 药水池。
  所以"除 Fool 外全部解锁"时，Silent 运行看到的卡牌、遗物、药水、事件、遭遇与模拟器假设一致（Boss 发现顺序
  `ActModel.ApplyDiscoveryOrderModifications` 两版相同）。
- **待办（考场）**：`scripts/bench/make_unlocked_save.py` 目前揭示全部纪元（v0.113.0：6 角色、66 纪元），即
  Fool 已解锁，与模拟器不一致。考场存档必须不揭示 `FOOL1_EPOCH`（建议 FOOL1..FOOL7 都不揭示），否则 Neow
  会提供 Kaleidoscope、Orobas / PrismaticGem 等会出现 Fool 内容。等 Fool 内容移植完成后，再把 `FOOL1_EPOCH`
  加回默认 profile（只需补内容 + 在 `CardPools` 表登记 FOOL 卡池；各使用点已经走 `CharactersFor(rs.IsV0113)` /
  `CharacterCardPoolsFor(rs.IsV0113)`）。
