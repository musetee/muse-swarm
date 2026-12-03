# status.py --json v1 输出契约

面向蜂后和只读 UI 的公开状态接口。JSONL 事件文件是内部实现细节，外部消费者只依赖本契约。

## 入口

```sh
python3 queen/scripts/status.py --json [--all] [--stall <秒>] [--events <路径>]
```

事件文件解析顺序：`--events` > 环境变量 `MUSE_SWARM_EVENTS` > `$XDG_STATE_HOME/muse-swarm/events.jsonl`（`XDG_STATE_HOME` 未设时为 `~/.local/state/muse-swarm/events.jsonl`）。不加 `--json` 时输出文本表格（`null` 显示为 `-`），不在本契约范围内。

默认只输出：活动任务（`running` / `stalled`）、24 小时内启动的 `gone`、24 小时内结束的任务；`--all` 输出全部。一律按 `started` 升序排列。

## 顶层结构

```json
{"version": 1, "jobs": [...]}
```

事件文件不存在时退出码为 `0`，返回 `{"version": 1, "jobs": []}`。

## 任务字段

每条任务固定 17 个键：

| 字段 | 类型 | 语义 |
| --- | --- | --- |
| `id` | string | 任务 ID，取自 start 事件的 `id` |
| `role` | string \| null | 角色：`queen` / `worker` / `guard` / `scout`；旧记录可为其他值或 `null` |
| `role_label` | string \| null | 蜂名：`蜂后` / `工蜂` / `守卫蜂` / `侦察蜂`；未知 `role` 原样回退为 `role`，`role` 为 `null` 时为 `null` |
| `client` | string \| null | 客户端或厂商名（如 `devin` / `claude` / `codex`）；旧记录缺省为 `null` |
| `model` | string \| null | 启动时的请求模型，按历史事件展示，不受客户端后续默认模型变更影响 |
| `family` | string \| null | 启动时记下的模型家族（如 `claude` / `openai` / `gemini` / `devin`），用于跨家族防同源判定 |
| `repo` | string \| null | 目标仓库 |
| `sha` | string \| null | 起始提交号 |
| `task_key` | string \| null | 同一 PR/任务的归组短键（可选），用于 `verdict.py` 精确限定本轮工蜂 |
| `dispatch_seq` | int \| null | 同一 `task_key` 下单调递增的派工序号，防迟到旧守卫覆盖新结果 |
| `started` | string \| null | start 事件时间，ISO 8601 UTC |
| `last_output` | string \| null | 最后一次 beat 时间；无 beat 时同 `started` |
| `idle_seconds` | int | 未结束任务：距 `last_output` 的秒数；已结束任务：`end` 与 `last_output` 的间隔 |
| `state` | string | 见下节，共 8 种 |
| `pid` | int \| null | 子进程 PID |
| `exit` | int \| null | 退出码；未结束任务为 `null` |
| `verdict` | string \| null | 守卫蜂结束时记下的验收裁定（`PASS` / `ISSUES` / `BLOCKED` 等） |

## state 判定

优先级从高到低：有 `end` 事件 → 直接取 `end.status`（缺失按 `failed`）；否则检查 `pid` 存活（pid 缺失或非法、进程不存在、`/proc/<pid>/stat` 为 zombie `Z` 均判死）→ `gone`；否则按 `now - last_output > --stall`（默认 900 秒）判 `stalled`，否则 `running`。

| state | 含义 |
| --- | --- |
| `running` | 进程存活，最近输出未超 stall 阈值 |
| `stalled` | 进程存活，超过 stall 秒无新输出 |
| `ok` | 子进程以退出码 0 正常结束 |
| `failed` | 子进程非零退出（含启动失败，exit 127） |
| `timeout` | 超 `--timeout` 被终止（exit 124） |
| `no-start` | `--first-output` 窗口内无任何输出被终止（exit 125） |
| `stopped` | 被 `stop.py` 或 `SIGTERM`/`SIGINT` 主动终止（exit 143/130；进程已消亡时补记为 `null`） |
| `gone` | 无 `end` 事件且进程已不存活（含 zombie） |

**注意**：`ok` 仅表示子进程以退出码 `0` 正常退出。代码或科研交付是否通过，必须结合 `sha` 和守卫蜂的独立复核结果判断，`state == "ok"` 不等于验收通过。

## 兼容约定

- 旧记录缺少 `client`（或 `repo`、`sha`、`model`、`pid`）时，对应字段输出 `null`（表格显示 `-`），不报错。
- 事件文件中的空行和损坏 JSON 行被忽略；无 `id` 的事件被忽略；同一 `id` 重复 `start` 取第一条，`end` 取最后一条。
- `stopped` 是 v1 内新增的结束状态，属向后兼容补充：旧消费者遇到该值时应按未知结束态处理，字段集合不变。
- 事件文件不可读（权限或 IO 错误）时，错误输出到 stderr，退出码 `2`。

## 版本演进

v1 内只做向后兼容的字段补充，不改变已有键的含义。额度、PR/CI 与前端展示不在 v1 范围内。
