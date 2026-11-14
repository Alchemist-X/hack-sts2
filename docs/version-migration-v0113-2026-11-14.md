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

## 4. 现有模型的兼容性

（见第 6 节数字）

## 5. 测试与闸门

（见第 6 节数字）

## 6. 结果

TBD

## 7. 留给用户的事

- 用 recorder 0.4.1 正常玩 1–2 局 v0.113.0（含一次商店购买、最好一次删牌），然后按 `docs/hook-map.md` v0.113.0 附录
  的“Runtime check”核对。这些录像也是新版本 G0/G3 闸门需要的数据：**在此之前新版本闸门是开着的**。
- 允许一段时间让 Mac 跑无头游戏：重切冻结存档基线、bench 配置换到 v0.113.0、stub run_bench 冒烟（harness MANIFEST）。
