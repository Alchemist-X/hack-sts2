# scripts/colab/kick — 一张 Colab A100 上的"老师引导起步"无人值守训练链

一次性的单卡训练：19.7M 参数的新模型（`--d-model 384 --state-dim 768 --depth 8 --heads 8 --ff-mult 4`）从随机权重开始，
以当前最好的策略（w11-w20a `pinned-0013164.pt`，2.9M，ab-512 约 0.49）为冻结老师做 kickstarting（一项额外损失把学生的
动作分布和价值拉向老师，系数先保持再线性退火到 0），无课程（`--start-saves none --harvest off`），在运行时 24 小时寿命里
训练到"创建时间 + 23 h"，然后自动做最终评测（学生与老师、同一运行时同一训练包、成对），写报告，结果进桶，打完成标记。
代码基于 f3668bf（GPU 验证过的训练包 `sts2train-f3668bf66a` 的提交）+ 老师引导的 kick 参数（owner K 实现
`--teacher --kick-coef --kick-value-coef --kick-hold-updates --kick-anneal-updates`）。

## 文件

| 文件 | 跑在哪 | 作用 |
| --- | --- | --- |
| `kick_provision.sh` | Mac | 分步子命令 `new / stage / smoke / start / keepalive / status`，每步幂等、打印过程 |
| `kick_chain.sh` | VM | 训练链本体：W 预热 → K 模仿 → M 主训练 → T 收尾 → 最终评测 → 报告 → 上传 → `DONE`；也是 `--smoke` 的执行者 |
| `kick_go.sh` | VM（`/content/sts2/kick_go.sh`） | `start_line.sh` 启动的发射器：以子进程跑 `kick_chain.sh /content/sts2/line.env`；链若被 SIGKILL 没打末行，它补一行 `: done` |
| `start_line.sh` | VM | 运维备份里那份原样拷贝：`pgrep "bash kick_go[.]sh"` 防重复启动，旧日志改名，`setsid nohup` 启动 |
| `kick_upload.py` | VM | 上传 gcs_sync 不镜像的东西（`final/**`、`line.env`）和空对象 `runs/<run>/final/DONE`；`--clear-markers` 删掉桶里旧的 `final/DONE`、`final/ABORTED`（链启动时调用） |
| `kick_smoke_summary.py` | VM | 冒烟结果：每次更新耗时拆分、显存、kick_kl / kick_agree 首末值、23 h 能跑多少次更新的估计、编译检查行 |
| `kick_status.py` | VM | `status` 子命令用：status.json 一行、最后一行 metrics、最后一次 dev-128 |
| `kick_wait.sh` | Mac | 每 5 分钟查一次桶里的 `final/`：`DONE` 出现后把 `summary.json / summary.md / compare-*` 拷到本地目录（exit 0，缺 summary.md 时 exit 4）；`ABORTED` 出现（链异常退出）拷回 `ABORTED` 和已有的 summary，exit 5；超时 exit 3。`NOT_BEFORE=<epoch>`（建议填运行时创建时间）忽略更早的旧标记 |
| `test_kick_chain.sh` | 任意（bash ≥ 3.2 + python3） | 纯 bash 桩测试：训练器、评测器是替身，SYNC=0 |
| `../../analysis/kick_report.py` | VM（随 stage 拷到 `kick/`） | 只用标准库的结果报告，缺什么都降级为 "not available" |

## 启动步骤（编排者在 Mac 上一步一步跑，顺序不能换）

```bash
K=scripts/colab/kick
$K/kick_provision.sh new sts2k1                                   # 名字不能已存在；A100 分不到就每 60 s 重试，最多 30 次
$K/kick_provision.sh keepalive sts2k1                             # 紧接 new：东京保活登记（sessions.json 同步 + sessions.txt 一行）
$K/kick_provision.sh stage sts2k1 tmp/colab/sts2train-<sha>.tar.gz # 一次 scp；解包；从桶取老师并打印 sha256 / 大小；写 line.env
$K/kick_provision.sh smoke sts2k1 [--compile off|default]         # 12 次更新的冒烟（单独的 runs/k20-kick-smoke），约 15–30 分钟
$K/kick_provision.sh start sts2k1                                 # 起训练链，日志 /content/sts2/runs/k20-kick.chain.log
$K/kick_provision.sh status sts2k1                                # 随时看状态（一次 ssh）
NOT_BEFORE=$(sed -n 's/^CREATED=//p' ~/.config/sts2train/kick/sts2k1.state) \
  $K/kick_wait.sh k20-kick ~/sts2-results/k20-kick                # 等 DONE / ABORTED，拉回结果（再由编排者发邮件）
```

`keepalive` 必须紧跟 `new`：GPU 运行时在最后一次**内核**活动约 20 分钟后被回收，ssh / scp 不算内核活动，而 `stage` + `smoke`
加起来可能超过 30 分钟。登记的那一行指向 `runs/k20-kick.chain.log`，此时还不存在：保活读到空的末行，只 ping、不停卡。
`stage`、`smoke`、`start` 在东京没有这一行（或保活循环没在跑）时拒绝执行（`NO_KEEPALIVE_CHECK=1` 可跳过检查）；`smoke`
的轮询自己也每 5 分钟 `colab exec` ping 一次内核。冒烟日志 `runs/k20-kick-smoke.chain.log` 以 `: done` 结尾，但保活只看
`k20-kick.chain.log`，不受影响。

可调参数都写进 `line.env`（`stage` 时用环境变量覆盖）：`KICK_COEF`（默认 1.0）、`KICK_VALUE_COEF`（0.5）、
`KICK_HOLD`（500）、`KICK_ANNEAL`（1000）、`LR_MAIN`（3e-4）、`WARMUP`（`"20:3e-5 60:1e-4"`）、`TAIL_HOURS`（3.0）、
`TAIL_LRS`（`"1.5e-4 7.5e-5 3e-5"`）、`TAG`（k20）、`EXTRA`、`MODEL`（冒烟后若决定退到 depth 6：
`MODEL="--d-model 384 --state-dim 768 --depth 6 --heads 8 --ff-mult 4"` 重新 `stage`）、`PREFIX`（K20）、`TRAIN_HOURS`
（23.0，只在 `stage` 里用来算 `DEADLINE_EPOCH`）、`RUN_NAME`（k20-kick）。kick 的四个系数默认值是占位，由编排者定。

## 训练链（`kick_chain.sh`）

每个训练会话都是 `bash BUNDLE/run_train.sh RUN 12 2048 <配方> <阶段参数> --max-hours H [EXTRA]`，`run_train.sh` 固定带
`--resume auto`（RUN 里没有 checkpoint 时就是新训练）。阶段：

| 阶段 | 参数 | 结束条件 |
| --- | --- | --- |
| W 预热 | 每个 `U:LR` 一段：`--max-updates U --lr LR` + kick 开 | status.json 的 update ≥ U（已达到就跳过） |
| K 模仿 | `--max-updates KICK_HOLD+KICK_ANNEAL --lr LR_MAIN` + kick 开 | 同上 |
| M 主训练 | kick 关（`--kick-coef 0 --kick-value-coef 0 --teacher none`），`--max-updates 0`（清掉续训 checkpoint 里带的更新目标），`--lr LR_MAIN` | 时间到 `DEADLINE_EPOCH - TAIL_HOURS`；不足 0.05 h 跳过 |
| T 收尾 | 每个学习率一段，kick 关，`--max-updates 0` | 每段至多 `TAIL_HOURS / 段数` 小时 |

- kick 开时的参数：`--teacher TEACHER --kick-coef KICK_COEF --kick-value-coef KICK_VALUE_COEF --kick-hold-updates KICK_HOLD --kick-anneal-updates KICK_ANNEAL`。
- 时间：每段的 `--max-hours` = 该段窗口剩余时间 − `START_MARGIN_S`（300 s，`run_train.sh` 的 pip / sts2vec check 不算在训练器的钟上），
  且永远不超过到 `DEADLINE_EPOCH` 的剩余时间；窗口锚定在截止时间上（M 到 `DL − TAIL`，第 j 段收尾到 `DL − TAIL + j·TAIL/n`），
  所以重跑、重试、晚开始都不会越过截止时间。训练器把 `--max-hours 0` 当成"不限时"，所以剩余不足 `MIN_H`（0.05 h）的段直接跳过，从不传 0。
- W / K 期间到了截止时间：直接进最终阶段。
- 失败：非零退出（或被看门狗停掉，不论训练器自己的退出码——真训练器收到 SIGTERM 会存 checkpoint 后 exit 0，这里记为 rc 124）就重试，
  间隔逐次加长（`RETRY_SLEEPS`，60 / 300 / 900 s，不超过本阶段窗口）。失败看起来与编译有关（`CompiledMismatchError`、编译检查
  `MISMATCH`、dynamo / inductor 报错，或会话第一行之前就被看门狗停掉）或连续第二次失败时，该阶段剩余会话加 `--compile off`
  （放在 EXTRA 之后，保证生效；下一阶段恢复）；第一次与编译无关的失败（pip / 网络抖动）不关编译。同一阶段连续 3 次失败离开该阶段：
  W / K → 离开训练进最终阶段；M → 进收尾 T；T → 最终阶段。每阶段至多 `SESSION_MAX`（8）个会话。不会死循环。
- 第一次越过 `run_train.sh` 的 pip 安装（会话输出里有 `sts2train.cli train` 那一行）之后，后续会话都带 `SKIP_INSTALL=1`，PyPI 故障不再影响它们。
- M / T（没有更新目标）的会话以 rc 0 提前结束、而窗口还剩 `RECONT_H`（0.25 h）以上时，接着开下一个会话，而不是结束该阶段。
- 卡死看门狗：会话期间 `RUN/metrics.jsonl` 45 分钟不增长（会话第一行之前放宽到 60 分钟，大模型冷编译慢）就杀训练器——按链记录的 PID
  （有 setsid 时杀它的整个进程组），绝不按名字匹配；它留下标记文件 `<run>.wd_killed`，该会话因此算一次失败（rc 124）。
- 日志：`YYYY-MM-DD HH:MM:SS kick-<TAG>: ...` 写 stdout，由 `start_line.sh` 重定向到 `runs/<run>.chain.log`（run 目录外）。训练器输出在
  `runs/<run>.sessions.log`，评测 / 上传输出在 `runs/<run>.final.log`。**每条终止路径的最后一行都以 `: done` 结尾，之前任何一行都不会**
  （脚本自己的消息若以 `: done` 结尾会被补一个句点）：成功是 `kick-<TAG>: done`，异常退出（含 SIGTERM）是
  `kick-<TAG>: chain exited abnormally (rc N): done`（同时停掉训练器，并尽力写 `RUN/final/ABORTED`、上传 `final/**`，
  `kick_wait.sh` 见到它 exit 5）。东京保活看到它就停卡。链每次启动先删掉桶里旧的 `final/DONE` / `final/ABORTED`。
- `DEADLINE_EPOCH` 必须是 UNIX 时间（整数；带小数会被截断，乱写的值让链立即以 `: done` 结束）。
- 幂等：重跑同一命令（`bash /content/sts2/start_line.sh kick_go.sh <log>`）接着跑：W/K 按 update 跳过，M/T 用剩余窗口，已有 report.json 的评测跳过。

最终阶段（每条路径都走，只要有 checkpoint；有时间预算：到 `DEADLINE_EPOCH + FINAL_END_S`（3000 s）为止，Colab 约在
`DEADLINE + 3600 s` 回收）：每次评测在 `timeout -k 60` 下跑，上限 min(`EV_AB_S` 1500 s / `EV_DEV_S` 600 s, 预算剩余 − 600 s)，
不足 60 s 就跳过；顺序是学生 ab-512、老师 ab-512、学生 dev-128、老师 dev-128；compare 和报告各 300 s，上传各 900 s。取更新号最大的 `checkpoints/ckpt-N.pt` / `pinned-N.pt` 为学生，与 `TEACHER` 一起做贪心评测
（`--policy greedy --breaker off --macros all --threads 12 --device cuda`），ab-512（`silent-a10-ab-v1`）和 dev-128（`silent-a10-dev-v1`）
各一次，进 `RUN/evals/final/{student,teacher}-{ab512,dev128}/`；`sts2train compare 老师 学生`（差 = 学生 − 老师）进
`RUN/evals/final/compare-{ab512,dev128}.{txt,json}`；`kick_report.py RUN --out RUN/final` 写 `summary.json / summary.md`；停掉后台
gcs_sync，跑一次 `gcs_sync.py --once --min-age 0`（checkpoint、小文件、`evals/**`；它的输出里有 `FAIL` 行也算这次失败），`kick_upload.py` 传 `final/**` 和 `line.env`
（失败重试 3 次），最后传空对象 `runs/<run>/final/DONE`，打 `kick-<TAG>: done`。

`--smoke off|default`：`runs/<run>-smoke`（先清空），同配方 + kick 开，`--max-updates 12`、`--seed-stream-prefix <PREFIX>S`、指定的 `--compile`，
前台跑（`timeout 3600`），然后打印 `kick_smoke_summary.py`；不同步桶、不评测、不留进程。冒烟日志 `runs/<run>-smoke.chain.log`。

## 24 小时运行时里的时间预算

| 时刻（相对创建） | 事件 |
| --- | --- |
| 0:00 | `new`（创建时间取成功调用之前的时刻，截止时间只会偏早） |
| 0:01–0:03 | `keepalive`（东京开始每 5 分钟 ping 内核） |
| 0:05–0:15 | `stage`（scp 约 10 MB + 老师 checkpoint 从桶下载） |
| 0:15–0:45 | `smoke`（冷 torch.compile 大模型约 10 分钟 + 12 次更新） |
| 约 0:45 | `start`；首个会话再冷编译约 10 分钟 |
| 0:45 → 23:00 | 训练：W、K、M，最后 3 h 是 T（3 段各 1 h） |
| 23:00 → 至多 23:50 | 最终阶段：4 次评测（2.9M 老师 ab-512 约 1 分钟；学生更大，估计几分钟；每次有超时上限）、compare、报告、上传、`DONE` |
| 23:30–23:35 | 东京保活看到 `: done` 停卡（5 分钟一轮） |
| 24:00 | Colab 硬回收（留约 30 分钟余量） |

## 手动停止

第 1、2、3 步必须按这个顺序做（`start_line.sh` 在链还在跑时只会打印 `already running`；不先做第 1 步，第 2 步写出的 `: done`
会让保活立即停卡）。

1. 要保住运行时（例如之后手动补评测）：先在东京把 `~/sts2keep/sessions.txt` 里这一行删掉，或把日志路径改成一个永远不以 `: done` 结尾的
   占位文件；否则链一退出保活就停卡。
2. 在 VM 上按 PID 停链：`pgrep -af 'bash kick_go[.]sh'`、`pgrep -af 'kick_chain[.]sh'`，`kill <PID>`（链的 EXIT 陷阱会停掉训练器，并写
   `chain exited abnormally (rc 143): done`，并上传 `final/ABORTED`：正在跑的 `kick_wait.sh` 会 exit 5，第 3 步之后要重新启动它）。
   不要用能匹配到 ssh 自身命令行的 `pkill -f` 模式。
3. 想直接收尾：把 `/content/sts2/line.env` 里的 `DEADLINE_EPOCH` 改成当前时间（整数，`date +%s`），再 `bash /content/sts2/start_line.sh kick_go.sh /content/sts2/runs/<run>.chain.log`：
   所有训练阶段都会因时间不足跳过，直接做最终阶段并上传 `DONE`（重启的链先删掉桶里的 `ABORTED`）。做完后若第 1 步删了东京那一行，
   记得按第 4 步手动停卡，或重新 `keepalive` 登记。
4. 彻底停：确认桶里有最新 checkpoint 和 `final/`，然后 `colab --auth=adc stop -s <SESSION>`，再 `colab sessions` 确认没有在计费的会话（包括 CPU 幽灵会话）。

## 测试

`bash scripts/colab/kick/test_kick_chain.sh`（纯 bash，约 1 分钟）与 `python3 -I scripts/analysis/tests/test_kick_report.py`（标准库）。
