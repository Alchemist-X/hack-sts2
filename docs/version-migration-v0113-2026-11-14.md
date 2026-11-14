# 环境迁移到游戏 v0.113.0（2026-11-14）

分支 `env/v0113`（未推送）。旧版本 v0.111.0（commit 06a2c25，学生模型训练所用代码），新版本 v0.113.0（游戏 commit
16ac0fe3，Steam build 26625880，2026-11-12 发布）。新版本反编译树 `output/decompiled/v0.113.0`（git-ignored），
差分目录（会话 scratchpad）`night/env/delta`：`report.md`、`manifest.json`、`packets/INDEX.md`。

## 1. 游戏这次改了什么（白话）

- **新角色 The Fool（愚者）**：一整套新卡池（约 90 张卡）、8 个遗物、3 瓶药水、约 30 个能力，以及射箭、旋律、塔罗牌
  等新机制。普通 Silent 跑图碰不到它（只经由万花筒 Kaleidoscope、Orobas、Colorful Philosophers 这类“别的角色的牌”
  入口才会出现）。
- **两个新游戏模式 Dread、Blitz**（含各 Boss 的 Dominion 能力）：标准 A10 不涉及。
- **新内容（普通跑图会遇到）**：5 个新事件（博物馆 Museum of Torture、战神祠 Shrine of the Warlord、温泉 Thermae
  Nonupeipe、显而易见的瀑布 Waterfall of Obvious Secrets、救 Wuppy），配套的 6 个事件遗物（浴袍、浴巾、强力之翼、
  黑曜石虎钳、拇指夹、折磨项圈）、4 张事件牌（强力武器、强力盾、脏匕首、神鸟）、无色牌“我的亮晶晶 My Shinies”、宠物
  Byrdine / Wuppy。
- **随机数与生成规则**：洗牌改为“先抽一个 64 位数再用新 RNG 洗”（所有洗牌顺序都变）；新增玩家随机流
  NonCombatGeneration（不少遗物改用它）；地图休息点从第 5 行起、精英从第 6 行起；商店改用 Shops 流并调整生成顺序；
  共享遗物袋只在多人刷新。
- **数值/规则改动**（节选）：幻影之刃、迅捷者、齐射、俯冲轰炸、记忆之死（变成 3 费随机目标 19 伤）、期待一战、专长、
  遗忘仪式、寻宝探测（4 个房间）、荆棘、缓冲、纠缠、仪式、跺脚、末日、杂耍等；斧头机器人 HP 固定、隧道虫/火箭/棱镜
  改招式名或效果、盗贼跳虫不偷任务牌；附魔 Sown/Swift/Glam 时机；多个事件的价格与选项（禅织 25 金 1 张、光暗之门
  改为选 1 张升级）；Ancient 事件从三个池抽选项；玩家回合内施加的负面效果不再跳过首跳。
- 删除：AmbergrisPower（规则搬到新的 EXTRA_TURN_POWER）。

数量（`version_delta.py`）：内容 286 改 / 194 增 / 1 删；内核 146 改 / 56 增 / 2 删；完全相同 2732 个文件。

## 2. 移植了什么

八个移植分支（p1–p8）+ harness 分支 + 两个二幕审计分支全部合入；集成时补齐跨批次遗留项。

| 范围 | 内容 |
| --- | --- |
| 版本开关 | `GameVersions.Default` = 0.113.0（`DefaultIsV0113` 同步）；新增 `GameVersions.Current` + `GameVersions.Use(ver)`（AsyncLocal 作用域）：v0.111.0 旧录像、旧 golden 在自己的规则路径上跑；`RunConfig.GameVersion` 默认取 Current |
| 内核（随版本切换） | 洗牌重播种、NonCombatGeneration 流、地图生成、遗物袋、商店、PowerCmd 负面效果跳跳、CardCmd Sly/Exhaust、存档 schema 21、额外回合“早”判定 + 只通知来源（PAELS_EYE）、事件列表（GLORY、UNDERDOCKS、共享 MUSEUM_OF_TORTURE） |
| 卡 | 16 处规则改动 + 12 张新卡（p2）+ 9 张塔罗 token（p6）；目录与卡池按游戏顺序登记（无色 +1、事件 +4、状态 +1、token +25）；MEMENTO_MORI 目录行 |
| 遗物/能力/药水 | p3/p5/p7 的规则改动；新：EXTRA_TURN_POWER、6 个事件遗物、BYRDINE、BIZARRE_LAMP、FERTILIZER、EXERCISE_MAT、GOD_BYRD_POWER 等；集成补：ALCHEMICAL_COFFER、DELICATE_FROND、PHIAL_HOLSTER、DISTINGUISHED_CAPE、NEOWS_BONES、ENTROPIC_BREW 改用 NonCombatGeneration（按版本） |
| 怪物/事件/附魔 | p4/p8 全部；5 个新事件、2 个宠物怪物；Ancient 三池选项 |
| 生成表 | `EventOptionVars.g.cs`（knowledge v0.113.0）、`PromptSites.g.cs`、库存 raw manifests（`extract_models.py` 对新树） |
| harness | recorder 0.4.1（已安装，未在游戏里跑过）、knowledge/source/v0.113.0、MCP 兼容补丁与锁文件 |

逐项清单：各分支报告与 `sim/specs/content/v0113-batch3*.md`、`sim/specs/inventory/version-deltas-v0113.json`。

## 3. 没移植的（及原因）

- **Fool 角色本身**（卡池、约 87 张卡、8 遗物、3 药水、约 30 能力、射箭/旋律/塔罗机制、THE_SHOT 等）：普通 Silent
  跑图只能从“别的角色的牌”入口碰到；这些入口在模拟器里只看 5 个角色（偏差，已记录）。
- **Dread / Blitz 模式**：非标准 A10。
- **EVOLVE / RESTORE 休息点选项、WUPPY / STORYTELLER 遗物**：依赖宠物内核；对应事件在缺遗物时记 `ApproximatedRule`。
- **HitCountVar / CalculatedHitCountVar 改名**（13 张卡）：只影响显示；改名会改动 card_vars 词表。
- **AfterDeath(source)、LoseMaxHp(source)、OMNISLICE 的伤害钩子类型、SOVEREIGN_BLADE 变形钩子**：内核签名变更，
  Standard 内容不读 source。
- **RelicModel.IsAllowed 重构**：p1 核对 notAllowedLateInAct3 与旧逐遗物覆盖是同一 17 个遗物、同样楼层，Standard 无差别。
- 战斗内核逐行审计未做完（CardPileCmd、CardSelectCmd、AttackCommand 等）：读过的改动都是 Fool/Wuppy/多人/UI。
- 库存的派生分类（`classify/run_all.py`）：新内核命令 `Cmd.TryWait` 等没有记录，脚本停在 `kernel/annotate_cmds.py`；
  需要逐个补记录。

## 4. 现有模型的兼容性（HARD RULE 4）

- **词表钉死**：`scripts/vocab_pins.py` 从学生模型所用库（encoder `3b73317739c650bd`，commit 06a2c25）的 schema dump
  （`sim/specs/vocab/schema-3b73317739c650bd.vocab.json`）生成 `sim/Sts2Sim.Vec/VocabPins.g.cs`：每个词表 =
  `""`、`"?"`、v0.111.0 原列表（原顺序，含已不在注册表里的 id，例如 AMBERGRIS_POWER），再接 v0.113.0 新增 id（按字母序，
  包括还没移植的 Fool 内容，以后移植时 id 不再移动）。测试 `VecTests.Test_Vec_VocabListsKeepTheV0111IdsAndAppendNewOnes`
  逐个核对前缀、并要求没有未钉住的活 id。schema 新增 `vocab_pins` 段声明前缀大小。
- **sts2train**：`features._vocab_widening` 把“钉死前缀 + 追加”的词表增长当 widening（和枚举 widening 一样：旧行保留，新行 0），
  卡牌计数 buffer（2 × 卡牌词表）随之变宽；`model.VOCAB_EMBEDDINGS` 列出受影响的表（card/relic/potion/power/monster/
  encounter/event/orb/enchantment/affliction/act/character/var 与 item_emb）。
- **学生 checkpoint 实测**（服务器上 `sts2train eval` 的加载日志）：`check_spec_compat` 接受，模型输入除 widening 外完全相同：
  RewardType 7 → 8（+UpgradeCard），cards 598 → 719（+121），characters 7 → 8（+FOOL），events 68 → 73，monsters 113 → 115，
  potions 66 → 69，powers 245 → 286，relics 299 → 316；card_vars 133 不变，其余枚举不变。教师 checkpoint 也是同一 encoder。
- **含义变化**：旧 id 的含义只在规则改动处变化（例：MEMENTO_MORI 变成 3 费随机目标 19 伤，PHANTOM_BLADES、SPEEDSTER、SALVO
  数值变化）——模型看到的是同一个 id、新的规则；新 id 的嵌入是 0 向量（模型把它们当作“没见过的东西”）。AMBERGRIS_POWER 保留
  id，但游戏里不再出现（改成 EXTRA_TURN_POWER，新 id）。`event_option_values`（非模型输入）里 DOORS_OF_LIGHT_AND_DARK 的
  LIGHT 选项不再有 Cards 数值。

## 5. 测试与闸门

| 项 | 结果 |
| --- | --- |
| 构建（服务器，Release） | 0 警告 0 错误（每次运行） |
| C# 全量（除 RunLoopTests，见下） | 见第 6 节 |
| RunLoopTests | 15/15 通过；`FullRunsReachTheArchitect` 3850 s（06a2c25 同机 1263 s）：种子 9 的 100 万血随机走在 THE_LOST_AND_FORGOTTEN 里僵持（第 1961 回合、抽牌堆 5000 张），测试本身的病态，非规则错误 |
| Python（train / vec / eval） | 见第 6 节 |
| selftest 300 局（`Sts2Sim.Server --selftest 300 --content ported_only`） | 300 完成，0 崩溃，0 封顶，0 服务端错误（62.7 s） |
| scripts 单元测试 / kernel_map --check / prompt sites / event option vars | 53 OK / 0 unmapped / 最新 / 最新 |
| G0（v0.107.1 P0 4 个 bundle） | 4/4 一致，69/69 决策 |
| G3（11 个 v0.110.1/v0.111.0 整局，按录制版本的 v0.111.0 规则路径） | 06a2c25：楼层 [0,2,5,5,7,11,11,17,22,27,29]；迁移后：[0,2,3,5,5,7,7,11,11,17,22]。两局提前分叉，都是 v0.113.0 的内容改动（taint）：NBNDT3 在 WATERLOGGED_SCRIPTORIUM（海绵价格），GM28 在未知房间（DOWSING 改了未知房间的随机集合） |
| v2 战斗段（同一批 bundle） | 06a2c25：20 一致 / 4 硬分叉；迁移后 19 / 5：新增 PLRUV s65，TUNNELER 的 From Below 23 → 24（v0.113.0 数值改动，taint） |
| 新版本闸门（v0.113.0 录像） | **开着**：还没有 v0.113.0 录像 |

G0/G3 的 bundle 只在本机（`sim-source-recreation` worktree 的 tmp/），所以在本机 nice 跑；为找出提前分叉的原因又用
`scripts/g3_at_commit.sh` 对合并点做了二分（每次本地构建约 6 s + 重放 2 s），查出 porter 把好几处 **RNG 流的搬家**写成了无条件
改动（NEW_LEAF/ASTROLABE/PANDORAS_BOX/WING_CHARM、ENTROPY/STAMPEDE、BEAT_DOWN/CATASTROPHE/UPROAR、THIEVING_HOPPER、事件抽遗物稀有度、
v0.113 新卡进卡池），现在都按 run 的版本切换（v0.111.0 规则下卡池也不含 v0.113.0 新卡）；修完后 11 局里 9 局与 06a2c25 完全相同，剩下 2 局的提前分叉只来自 taint 表里的内容改动。

## 6. 结果

### 模型分数（学生 19.7M，greedy，loop breaker off，macros rest,shop,prompt，cpu）

| | v0.111.0 环境（06a2c25，已有基线） | v0.113.0 环境（本分支） |
| --- | --- | --- |
| dev-128（silent-a10-dev-v1）progress | **0.4895** [0.458, 0.521] | **0.5405** [0.506, 0.575] |
| 胜率 | 0 / 128 | 0 / 128 |
| 到达第 2 幕 / 第 3 幕 | 93 / 10 | 97 / 19 |
| 平均楼层 | 25.4 | 27.9 |
| 崩溃 / 非法动作 / 卡死 / 封顶 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| 墙钟 | 24 min（3 线程） | 34 min（2 线程） |

- 128 局全部换了轨迹（洗牌、地图、商店的随机数都变了，没有一局逐步相同）；按进度比：62 局变好，51 局变差，15 局进度相同。
  逐种子配对差 +0.051（标准误 0.021）。
- 判断：这是规则变化，不是故障。没有崩溃、非法动作、卡死、封顶，结果里 error 为 0；分数整体上移且第 3 幕到达数翻倍，
  与 v0.113.0 地图生成（休息点从第 5 行起、精英从第 6 行起）、Silent 牌加强（幻影之刃、迅捷者、齐射、记忆之死）等改动方向一致。
  这些原因没有逐一隔离验证。
- 评测运行：服务器 `night-int-eval1`（提交 b0e245b，2 线程）与 `night-int-eval2`（提交 5de235f，4 线程，46 min）：128 局逐局相同
  （进度、步数、楼层），0.5405；报告 `/data/raven/hack-sts2/testbox/night-int-eval2/tmp/eval/dev-v0113-final/report.json`；基线
  `diag-whatif-dev-base/tmp/whatif/dev-base`。

### 测试

全部在服务器 raven 的测试容器里跑（`scripts/test_remote.sh` / 会话的 `diag_remote.sh`）。

| 套件 | 提交 | 结果 |
| --- | --- | --- |
| `dotnet build sim/Sts2Sim.sln -c Release` | 每次运行 | 0 警告 0 错误 |
| C# 全量（`Sts2Sim.Tests`，除 RunLoopTests） | e52da2f | 1247 / 1248；唯一失败 `VecTests.Test_Vec_CardStaticTable`（新钉住的 Fool 卡在 v0.113.0 知识表里有构造参数、模拟器里是 0 行）在 5de235f 修正，`VecTests.Test_Vec_*` 8/8 复跑通过 |
| RunLoopTests | 04584b9 | 15 / 15（之后的提交只改 v0.111.0 路径与测试） |
| pytest train | e52da2f | 381 passed |
| pytest vec | e52da2f | 132 passed |
| pytest eval | e52da2f | 84 passed |
| scripts 单元测试（version_delta、kernel_map、version_stubs、hook_drift） | 5de235f | 53 OK |
| inventory 单元测试 | 5de235f | 43 OK |

测试改动的原则：v0.113.0 真改了规则的测试按新树更新并写明出处（卡池大小、Rocket 招式名、MEMENTO_MORI、遗物池 151、
catalog 数量、预设参数量、schema 字节数等）；钉的是 v0.111.0 随机数/录像的 golden（EndToEnd、Loop、Rng、Map、RecordedXxh64、
ReplayRuns、RunOracle、Diff/DiffV2、SelfConsistency F2 等）加 `[RulesVersion("0.111.0")]`，继续检查 v0.111.0 路径（v0.113.0
路径由 V0113KernelTests 与 Content_v0113 系列覆盖）。SelfConsistency F2 的种子 4 是唯一重钉的旧 golden：它在 v0.111.0 路径上
碰到 v0.113.0 改过的卡（二分到 p2 合并）。SelfConsistency 的闭包检查新增一条例外：无序多选提示里“非规范顺序”的选择合法但不在
列表里（设计如此，v0.113.0 的随机走第一次走到 MORPHIC_GROVE 的 2 张变形）。没有删除任何测试。

## 7. 留给用户的事

- 新版本闸门是开着的：没有 v0.113.0 的录像，就证明不了洗牌、地图、商店、新事件在模拟器里和真游戏一致（各 porter 只对照了
  反编译源码）。
- 用 recorder 0.4.1 正常玩 1–2 局 v0.113.0（含一次商店购买、最好一次删牌），然后按 `docs/hook-map.md` v0.113.0 附录
  的“Runtime check”核对。这些录像也是新版本 G0/G3 闸门需要的数据：**在此之前新版本闸门是开着的**。
- 允许一段时间让 Mac 跑无头游戏：重切冻结存档基线、bench 配置换到 v0.113.0、stub run_bench 冒烟（harness MANIFEST）。
