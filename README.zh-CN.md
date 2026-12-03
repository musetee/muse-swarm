<p align="center">
  <img src="docs/assets/readme-hero.svg" alt="muse-swarm — One goal in. Parallel worktrees out. Quota-pressure routing and cross-family review for Claude, Codex, Gemini & Devin." width="1200">
</p>

<h1 align="center">muse-swarm</h1>

<p align="center">
  <a href="README.md">English</a> · <b>中文</b>
</p>

<p align="center">
  <strong>给蜂后交代一次目标，它按实时 5h/7d 额度动态调度多厂家 AI 在独立 Git worktree 中并行写码，并强制异家族守卫独立验收通过才合并。</strong><br>
  <em>零庞杂重框架 · 纯 Python 3 标准库 + Git worktree + 可审计极简脚本（Claude · Codex · Gemini · Devin）。</em>
</p>

<p align="center">
  <a href="https://swarm.musetee.org/"><img src="https://img.shields.io/badge/%F0%9F%90%9D_LIVE_PLAYGROUND-Interactive_Quota_%26_Swarm_Toy-e05d44?style=for-the-badge" alt="Live Playground: Interactive Quota & Swarm Toy"></a>
  <a href="https://swarm.musetee.org/queen_decision_playground.html"><img src="https://img.shields.io/badge/%F0%9F%8E%9B%EF%B8%8F_DECISION_SANDBOX-Test_Router_%26_Merge_Gate-14b8a6?style=for-the-badge" alt="Queen Decision Sandbox"></a>
  <a href="https://github.com/musetee/musehive"><img src="https://img.shields.io/badge/%F0%9F%8D%AF_COMPANION_UI-musehive_Live_Console-3b82f6?style=for-the-badge" alt="Companion UI: musehive"></a>
</p>

<p align="center">
  <a href="https://swarm.musetee.org/"><b>▶ 在线体验原理沙盒</b></a> ·
  <a href="https://swarm.musetee.org/queen_decision_playground.html"><b>🎛️ 路由与合并闸模拟器</b></a> ·
  <a href="#quick-start">快速上手</a> ·
  <a href="#scripts">核心脚本</a> ·
  <a href="docs/status-v1.md">状态契约 v1</a> ·
  <a href="docs/benchmarks.md">实测基准</a>
</p>

| 🧮 额度过期压力路由 | 🛡️ 跨家族防同源合并闸 | ⚡ 零重框架极简脚本 |
| --- | --- | --- |
| `route.py` 按实时 5h/7d 余量与重置倒计时自动挑最划算的模型池，守住蜂后保命线（`EXIT 0 / 3 / 4`）。 | `verdict.py` 拦截所有跨客户端隐性同源，要求异家族守卫在目标 `HEAD` 上复跑实测 `PASS` 才放行合并。 | 纯 Python 标准库 + Git worktree + 原生 CLI；装一个软链就能用，卸载只删一条软链。 |

---

## Interactive Playgrounds（点击即玩，零安装）

- **🐝 蜂群选池数学原理互动玩具**：[**▶ 打开在线交互页 (`swarm.musetee.org`)**](https://swarm.musetee.org/) · [本地源码](docs/muse_swarm_playground.html)
  - 16:9 四屏交互演示（中英双语、明暗主题、`← / →` 翻页）：① 10 秒看懂多厂家 AI 蜂群协作；② 拖拽 5h/7d 水位与倒计时、一键做公式消融实验（拆掉 `min(5h,7d)` / `÷ max(h5,0.25)` / `× 0.15` 看 4 小时快进翻车现场）；③ 5 套一键剧本跑通 `EXIT 0 / 3 / 4`；④ 跨家族防同源演练。
- **🎛️ 蜂后决策与合并闸沙盒**：[**▶ 打开在线模拟器**](https://swarm.musetee.org/queen_decision_playground.html) · [本地源码](docs/queen_decision_playground.html)
  - 自由摆放通道额度、工蜂与守卫蜂，实时预览 `route.py` 与 `verdict.py` 裁定并生成可复制提示词（由 `queen/tests/test_playground_parity.py` 与真实 Python 脚本做随机对拍，保证零漂移）。

---

## 架构一览

```mermaid
flowchart LR
    U["User Goal / Issue"] --> Q["Queen (queen/SKILL.md)"]
    Q --> R["route.py + gate.py\n(5h/7d Quota & Load Gate)"]
    R --> W1["Worker 1\n(worktree A · Family X)"]
    R --> W2["Worker 2\n(worktree B · Family Y)"]
    W1 --> G["Cross-Family Guard\n(--exclude-family X,Y)"]
    W2 --> G
    G --> V["verdict.py\n(HEAD SHA + PASS + Cross-Vendor)"]
    V --> M["Verified Delivery / Merge"]
    Q -. "events.jsonl" .-> H["musehive\n(Read-Only Live Cockpit)"]
```

---

<a id="quick-start"></a>
## 快速上手（2 分钟）

运行环境：Linux / WSL2、Python 3.11+、Git、任意已登录的 AI 编程 CLI（Claude Code / Codex / Devin / Antigravity）。使用 GitHub Issue 跨会话接手时需已登录 `gh`。

1. **链接 `queen/` 技能目录到你的客户端**（以 Codex 为例，Claude 为 `~/.claude/skills`，Antigravity 为 `~/.gemini/config/skills`）：
   ```sh
   mkdir -p ~/.codex/skills
   ln -sT "$PWD/queen" ~/.codex/skills/queen
   ```
   *(Devin 单项目使用：在项目下建 `.devin/skills/queen` 软链到本仓 `queen/`，用 `devin skills show queen` 验证。)*

2. **（可选）搭配只读可视化控制台 [`musetee/musehive`](https://github.com/musetee/musehive)**：
   - 把 `musehive` 克隆到相邻目录时，`route.py` 会自动发现 `musehive/scripts/quota.py` 读取实时额度；
   - 也可通过 `--quota-script <path>`、环境变量 `MUSEHIVE_QUOTA_SCRIPT`，或离线 `--quota-json <file>` 独立运行。

3. **开始派工**：在新会话里说 `蜂后，接手这个 issue` 或直接交代目标。

4. **一键卸载**（只删软链，零残留）：
   ```sh
   skill_link="$HOME/.codex/skills/queen"
   if [ -L "$skill_link" ] && [ "$(readlink -f "$skill_link")" = "$(realpath queen)" ]; then
     unlink "$skill_link"
   fi
   ```

---

<a id="scripts"></a>
## 核心脚本

| 脚本 | 职责 |
| --- | --- |
| [`queen/scripts/route.py`](queen/scripts/route.py) | 按 5h/7d 额度与安全模型池评分选池，保护蜂后保命线（`0` 命中 / `2` 配置错 / `3` 蜂后交接 / `4` 全池耗尽停损） |
| [`queen/scripts/gate.py`](queen/scripts/gate.py) / [`wait_gate.py`](queen/scripts/wait_gate.py) | 派工前核查宿主机 CPU/内存负载与并发上限 |
| [`queen/scripts/run.py`](queen/scripts/run.py) / [`stop.py`](queen/scripts/stop.py) | 启动带超时/首输出看门狗的工蜂进程并记录 `events.jsonl`；安全终止整组子进程 |
| [`queen/scripts/status.py`](queen/scripts/status.py) | 只读查询全部任务状态（含 PID 复用检测与 `stalled`/`gone` 识别，详见 [status-v1.md](docs/status-v1.md)） |
| [`queen/scripts/verdict.py`](queen/scripts/verdict.py) | 合并前硬闸：校验无活跃任务、目标 `HEAD` 守卫 `PASS`、守卫与本轮全部工蜂严格异家族 |

---

## 测试与安全边界

```sh
python3 -m unittest discover -s queen/tests -v
```

- **零外部 Python 依赖**（装有 Node.js 时自动加跑沙盒 JS 规则对拍测试）。
- **硬安全边界**：不可逆操作、公开/发布、花钱或未经明确授权合并主线一律停下交回用户确认；机构/受控敏感数据严禁上传至未授权第三方云。

---

## 常见问题（FAQ）

### 一定要用 Antigravity (AGY) 当蜂后吗？其他 AI 可以吗？

不一定。`muse-swarm` 的核心协议（`queen/SKILL.md`）、Git worktree 隔离、跨家族合并闸（`verdict.py`）和 GitHub Issue 接手机制都是**客户端无关**的——**Antigravity、Claude Code、Codex、Devin** 只要能运行本地脚本，都可以担任蜂后。我们日常主力用 AGY 跑蜂后，因此 `route.py` 默认给 AGY 配了 `×0.15` 保护盾和 `queen_health()` 保命线；换成别的客户端当蜂后时，只需把保命线监控的池 ID 对应改掉即可。

### 这和 Antigravity 原生 `/swarm` 或 Claude 团队模式（Agent Teams）有什么区别？

不是替代关系，而是更上一层的**轻量跨厂商调度**，两者**互补**：

- **跨厂商额度池化 vs 单厂商额度桶**：原生 `/swarm` 和 Claude Agent Teams 都锁在单一厂商自己的额度里（多 Agent 并行消耗约 4–5 倍）；`muse-swarm` 把你已订阅的 Claude、Codex、AGY、Devin 统一池化，按 `min(5h, 7d) ÷ max(h5, 0.25)` 优先吃净快过期的额度，一家撞 5% 冷却线自动无缝切到另一家。
- **强制跨家族独立验收**：单厂商多 Agent 容易“同家族自己审自己”；`verdict.py` 用 `resolve_family()` 穿透客户端外壳识别底层模型家族（连 `Claude CLI` + `AGY Opus`、`AGY Gemini` + `Devin 默认档` 这类隐性同源都能抓出来拦截），确保写码与验收严格异源。
- **宁停不降智 + 跨会话/跨厂商接手**：触及蜂后保命线（`EXIT 3`）或全安全池耗尽（`EXIT 4`）立即存档收口，绝不悄悄换弱模型硬跑返工；所有进度记在同一个 GitHub Issue，随时可换另一家客户端开新会话无缝接手。
- **按需互补**：遇到 2–4 个互不冲突目录需要高频紧密并行时，蜂后照样可以按需拉起 AGY 原生 `/swarm`。

## License

MIT — see [LICENSE](LICENSE).
