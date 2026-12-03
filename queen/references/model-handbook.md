# 蜂后选型手册

## 职责边界

日常派工直接走路由。需要选档、切池或判断是否交接时，再读本页。
通道名册与路由规则的唯一真相源是以下两处：

- `~/.config/swarm-hive/model-pool.json` 记录可用通道、角色、锁定的强模型 ID、启用状态与额度冷却线。
- [queen/scripts/route.py](../scripts/route.py) 按生效配置和当前额度选池，同时检查蜂后水位。

下表的模型名只举档位例子，实际派工用路由返回的 `pick.model`。

## 按任务选档

| 任务 | 档位与分工 |
| --- | --- |
| 核心架构、复杂算法、疑难排障 | 重型强池（如 Claude Fable、Codex astra、AGY Opus）。先写清输入、约束和验收条件，再派工。 |
| 跨模型严审、边界单测、重构找 bug | 异家族强池（如 Codex astra、AGY Gemini High）。用 `--exclude-family` 排除实际执行家族。 |
| 规则微调、文档、轻量修补 | 中量强模型（如 Sonnet 档）。重型专池留给难题，轻活也守住强模型底线。 |
| 代码摸底、大仓库全量测试 | 从付费写码工蜂剥离：只读子代理摸底，宿主机脚本跑全量回归，工蜂只跑针对性新单测。目标是节省工蜂 40–60% 的上下文消耗。 |

## 跨家族复核与四类硬闸

以本任务实际参与执行的模型家族为准，包括中途接手的模型。
守卫蜂、侦察蜂首次选池和每次切池都传 `--exclude-family`；
多个家族用逗号分隔。换客户端仍可能同源，例如 AGY Opus 与 Claude Fable 同属 Claude 家族。

普通通道撞冷却线或限流时，自动切到池内下一条符合角色、档位和家族约束的通道。
在本轮阵容或 PR 记下任务、时间、原通道、新通道及切换原因，继续执行。

合并闸（`verdict.py`）的家族判定只有一条规则 `route.resolve_family`，以 `model-pool.json` 为准；
该仓库所有出过力的工蜂家族都要避开守卫，不只看最后一个。
同一 SHA 多次派守卫时，取 `dispatch_seq` 最大的一次；`stopped` 是终态，迟到的结束事件不能改写。
`status.py` 用 `pid_starttime` 识别 PID 复用。

常规派工仅遇以下四类硬闸才停机：

1. 离人跑不出结果，例如必须由老板登录或批准。
2. 下一步涉及不可逆的高风险操作。
3. 出现高代价的路线分岔，需老板决定取舍。
4. 已无合规强通道，或路由要求蜂后触线交接。

触闸后停派，存档当前提交、验收结果、阻点和恢复条件；
在原 issue 打 `needs-boss`（如已装配套 `musehive`，用其 `boss_todo.py` 挂上需要用户做的具体动作）。

## AGY 原生编排与思考档位

以下为实测规律（Ultra 20x 档，原则是不返工）：

- 日常写码与复核工蜂默认用 `Gemini 4 Neon (High)`：额度走大份的 Gemini 桶，也避开 Hydrogen 的返工循环。
- `Claude Opus 5.5 (High)` 留给硬核心算法和短小的跨家族复核。
- 思考档默认 `high`。`Neon (XHigh)` 成本约多 72%，只用于卡死的深度排障。
- AGY 原生 `/swarm` 额度消耗约 4–5 倍，只给 2–4 条互不相交目录的并行活，单文件修 bug 不开。

## Devin 免费真跨家族守卫通道（实测）

- **防隐性同源**：本机 `~/.config/devin/config.json` 默认模型为 Gemini 混合档（`fusion-gemini-4-neon-...`），直接用 `default` 审 Gemini 工蜂会构成**隐性同源**。
- **显式锁定**：在 `model-pool.json` 及调用命令中固定 `--model swe-2-1-high`（Cognition SWE-2.1，Free `$0`，262K 上下文，非 Gemini / 非 Claude / 非 OpenAI 独立家族），单轮严审约 4–6 分钟（重审可选 `swe-2-1-xhigh`，约 15–20 分钟）；严禁选用付费档或未显式锁模型的默认档。
- **非交互只读调用**：`devin -p --model swe-2-1-high --permission-mode dangerous`（`-p` 非交互下 `normal` 模式会拒跑 shell 验收命令，因此在提示词首行明示只读审查约束、禁止改文件）。

## 用实测更新选型

新大单合入或通过独立验收后，把实测追加到 [docs/benchmarks.md](../../docs/benchmarks.md)。
记录任务规模、请求模型 ID、纯执行耗时和成本口径，注明复核抓到的缺陷及验证证据。
原始数据留在基准记录；跨任务反复出现、会影响分工的规律才写回本页。
