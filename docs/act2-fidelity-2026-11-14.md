# 第二幕核对（更新后的环境，v0.113.0），2026-11-14

问题：更新到 v0.113.0 的模拟器，在第二幕（模型输得最多的地方）和真游戏对得上吗？

代码：分支 `fid/act2-v0113`（基于 env/v0113 @ f3b8d41，6 个提交，到 f57a4e0），已合入 `env/v0113-gates-act2`
（= env/v0113-gates @ 1e3f733 + 本分支，第 10 节），未推送。合并后两个分支都改过的 8 个模型一律用 env/v0113-gates 的
版本开关（统一模式，见 `docs/version-migration-playbook.md` “Gating old rules”），本分支自己的开关全部去掉；合并后的
G3、单场对照数字与本分支完全相同（第 10 节）。

## 结论

- **逐决策的第二幕对照仍只有 v0.111.0 录像**：这批 G3 / v2 录像全部是 v0.110.1 / v0.111.0 的人类局（没有一局是 A10
  静默），所以第二幕打斗的逐决策对照只能在 v0.111.0 规则路径上做。v0.113.0 另有两局真机录像（第 11 节）：模拟器在
  所有与角色无关的项目上和真机完全相同，包括第二、三幕地图、房间列表、Darv / Vakuu 选项和 22 场战斗的开局（含第二幕
  Boss Kaiser Crab、精英 Entomancer）；开局之后的战斗过程和 A10 路径在 v0.113.0 上仍未经真机验证。
- **在 v0.111.0 录像上，第二幕对上的打斗从 4 场增加到 24 场**：G3 整局重放（从种子开始逐步对照）现在走到 23 场第二幕战斗，
  其中 21 场全程一致（含精英 Decimillipede ×3、Entomancer ×2，Boss Kaiser Crab ×1；对照 391 个决策，390 个一致），
  另 2 场在决策 0 就不同，原因都在这场战斗之前（牌组已不同 / 前一个事件未移植）；分段开头起局的单场对照另有 3 场一致；
  第三幕小怪 1 场一致。没有发现第二幕的规则错误（第 4 节）。
- **Decimillipede 第 28 层的老分叉（手牌费用 真机 0 / 模拟器 1）查清了：不是 MUMMIFIED_HAND，也不是移植错误。**
  是录像的“选牌身份”缺口：Dagger Throw 的弃牌时手里有两张 DEFEND_SILENT（一张被木乃伊之手变成 0 费），人弃的是 1 费
  那张，录像只记了牌名，导出器取了第一张（0 费那张）。对照器现在按下一步手牌的费用认出是哪一张，这场打斗 28/28 一致。
- **静态复读（新树逐项对模拟器）**：6 个蜂巢杀手 + 4 个第三幕 Boss，在 A10 标准模式下**没有发现差异**。v0.111.0→v0.113.0
  的改动里，真正影响 A10 的只有 Infested Prism（第二招换成第二次 Jab；Pulsate 改成攻击 + 1 层易伤 + 生命火花，不再加格挡）、
  Aeonglass（枯萎放进弃牌堆的随机位置）、Rocket（招式改名，数值不变）；它们在模拟器里都已按新树实现。其余全是 Dread 模式、
  界面或函数签名。
- 顺带发现了 8 个模型上的“v0.113.0 改动被无条件套在旧录像上”（taint），以及 3 个录像对照缺口。这 8 个模型
  env/v0113-gates 也都按版本切换了（实现更完整，例如 Tunneler 的招式 id、Orobas 的角色列表），合并时保留后者；
  对照缺口的修复保留本分支的。**v0.113.0 路径的规则没有任何改动**（第 3、10 节）。

## 1. 数据：有哪些录像，在哪

- G3 / v2 的 bundle（人类录像导出的派生文件）：`sim-source-recreation-9392df/tmp/diff-v2/`，19 个整局 bundle：
  8 局 Necrobinder v0.110.1（A9/A10）、2 局 Ironclad v0.111.0（A10 custom，其中 1 局是旧前缀种子）、9 局 Silent v0.111.0
  （A4–A8）。另有 `train-fidelity/tmp/fid/hbundles-x56`（同一批人类局的新版导出）和 `bundles-x56`（E3 农场 39 局，
  只有 2 场第二幕战斗）。
- 这些 bundle 是人类录像的派生数据，按惯例**只在本机**，没有上传服务器；G3 重放很轻（一次约 2 s），在本机
  `nice -n 19` 跑。构建与 C# 测试在服务器上跑（第 6 节）。
- 没有 v0.113.0 录像（新版本闸门仍然开着）。

## 2. 盘点：第二、三幕的战斗、决策数和为什么被跳过

“fights” 是 bundle 里的战斗段（含读档重打的次数），“decisions” 是录下的决策数，“runs” 是不同种子数。
跳过原因是导出器给的（同一段可有多个原因）。

| 幕 | 遭遇 | 战斗段 | 决策 | 局 | 版本 | 主要跳过原因 |
|---|---|---:|---:|---:|---|---|
| 2 | BOWLBUGS_NORMAL | 6 | 129 | 4 | v0.110.1 ×1, v0.111.0 ×5 | anchor_missing 4, card_upgrade_not_ported 4 |
| 2 | BOWLBUGS_WEAK | 9 | 121 | 7 | v0.110.1 ×4, v0.111.0 ×5 | anchor_missing 6, mcr 解码缺失 3 |
| 2 | CHOMPERS_NORMAL | 5 | 135 | 4 | v0.110.1 ×3, v0.111.0 ×2 | mcr 解码缺失 4, pre_state 未稳定 3 |
| 2 | **DECIMILLIPEDE_ELITE** | 14 | 227 | 7 | v0.111.0 ×14 | anchor_missing 12, recorder_gap 6 |
| 2 | **ENTOMANCER_ELITE** | 7 | 139 | 4 | v0.111.0 ×7 | anchor_missing 6, pre_state 未稳定 4 |
| 2 | EXOSKELETONS_NORMAL | 8 | 120 | 4 | v0.110.1 ×3, v0.111.0 ×5 | anchor_missing 6, recorder_gap 3 |
| 2 | EXOSKELETONS_WEAK | 10 | 140 | 7 | v0.110.1 ×2, v0.111.0 ×8 | anchor_missing 7 |
| 2 | HUNTER_KILLER_NORMAL | 2 | 93 | 1 | v0.111.0 ×2 | card_upgrade_not_ported 2 |
| 2 | **INFESTED_PRISMS_ELITE** | 11 | 233 | 5 | v0.110.1 ×9, v0.111.0 ×2 | anchor_missing 7, mcr 解码缺失 4 |
| 2 | **KAISER_CRAB_BOSS** | 13 | 652 | 4 | v0.111.0 ×13 | recorder_gap 23, anchor_missing 12 |
| 2 | **KNOWLEDGE_DEMON_BOSS** | 4 | 151 | 2 | v0.110.1 ×3, v0.111.0 ×1 | recorder_gap 3, pre_state 未稳定 3 |
| 2 | LOUSE_PROGENITOR_NORMAL | 2 | 58 | 2 | v0.111.0 ×2 | anchor_missing 2 |
| 2 | MYSTERIOUS_KNIGHT_EVENT_ENCOUNTER | 2 | 7 | 1 | v0.111.0 ×2 | unsupported_action:event_option 2 |
| 2 | MYTES_NORMAL | 6 | 127 | 5 | v0.110.1 ×1, v0.111.0 ×5 | anchor_missing 4, card_upgrade_not_ported 4 |
| 2 | OVICOPTER_NORMAL | 12 | 215 | 5 | v0.110.1 ×7, v0.111.0 ×5 | anchor_missing 10 |
| 2 | SLUMBERING_BEETLE_NORMAL | 4 | 117 | 2 | v0.110.1 ×2, v0.111.0 ×2 | anchor_missing 2, mcr 解码缺失 2 |
| 2 | SPINY_TOAD_NORMAL | 2 | 39 | 2 | v0.111.0 ×2 | recorder_gap 2, anchor_missing 2 |
| 2 | **THE_INSATIABLE_BOSS** | 3 | 100 | 2 | v0.111.0 ×3 | anchor_missing 2 |
| 2 | THE_OBSCURA_NORMAL | 9 | 203 | 6 | v0.110.1 ×2, v0.111.0 ×7 | anchor_missing 6, pre_state 未稳定 5 |
| 2 | THIEVING_HOPPER_WEAK | 7 | 182 | 4 | v0.111.0 ×7 | anchor_missing 5, recorder_gap 3 |
| 2 | TUNNELER_WEAK | 4 | 93 | 4 | v0.110.1 ×1, v0.111.0 ×3 | mcr 解码缺失 3 |
| 3 | **AEONGLASS_BOSS** | 2 | 93 | 2 | v0.111.0 ×2 | pre_state 未稳定 6, recorder_gap 3 |
| 3 | **QUEEN_BOSS**（含 Torch Head Amalgam） | 9 | 208 | 4 | v0.110.1 ×6, v0.111.0 ×3 | recorder_gap 9, deck_upgrade_mismatch 8 |
| 3 | **TEST_SUBJECT_BOSS** | 7 | 206 | 3 | v0.111.0 ×7 | recorder_gap 8, anchor_missing 4 |
| 3 | SOUL_NEXUS_ELITE | 8 | 173 | 3 | v0.111.0 ×8 | anchor_missing 8 |
| 3 | MECHA_KNIGHT_ELITE | 3 | 56 | 2 | v0.111.0 ×3 | deck_upgrade_mismatch 3 |
| 3 | KNIGHTS_ELITE | 9 | 189 | 5 | v0.111.0 ×9 | content_not_ported:FLAIL_KNIGHT 9 |
| 3 | 其余第三幕小怪（Axebots, Devoted Sculptor, Fabricator, Globe Head, Owl Magistrate, Scrolls of Biting ×2, The Lost and Forgotten, Turret Operator） | 48 | 821 | – | v0.110.1 / v0.111.0 | anchor_missing, deck_upgrade_mismatch |

为什么几乎全被跳过：单场战斗对照（`Sts2Sim.Diff --v2`）需要一个能精确起局的锚点（存档）。这批录像只有每个录像分段
开头的 `replay.mcr`（`mcr_initial`），没有 E3 录像器的房间存档（room_entry / combat_exit），所以绝大多数战斗是
`anchor_missing`。能精确起局的只剩两条路：(1) 战斗正好在一个分段的开头（mcr 起局，第二幕共 5 场）；(2) G3 从种子重放
整局，前面每一层都一致才能走到这场战斗（起局状态因此是精确的）。第 (2) 条是主要途径，所以“让第二幕战斗进闸门”
＝ 让旧录像的整局重放少在第一幕卡住。

## 3. 让第二幕进闸门：改了什么，效果

在 v0.113.0 迁移后（env/v0113 @ f3b8d41），G3 每局一致的楼层是 [0,2,3,5,5,7,7,11,11,17,22]，比训练所用代码 06a2c25 的
[0,2,5,5,7,11,11,17,22,27,29] 还短：几处 v0.113.0 的规则改动没按版本切换，旧录像在第一幕就分叉了。逐个分叉往下查：

| 分叉（录像、楼层、第一个不同字段） | 原因 | 处理（规则项：合并后由 env/v0113-gates 的开关承担，见第 10 节） |
|---|---|---|
| GM28 f8 未知房间：真机进战斗，模拟器进事件 | DOWSING（DOWSING_ROD 的任务牌）v0.113.0 新增“第 3 个未知房间起不再出怪”、任务 5→4 房间 | 按规则版本切换（v0.111.0：5 房间、无此限制，`Models.Cards/Dowsing.cs:59,96,121`） |
| NBNDT3 f4 WATERLOGGED_SCRIPTORIUM：gold 111 vs 90 | 海绵价格 99→120 | 按版本：v0.111.0 = 99 |
| NBNDT3 f6：hand[0].cost 0 vs 1（3 张 Backflip） | v0.113.0 Nightmare 复制前做 `EndOfTurnCleanup()`（`NightmarePower.cs:170`），v0.111.0 没有，复制品保留本回合费用 | 按版本 |
| PLRUV f20 Tunneler：intent 23 vs 24 | From Below 23/26 → 24/28 | 按版本 |
| P2UZ f9：PHANTOM_BLADES_POWER 9 vs 8 | 幻影之刃 9→8 | 按版本 |
| EC03 f15：SPEEDSTER_POWER 2 vs 3 | 迅捷者 2→3 | 按版本 |
| （预防）OROBAS 选项、AEONGLASS 枯萎位置 | v0.113.0 三池选项 / 随机位置（多一次洗牌 RNG） | 按版本（旧录像未走到，属预防） |
| GM28 f28 Decimillipede：hand[0].cost 0 vs 1 | 录像选牌身份缺口（见第 4 节） | 对照器：手牌多选的同名副本按下一步手牌的**费用**认（`V2Runner.ResolveHandCopies`） |
| NBNDT3 f30 / DSB f23 / P2UZ f6 / G0G2 f6 商店：gold 差正好一个删牌价 | 录像在删牌**完成付款后**才记 shop_remove 动作（钩子 `MerchantCardRemovalEntry.OnTryPurchaseWrapper`，committed），它的 pre_state 已扣款、删牌位已用 | 对照器：只差“金币 = 价格 + 删牌位已用”时视为快照时序缺口，改在随后的选牌一步对照 |
| EC03 / PLRUV f12 篝火：真机 select、模拟器 rest_site | 人点开锻造又退出（SmithRestSiteOption 可取消，`SmithRestSiteOption.cs:259-266`），录像仍记了一个空的选牌 | 对照器：休息处“跳过且没选”的选牌是空操作 |
| PLRUV f18 OROBAS：真机多一个遗物 GLASS_EYE | 选项后存档退出再读档；读档后的那次只剩“继续”。对照器按“重打”把第一次（含选择）丢了 | 对照器：读档后的事件若从“继续”开始，保留之前那次 |

效果（本机，同一批 11 局 v0.110.1/v0.111.0 bundle，各局按录制版本的 v0.111.0 规则路径）：

| | G3 每局一致楼层（排序） | 对照的决策 | 第二幕战斗一致 |
|---|---|---|---|
| 06a2c25（模型训练代码） | [0,2,5,5,7,11,11,17,22,27,29] | 1688 / 1682 一致 | –（未逐场统计） |
| env/v0113 @ f3b8d41 | [0,2,3,5,5,7,7,11,11,17,22] | – | 4（G3 2 + mcr 2） |
| fid/act2-v0113 @ f57a4e0 | **[0,2,7,13,13,15,17,18,29,29,35]** | 2079 对照 / 2076 一致（3 个是各局第一个分叉） | **24（G3 21 / 23 + mcr 3 / 5）** |

v2 单场对照（mcr 起局）：f3b8d41 19 一致 / 5 硬分叉 → 现在 20 / 4（PLRUV 的 Tunneler 恢复一致）。

## 4. 第二幕逐遭遇结果

“G3” = 整局重放走到的战斗；“mcr” = 分段开头起局的单场对照。决策数是“一致 / 对照”（录下但状态不可观测的决策不计入）。

| 遭遇 | G3：场次，决策一致/对照，结局一致 | 哪几场（局、楼层、进阶） | mcr 起局 |
|---|---|---|---|
| THIEVING_HOPPER_WEAK | 2，45/45，2/2 | NBNDT3 f19 A4；GM28 f19 A6 | – |
| BOWLBUGS_WEAK | 2，16/16，2/2 | NBNDT3 f20；DSB f21 A4 | – |
| BOWLBUGS_NORMAL | 1，20/20，1/1 | NBNDT3 f23 | – |
| EXOSKELETONS_WEAK | 3，18/19，2/3 | DSB f19；GM28 f20 一致；**PLRUV f19 A8 分叉** | – |
| OVICOPTER_NORMAL | 1，44/44，1/1 | NBNDT3 f21 | – |
| THE_OBSCURA_NORMAL | 2，36/36，2/2 | NBNDT3 f22；DSB f30 | – |
| CHOMPERS_NORMAL | 1，25/25，1/1 | GM28 f21 | PLRUV f29 一致 35/35；GM28 f21 分叉 |
| SPINY_TOAD_NORMAL | 2，38/38，2/2 | GM28 f23；DSB f28 | – |
| MYTES_NORMAL | 2，33/33，2/2 | DSB f22；GM28 f25 | GM28 f25 分叉 |
| TUNNELER_WEAK | 0 | – | PLRUV f20 一致 22/22 |
| SLUMBERING_BEETLE_NORMAL | 0 | – | PLRUV f30 一致 41/41 |
| **DECIMILLIPEDE_ELITE** | **3，57/57，3/3** | NBNDT3 f24 A4；DSB f24 A4；GM28 f28 A6 | – |
| **ENTOMANCER_ELITE** | **2，37/37，2/2** | NBNDT3 f28；DSB f31 | – |
| **KAISER_CRAB_BOSS** | **1，21/21，1/1** | DSB f33 A4 | – |
| MYSTERIOUS_KNIGHT（事件战斗） | 0（前面的事件 THE_LANTERN_KEY 未移植） | GM28 f30 | – |
| INFESTED_PRISMS、KNOWLEDGE_DEMON、THE_INSATIABLE、HUNTER_KILLER、LOUSE_PROGENITOR、EXOSKELETONS_NORMAL | 0（没有一局走到） | – | – |
| 第三幕：TURRET_OPERATOR_WEAK | 1，18/18，1/1 | DSB f35 | – |
| 第三幕其余（含 Queen、Test Subject、Aeonglass、Soul Nexus、Mecha Knight） | 0 | – | – |

所有分叉及第一个不同字段：

- **PLRUV f19 EXOSKELETONS_WEAK，决策 0，`player.hand[3].id` 真机 SERPENT_FORM / 模拟器 SKEWER**。不是这场战斗的规则：
  牌组已经不同（真机有 SERPENT_FORM、2×HAND_TRICK，模拟器是 SKEWER、多一张 BUBBLE_BUBBLE 和 SUCKER_PUNCH），来自 f18
  OROBAS 的 GLASS_EYE 给的 5 次卡牌奖励。录像只记了选第几张（`card_id: null`），没记提供了哪些牌，所以无法确认是提供的牌
  不同还是别的原因。**未查清**（按 OROBAS 选项按版本切换后不变）。
- GM28 f21 CHOMPERS（mcr 起局），决策 0，`player.hand[1].id` 真机 SIDESTEP / 模拟器 DAZED；GM28 f25 MYTES（mcr 起局），
  决策 0，`player.energy` 真机 6 / 模拟器 4。两场都是 mcr 锚点起局的问题（开局手牌、开局能量就不同；能量差 2 与
  VENERABLE_TEA_SET 的“休息后下场 +2 能量”一致，未核实）；同两场经 G3 从种子走到时完全一致，所以不是规则问题。
- G3 各局停下的地方（都不是第二幕战斗的规则）：GM28 f30 THE_LANTERN_KEY（事件未移植）；DSB f36 FAKE_MERCHANT（事件只移植了
  出现条件）；NBNDT3 f30 买 ORRERY（录像在 5 次卡牌奖励之后才记下购买动作，对照器把 hoist 窗口放大到 12 也只能推进到
  卡牌奖励页，未修）；EC03 f15 在决策 14 截断（`decision_unresolved`）；P2UZ f14 PUNCH_CONSTRUCT 开局手牌不同、G0G2 f14
  PUNCH_OFF 事件战斗、Q3X6 f3 弃牌数（都在第一幕，未查）。

### Decimillipede 第 28 层（GM28D28DX794，v0.111.0，A6）根因

决策序列（s74，第 1 回合）：d2 打出 ACCURACY+（能力）→ MUMMIFIED_HAND 让手里一张随机牌本回合 0 费：手牌里第一张
DEFEND_SILENT 变成 0 费（真机与模拟器一致，d3–d10 的状态都对上，说明遗物规则和随机数都对）。d9 打 DAGGER_THROW+（抽 1 弃 1），
d10 弃牌：候选是 [DEFEND(0 费), DEFEND(1 费), STRIKE, BLUR, STRIKE, SHADOWMELD+]，录像记 `index 0, DEFEND_SILENT,
combat_card_index null`。d11 的真机手牌是 [DEFEND(0 费), STRIKE, BLUR, STRIKE, SHADOWMELD+]——人弃的是 1 费那张。
录像器按牌名记选择，导出器 `resolve_card_picks` 取第一张同名牌，并标了 `recorder_gap:choice_identity`。
对照器原来的 `ResolveHandCopies` 只比牌名和升级，两张 DEFEND 分不出来；现在优先选“下一步手牌的费用也对得上”的那种分配。
修后这场 28/28 一致，GM28 一路一致到 f29。审计 b 里“MUMMIFIED_HAND 根因待查”的结论应改为：**录像选牌身份缺口，规则无误**。
v0.113.0 的 MUMMIFIED_HAND 与 v0.111.0 相同（反编译文件除 IL 注释外无差异）。

## 5. 静态复读：新树（v0.113.0）对模拟器，A10 标准模式

方法：两份早先的审计（`docs/act2-audit-bosses.md`、`docs/audits/act2-audit-b-2026-11-14.md`）已逐行核过 06a2c25 的模拟器 =
v0.111.0。这里把每个怪物、遭遇、它用到的能力和状态牌在 v0.111.0→v0.113.0 的源码差异逐行列出（去掉 IL 注释和异步状态机编号
的噪声，按 await 顺序读状态机），再逐条核对模拟器 06a2c25→当前的改动。读不出来的值读 IL。

| 对象 | v0.113.0 相对 v0.111.0 的改动 | A10 标准下是否生效 | 模拟器 |
|---|---|---|---|
| Knowledge Demon | Disintegration 伤害表改成随 Dread 的属性；IL 里非 Dread 数组字段名 `D8C9807A…4412B` = SHA-256(int32 6,7,8)，Dread 为 `0D24615A…C87F` = (8,9,10)（本次用 `ilspycmd -il` 复核） | 否（仍 6/7/8） | 一致 |
| Crusher | Plating 14（`PlatingAmount` 非 Dread 为 0，`<= 0` 不施加） | 否 | 一致 |
| Rocket | 招式改名 TARGETING_RETICLE→CALCULATING、PRECISION_BEAM→PRECISE_SMASH、LASER→ROCKET_CLAW，多一个没有任何状态指向的 PRECISE_SMASH_MOVE_2；数值 4/20/+3 力量/35 不变；Rocket Claw +5、Plating 14 仅 Dread；音效调换 | 仅改名 | 一致（含无法到达的第 6 个状态） |
| The Insatiable | Sandpit 4（Dread 3）、HP +20 仅 Dread | 否 | 一致 |
| Decimillipede（3 段） | 仅 `AfterDeath` 签名 | 否 | 一致 |
| **Infested Prism** | RADIATE（13 伤 + 13 格挡）删除，换成第二次 Jab（17）；Pulsate = 10 伤 → 目标 1 层易伤 → 生命火花 3，**不再加 22 格挡**；循环 Jab→Jab→Whirlwind 6×3→Pulsate；HP 171 | **是** | 一致（按状态机顺序：攻击、易伤、生命火花） |
| Entomancer | 无 | – | 一致 |
| Queen | Burn Bright 力量 1（Dread 2，旧版 `GetValueIfAscension(Deadly,1,1)` 也是 1）；新增 DREAD_INITIAL_MOVE 只在 Dread 做初始状态 | 否 | 一致 |
| Torch Head Amalgam | Strong Tackle +5 仅 Dread | 否 | 一致 |
| Test Subject | Enrage +1、Multi Claw 4、Growl +3 仅 Dread；`AfterDeath` 签名 | 否 | 一致 |
| **Aeonglass** | Increasing Intensity 的枯萎以 `CardPilePosition.Random` 放进弃牌堆（每张一次洗牌随机数）；Dread 放抽牌堆且 +1 | **是**（只影响随机数与弃牌堆顺序） | 一致（v0.111.0 路径现已切回底部） |
| 能力/状态牌 | CrabRage、Surrounded、Reattach、Adaptable：`AfterDeath` 签名；Sandpit：`Kill` 签名；Reattach 的界面调用；其余 VitalSpark、Tainted、PersonalHive、ChainsOfBinding、Enrage、PainfulStabs、Nemesis、WitheringPresence、Wither、FranticEscape、Disintegration/MindRot/Sloth/WasteAway 及其能力、Vulnerable/Weak/Frail/Strength/Plating/Artifact/Minion/HardToKill、Dazed、Burn：无差异 | 否 | 一致 |
| 遭遇 | 各 Boss 遭遇新增 `GetDominion()`（Dread） | 否 | – |

**发现的差异：A10 标准模式下 0 处。**

没有逐行复读的（会影响第二幕打斗但不属于怪物本身）：v0.113.0 的战斗内核改动——洗牌改为先抽 64 位数再用新 RNG 洗（所有抽牌顺序都变）、
“玩家回合内施加的负面效果不再跳过首跳”（PowerCmd）。这些由各 porter 对照源码移植、有单元测试，但**没有任何真机录像验证**。
（本节写作时 Infested Prism 的改动在 v0.111.0 路径上还没有按版本切换；合并进 env/v0113-gates 后已切换：
`Monsters/Defs/InfestedPrism.cs`，提交 85b0d15。目前仍没有一局旧录像走到这只精英。）

## 6. 测试

| 项 | 提交 | 结果 |
|---|---|---|
| 服务器 `dotnet build sim/Sts2Sim.sln -c Release` | 20a3663 | 0 警告 0 错误 |
| C# 全量（除 RunLoopTests，含新的 `Act2FidelityTests` 5 个） | 20a3663 | 1240 / 1240 通过（344 s，3 CPU） |
| selftest 100（`--content ported_only`） | 20a3663 | 100 完成，0 崩溃，0 封顶，0 服务端错误 |
| 服务器定向复跑（Aeonglass Act2 Boss Monster Glory Wither Diff RunFixes RunOracle Replay） | f57a4e0 | 构建成功，195 / 195 通过 |
| 本机 G3 / v2（nice 19，bundle 只在本机） | f57a4e0 | 见第 3 节 |
| 合并后（env/v0113-gates-act2）本机构建 + C# 全量 + G3/v2 + 两组 128 局 | 593137e | 1389 / 1389；G3/v2 与 f57a4e0 相同；128 / 128 两组都相同（第 10 节） |

新测试 `sim/Sts2Sim.Tests/Act2FidelityTests.cs`：各项版本开关两条路径的值（Tunneler、PhantomBlades、Speedster、Dowsing；
合并后 Dowsing 一项改为检查注册表在 v0.111.0 下给出冻结副本 `DowsingV0111`、Rooms = 5），
删牌付款后快照的识别（正反例）、取消锻造、读档后事件的保留（正反例）。按费用认手牌副本的改动只由本机 G3 重放验证
（GM28 f28，bundle 不能进仓库）。

## 7. 真机核对的流程（用户不在电脑前时跑）

目的：在 v0.113.0 真游戏上让学生模型打 3–5 局 A10 静默，逐决策和模拟器对照（孪生 lockstep），重点看第二幕。
每局约 30 分钟。推荐用**隔离实例**（自己的 HOME 和存档、端口 15601、补丁版 MCP 只在实例的运行时里，不碰 Steam
安装的 mods 目录，也不碰人类存档）。

先要有：
1. 合并后的 env/v0113（含本分支 `fid/act2-v0113` 与 harness 分支的 `patches/sts2mcp-v0113-compat.patch` 和锁文件）。
2. 本机构建：`dotnet build sim/Sts2Sim.sln -c Release`；`uv sync --project sim/tools/train`。
3. 补丁版 MCP（v0.113.0）：`scripts/build_selection_mcp.sh`（安装的游戏必须是 v0.113.0 / sts2.dll sha256 d009478a…；
   产物 sha256 应与锁文件一致：arm64 087511a6…）。只放进实例运行时，**不装进** Steam 的 mods 目录。
4. 学生 checkpoint 拷到本机：`scp raven:/data/raven/hack-sts2/testbox/_shared/ckpt/student-k20-u4440.pt tmp/ckpt/`
   （checkpoint 不进仓库）。
5. 实例要有 Silent A10 解锁：`scripts/headless_provision.sh 1`（默认从人类存档只读复制解锁；若之前用 fresh profile 建过，
   按 harness MANIFEST 用 `scripts/bench/make_unlocked_save.py --version 0.113.0 …` 生成解锁存档）。

每局：

```bash
scripts/headless_launch.sh 1 --record          # 可加 --visible；--record 让录像器把这局录进实例自己的 recordings/
nice -n 10 uv run --project sim/tools/train python scripts/live/nn_twin_play.py \
    --checkpoint tmp/ckpt/student-k20-u4440.pt --character SILENT --ascension 10 \
    --seed TW1NA10V113S0<k> --port 15601 --start-run \
    --save-root "$PWD/headless-instances/inst1/home/Library/Application Support/SlayTheSpire2" \
    --macros checkpoint --loop-breaker off \
    --out output/nn-twin/$(date +%Y%m%d-%H%M)-v0113-a10-s<k>
scripts/headless_launch.sh 1 --stop
```

（`--loop-breaker off` 与评测分数 0.5405 的设置一致；种子自取 5 个新的，不要用 silent-a10-blind-v1 的种子。）

若改用自己的 Steam 游戏：`scripts/mcp_mod.sh on`（主检出）→ 开标准模式 A10 静默 → 运行 runner（端口 15526，不加
`--start-run`/`--seed`）→ **结束后立即 `scripts/mcp_mod.sh off && scripts/mcp_mod.sh status`**。注意 `.mcp-stashed/` 里的
STS2_MCP 是旧版本兼容构建，在 v0.113.0 上是否可用没测过；这条路不推荐。

看什么：`<out>/summary.json` 的 desync 次数与第一次 desync 的楼层/字段；`trajectory.jsonl` 里第二幕各场战斗（act=2）
是否全程 `sync`。录下的 v0.113.0 录像可以导出成 v2 bundle（`sts2rec export-bundles-v2`），跑 `Sts2Sim.Diff g3` 作为
新版本闸门的第一批数据（这是 agent 局，manifest 的 mods 列表有 STS2_MCP，与人类局分开）。

风险（没验证）：runner 的 MCP 状态映射是按 v0.111.0 的状态形状写的；v0.113.0 的商店接口改过（harness 补丁改了
`MerchantSynchronizer`），商店宏第一次真机运行要盯一下。

## 8. 复现

```bash
# 本机（bundle 只在本机）：构建 Diff 并重放
B=<scratch>; git archive <commit> sim/Sts2Sim.Core sim/Sts2Sim.Diff knowledge | tar -x -C $B
cd $B && nice -n 19 dotnet build sim/Sts2Sim.Diff/Sts2Sim.Diff.csproj -c Release -m:2
V2=/Users/Aincrad/dev-proj/hack-sts2/.claude/worktrees/sim-source-recreation-9392df/tmp/diff-v2
nice -n 19 dotnet sim/Sts2Sim.Diff/bin/Release/net9.0/Sts2Sim.Diff.dll g3 $V2 --report g3.json   # 每局 combats[] 列出走到的战斗
nice -n 19 dotnet sim/Sts2Sim.Diff/bin/Release/net9.0/Sts2Sim.Diff.dll $V2 --v2 --report v2.json
```

## 9. 还没验证的

- v0.113.0 第二幕的战斗过程：两局 v0.113.0 真机录像只核对了开局（第 11 节），开局之后的逐决策没有对照；新洗牌、
  “玩家回合内施加的负面效果不跳过首跳”等内核改动因此仍只靠源码。
- v0.113.0 的 A10 路径：两局录像是 A0 / A1（the Fool），A10 的怪物数值、遭遇和事件只靠源码复读。
- 第二幕 Boss 里只有 Kaiser Crab 有 1 场（A4）经真机录像对上；Knowledge Demon、The Insatiable、Infested Prisms 没有任何
  录像对照；第三幕 Boss 也没有。全部 A10 数值只靠源码复读。
- PLRUV f18 GLASS_EYE 卡牌奖励后的牌组差异（第 4 节）。
- mcr 锚点起局的两处开局差异（Dazed、能量）。
- 按费用认手牌副本只有本机 G3 的这一例验证。

## 10. 合并进 env/v0113-gates（2026-11-14 晚）

分支 `env/v0113-gates-act2` = env/v0113-gates @ 1e3f733 合入 fid/act2-v0113 @ 5aec3ea（合并提交 593137e），未推送。

两个分支都按版本切换过的模型，一律保留 env/v0113-gates 的实现（统一模式：冻结副本 + `RulesUntilAttribute`，小改动用
内联分支，卡牌数值按运行所用规则版本取值），去掉本分支的开关：

| 模型 | 保留的实现（env/v0113-gates） | 与本分支开关的差别 |
|---|---|---|
| DOWSING | 冻结副本 `Cards/Defs/V0111/Dowsing.cs`（`DowsingV0111`，5 房间、没有未知房间钩子） | 本分支是内联开关；行为相同，冻结副本还保持两版的钩子掩码各自不变 |
| PHANTOM_BLADES | 内联 `GameVersions.CurrentIsV0113 ? 8 : 9`，另有能力的冻结副本 `PhantomBladesPowerV0111` | 本分支只切了数值 |
| SPEEDSTER | 内联 3 / 2 | 相同 |
| TUNNELER | 伤害 24/28 ↔ 23/26，且 v0.111.0 招式 id 仍是 BELOW_MOVE（写进规范状态） | 本分支没改招式 id |
| NIGHTMARE_POWER | 内联：v0.111.0 不做 `EndOfTurnCleanup()` | 相同 |
| OROBAS | `AncientOptionPools.GetOptionsFromThreePools` 在 v0.111.0 下每池抽一次、不过滤（Orobas、Pael、Tezcatara 共用），角色列表 `CharactersFor(rs.IsV0113)` | 本分支只在 Orobas 里写了同样的抽法 |
| WATERLOGGED_SCRIPTORIUM | `PricklySpongeGoldFor(rs)`：120 / 99 | 相同 |
| AEONGLASS | 内联：v0.111.0 放弃牌堆底部、不抽随机数 | 相同 |

本分支没有切换而 env/v0113-gates 漏掉的模型：没有（8 个全部在 env/v0113-gates 里）。本分支的对照器修复、`Act2FidelityTests`
和本文档全部保留；测试里 Dowsing 一项改为检查注册表在 v0.111.0 下返回 `DowsingV0111`、Rooms = 5（`Dowsing.MaxRoomsNow`
已不存在）。

合并后的闸门（全部在本机、经内存守护运行）：

| 闸门 | 结果 |
|---|---|
| 构建 `dotnet build sim/Sts2Sim.sln -c Release` | 0 错误（1 个已有的 nullable 警告） |
| C# 全量（`STS2SIM_V0113_RECORDINGS` 指向两局 v0.113.0 录像） | **1389 / 1389 通过，0 失败**（1384 + `Act2FidelityTests` 5 个）；RecordingParity 两局都实际运行（62HT 34 项相同、E7CN 32 项相同，其余不可比） |
| G3 整局重放（旧录像，v0.111.0 规则路径） | 每局一致楼层 **[0,2,7,13,13,15,17,18,29,29,35]**，对照 2079 个决策 2076 个一致——与 fid/act2-v0113 @ f57a4e0 完全相同 |
| 第二幕单场 | G3 走到的 24 场第二、三幕战斗逐场与 f57a4e0 相同（第二幕 21 / 23 一致，第三幕 Turret Operator 1 / 1）；v2 mcr 起局 20 一致 / 4 硬分叉、387 / 391 决策一致，分叉列表逐条相同；第二幕合计 24 场一致（G3 21 + mcr 3） |
| 旧规则 128 局（`STS2_GAME_VERSION=0.111.0`，学生 k20-u4440，对 06a2c25 基线） | **128 / 128 逐种子相同**（0 仅哈希不同、0 动作不同），平均进度 0.489506578125 |
| 新规则 128 局（对 env/v0113-gates 的参考运行 fin-eval2-v113） | **128 / 128 逐种子相同**，平均进度 0.542365390625 |

结论：两种实现在这批旧录像上没有任何差别，统一模式没有因为合并丢掉第二幕的任何一致项。

## 11. v0.113.0 真机录像上的第二幕（同日 parity 工作）

数据：两局 v0.113.0 真机录像（the Fool，A0 三幕通关局 62HT28MSUWTR，以及停在 Neow 的 A1 局 E7CN98EFUTH6）。
工具：`Sts2Sim.Diff parity`（只用种子重算与角色无关的项目，the Fool 未移植，角色相关部分用代理角色、并列出丢弃的项）。

- **所有与角色无关的项目，模拟器与真机完全相同**：62HT 146 项相同、0 项不同、3 项不可比（2 个商店界面录像器没记、
  1 个商店价格行买的是 Fool 的牌）；E7CN 34 项相同、0 不同、2 项不可比（没走到第二、三幕地图）。
- 第二幕在内：第二、三幕地图；房间列表（第二幕 Boss KAISER_CRAB_BOSS、15 个精英遭遇、第二幕古神 DARV、第三幕古神 VAKUU）；
  Darv 的选项 [EMPTY_CAGE, ASTROLABE, RUNIC_PYRAMID] 与 Vakuu 的选项 [WHISPERING_EARRING, DISTINGUISHED_CAPE,
  CHOICES_PARADOX]；**22 场战斗的开局**（怪物、血量、能力、第一个意图），其中有第二幕 Boss Kaiser Crab（CRUSHER 209、
  ROCKET 199）和精英 Entomancer（145 血、PERSONAL_HIVE 1、Attack 3×7）；战后金币 / 药水 / 遗物奖励 22 项。
- 用 v0.111.0 规则算同样的种子，地图、Boss、房间列表、遗物袋、Neow 选项全都不同，说明这项检查确实分得出版本。

v0.113.0 上第二幕仍未验证的：
- **开局之后的战斗过程**：没有一场 v0.113.0 战斗做过逐决策对照（录像是 Fool，牌组无法在模拟器里复现）；新洗牌、
  负面效果首跳等内核改动只靠源码与单元测试。
- **A10 路径**：两局都是 A0 / A1，A10 的怪物数值（Deadly / Tough）、精英与 Boss 的 A10 行为、A10 的事件与奖励只靠源码复读。
- 卡牌奖励的提供牌（Fool 卡池，未比较）、商店界面（录像器 0.4.0 未记）。
