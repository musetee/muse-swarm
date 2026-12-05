<p align="center">
  <img src="docs/assets/readme-hero.svg" alt="muse-swarm — One goal in. Parallel worktrees out. Quota-pressure routing and cross-family review for Claude, Codex, Gemini & Devin." width="1200">
</p>

<h1 align="center">muse-swarm</h1>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">中文</a>
</p>

<p align="center">
  <strong>Give the Queen one goal — it routes Claude, Codex, Gemini &amp; Devin by live 5h/7d quota pressure into isolated Git worktrees and only merges after a cross-family Guard verifies PASS.</strong><br>
  <em>Zero heavy frameworks. Pure Python 3 stdlib, Git worktrees, and auditable local scripts.</em>
</p>

<p align="center">
  <a href="https://swarm.musetee.org/"><img src="https://img.shields.io/badge/%F0%9F%90%9D_LIVE_PLAYGROUND-Interactive_Quota_%26_Swarm_Toy-e05d44?style=for-the-badge" alt="Live Playground: Interactive Quota & Swarm Toy"></a>
  <a href="https://github.com/musetee/musehive"><img src="https://img.shields.io/badge/%F0%9F%8D%AF_COMPANION_UI-musehive_Live_Console-3b82f6?style=for-the-badge" alt="Companion UI: musehive"></a>
</p>

<p align="center">
  <a href="https://swarm.musetee.org/"><b>▶ Live Interactive Playground</b></a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#core-scripts">Core Scripts</a> ·
  <a href="docs/status-v1.md">Status Contract v1</a> ·
  <a href="docs/benchmarks.md">Benchmarks</a>
</p>

| 🔀 Multi-Subscription Pooling & Queen Shield | 🧮 Expiry-Aware Routing (Never Downgrade) | 🛡️ Lean Worktrees & Cross-Family Guard |
| --- | --- | --- |
| Offload heavy coding across Claude, Codex & Devin instead of burning one 4–5× single-vendor bucket; `route.py` shields the Queen with a `0.15×` weight and hard lifeline (`EXIT 3`). | Scores `min(5h, 7d) ÷ max(h5, 0.25)` so soon-to-expire 5h windows get spent first, reroutes on cooldown, and halts cleanly (`EXIT 4`) rather than silently downgrading. | Replaces chat-board context bloat with isolated Git worktrees, host-side test runs, and `verdict.py` cross-family `PASS` gates on `HEAD` to cut rework. |

---

## Interactive Playground (Click to Play — Zero Install)

- **🐝 Swarm & Quota Math Playground**: [**▶ Launch Live (`swarm.musetee.org`)**](https://swarm.musetee.org/) · [Offline HTML](docs/muse_swarm_playground.html)
  - 4-screen interactive walkthrough (EN/ZH toggle, dark/light theme, `← / →` navigation): ① 10-second multi-vendor swarm overview; ② drag 5h/7d sliders & ablate any term in the formula (`min(5h,7d)` / `÷ max(h5,0.25)` / `× 0.15`) to watch 4-hour fast-forward failure modes; ③ 5 one-click scenarios exercising `EXIT 0 / 3 / 4`; ④ hidden cross-client same-family trap drill.

---

## Architecture at a Glance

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
## Quick Start (2 Minutes)

Requirements: Linux / WSL2, Python 3.11+, Git, and any signed-in AI coding CLI (Claude Code, Codex, Devin, Antigravity). For cross-session GitHub Issue handoffs, `gh` CLI authentication is used.

1. **Symlink `queen/` into your client's skills folder** (example for Codex; use `~/.claude/skills` for Claude Code or `~/.gemini/config/skills` for Antigravity):
   ```sh
   mkdir -p ~/.codex/skills
   ln -sT "$PWD/queen" ~/.codex/skills/queen
   ```
   *(For a single Devin project, link `.devin/skills/queen` to `queen/` and verify with `devin skills show queen`.)*

2. **(Optional) Pair with the read-only live console [`musetee/musehive`](https://github.com/musetee/musehive)**:
   - Clone `musehive` into a sibling directory and `route.py` auto-discovers `musehive/scripts/quota.py` for live quota polling.
   - Or pass `--quota-script <path>`, set `MUSEHIVE_QUOTA_SCRIPT`, or run completely offline with `--quota-json <file>`.

3. **Dispatch**: In a fresh agent session, say `"Queen, take over this issue"` or describe the multi-part goal.

4. **Uninstall** (removes only the symlink):
   ```sh
   skill_link="$HOME/.codex/skills/queen"
   if [ -L "$skill_link" ] && [ "$(readlink -f "$skill_link")" = "$(realpath queen)" ]; then
     unlink "$skill_link"
   fi
   ```

---

<a id="core-scripts"></a>
## Core Scripts

| Script | Purpose |
| --- | --- |
| [`queen/scripts/route.py`](queen/scripts/route.py) | Scores enabled safe pools by 5h/7d quota & reset pressure while protecting the Queen (`0` picked / `2` bad config / `3` queen handoff / `4` pool exhausted) |
| [`queen/scripts/gate.py`](queen/scripts/gate.py) / [`wait_gate.py`](queen/scripts/wait_gate.py) | Checks host CPU/memory headroom and concurrency caps before spawning workers |
| [`queen/scripts/run.py`](queen/scripts/run.py) / [`stop.py`](queen/scripts/stop.py) | Runs worker CLIs with timeout & first-output watchdogs, logs `events.jsonl`, and cleanly terminates process groups |
| [`queen/scripts/status.py`](queen/scripts/status.py) | Read-only live job status with PID-reuse detection (`pid_starttime`) and `stalled`/`gone` tracking ([status-v1.md](docs/status-v1.md)) |
| [`queen/scripts/verdict.py`](queen/scripts/verdict.py) | Pre-merge hard gate: requires zero active jobs, a `PASS` guard on the exact `HEAD` SHA, and strict cross-family separation from every worker in the round |

---

## Tests & Safety Boundaries

```sh
python3 -m unittest discover -s queen/tests -v
```

- **Zero external Python dependencies** (pure Python 3 standard library).
- **Human-in-the-loop safety gates**: irreversible or high-risk actions, changing repo visibility / public releases, spending money, or merging without explicit approval always stop for human confirmation; institutional or restricted data must never leave approved boundaries.

---

## FAQ

### Does the Queen have to be Antigravity (AGY)? Can another AI play the Queen?

No — any agent CLI that can run shell scripts (**Antigravity, Claude Code, Codex, Devin**) can be the Queen. The orchestration protocol (`queen/SKILL.md`), Git worktree isolation, cross-family merge gate (`verdict.py`), and GitHub Issue handoff are completely client-agnostic. We currently run Antigravity as our default Queen (which is why `route.py` applies the `0.15` AGY shield and `queen_health()` lifeline check to `agy_gemini` by default); switching the Queen to another client only requires pointing that lifeline check to your chosen pool.

### How is `muse-swarm` different from Antigravity's built-in `/swarm` or Claude Agent Teams?

They are **complementary**, not mutually exclusive — `muse-swarm` sits one lightweight layer above single-vendor swarms:

- **Multi-subscription pooling & Queen shield vs. single-vendor bucket**: Native `/swarm` and Claude Agent Teams burn inside one provider's quota (typically 4–5× faster in parallel). `muse-swarm` pools **all** your existing subscriptions (Claude, Codex, AGY, Devin), applies a `0.15×` shield + lifeline (`EXIT 3`) to protect the Queen's own quota, and spends soon-to-expire 5h/7d windows first via `min(5h, 7d) ÷ max(h5, 0.25)`, automatically rerouting on cooldown (5% by default).
- **Lean worktrees vs. chat-board context bloat**: Instead of multiple agents snowballing tokens over a shared message board, each worker runs in an isolated Git worktree with scoped files and acceptance commands, while heavy regression suites stay on host scripts—cutting context waste and rework loops.
- **Strict cross-family verification**: Single-vendor swarms usually review code with the same model family. `verdict.py` uses `resolve_family()` to look through client wrappers (catching hidden same-family pairs such as `Claude CLI` + `AGY Opus`, or `AGY Gemini` + Devin's default Gemini model) so no model ever grades its own homework.
- **Never downgrade + cross-session handoff**: When the Queen approaches its lifeline (`EXIT 3`) or all safe pools run dry (`EXIT 4`), dispatch halts cleanly instead of silently falling back to a weak model. Progress lives in one GitHub Issue so any fresh session—even on another client—can take over seamlessly.
- **Complementary by design**: When a task genuinely benefits from tight parallel edits across 2–4 disjoint folders, the Queen can still spin up native `/swarm` on demand.

## License

MIT — see [LICENSE](LICENSE).
