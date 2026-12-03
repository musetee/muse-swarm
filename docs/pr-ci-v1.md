# pr_ci.py --json v1 输出契约

按提交 SHA 只读查询远端 PR 与 CI 状态，复用本机 `gh`。只提供证据，不做判定。

## 入口

```sh
python3 queen/scripts/pr_ci.py --repo <owner/repo> --sha <40位完整SHA> [--json]
```

- `--repo` 必须是 `owner/repo`；`--sha` 必须是完整 40 位十六进制，短 SHA 一律拒绝。非法输入：stderr 报错，退出码 `2`。
- 不加 `--json` 输出人类可读摘要，不在本契约范围内。
- 退出码：`0` 查询成功；`2` 参数非法；`3` 查询不可用。

## 顶层结构

```json
{"version": 1, "repo": "owner/repo", "sha": "<40位小写>", "availability": "ok",
 "error": null, "pr_summary": "none|matched|stale_head|multiple", "prs": [...], "ci": {...}}
```

| 字段 | 语义 |
| --- | --- |
| `availability` | `ok` 或 `unavailable` |
| `error` | 不可用原因，可用时为 `null` |
| `pr_summary` | `prs` 为空 `none`；多于 1 个 `multiple`；1 个且 `matches_head` 为真 `matched`，否则 `stale_head` |
| `prs` | 包含该提交的**全部** PR（`gh api commits/<sha>/pulls`），不筛选 |
| `ci` | 该 SHA 自身的检查摘要 |

## prs 项字段

`number`, `title`, `state`（`open` / `merged` / `closed`）, `draft`, `url`, `base_ref`, `head_ref`, `head_sha`, `matches_head`, `mergeable`, `merge_state_status`, `merge_info_applies_to_sha`。

`mergeable` 与 `merge_state_status` 来自 `gh pr view`；该调用失败时降级为 `null`，`merge_info_applies_to_sha` 为假，其余字段保留。

`gh pr view` 返回的 `headRefOid` 为准：非空时覆盖 `head_sha` 并重新计算 `matches_head` / `merge_info_applies_to_sha`（竞态换 head 时二者为假，单 PR 的 `pr_summary` 为 `stale_head`）；缺失 `headRefOid` 时合并信息不可信，`merge_info_applies_to_sha` 为假且 `mergeable` / `merge_state_status` 为 `null`。

## 换 head 防误判

- `matches_head` = PR 当前 `head_sha` 与输入 SHA 相等（忽略大小写）。
- `merge_info_applies_to_sha` 仅当 `matches_head` 为真时为真。为假时，`mergeable` / `merge_state_status` 描述的是 PR 新 head，**不得**借给输入 SHA。
- `ci` 永远按输入 SHA 查询（`commits/<sha>/check-runs` 与 `commits/<sha>/status`），从不查 PR 当前 head。新 head 全绿不代表旧 SHA 通过。

## ci 字段

`sha`, `state`, `total`, `passed`, `failed`, `pending`, `checks`。每条 check 含 `source`（`check_run` / `commit_status`）、`name`、`status`、`conclusion`、`url`。

| `state` | 条件 |
| --- | --- |
| `none` | check-runs 与 commit statuses 总数为 0。**未配置检查时是 `none`，绝不是 `pass`** |
| `fail` | 任一 check-run 结论为 `failure` / `timed_out` / `cancelled` / `action_required` / `stale` / `startup_failure`，或任一 status 为 `failure` / `error` |
| `pending` | 无失败，但有未完成的 check-run 或 `pending` 的 status |
| `pass` | 总数 > 0，全部完成且结论为 `success` / `neutral` / `skipped` |
| `unavailable` | 查询不可用 |

`pulls`、`check-runs`、`status` 均按 `per_page=100&page=N` 翻页拉全（上限 20 页；PR 按 `number` 去重）。check-runs / commit statuses 翻不满 `total_count`，或 `pulls` 到上限仍满页，按不可用处理（`incomplete ... pagination`），绝不把首页当全集、绝不误判为 `pass`。

## 查询不可用

`gh` 缺失、未登录、网络不可达或 API 报错时：`availability: "unavailable"`，`error` 为原因，`pr_summary: "none"`，`prs: []`，`ci.state: "unavailable"`；`--json` 仍向 stdout 输出合法 JSON，stderr 简述原因，退出码 `3`。本模块与 `status.py` 互不依赖，不可用时不影响本地 `status.py` 独立运行。

## 边界

本模块只提供远端证据。不替代守卫蜂 PASS + 对应 SHA 核对；合并仍由获授权者决定。
