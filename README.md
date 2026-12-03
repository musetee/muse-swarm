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
  <a href="https://musetee.org/muse-swarm/"><img src="https://img.shields.io/badge/%F0%9F%90%9D_LIVE_PLAYGROUND-Interactive_Quota_%26_Swarm_Toy-e05d44?style=for-the-badge" alt="Live Playground: Interactive Quota & Swarm Toy"></a>
  <a href="https://musetee.org/muse-swarm/queen_decision_playground.html"><img src="https://img.shields.io/badge/%F0%9F%8E%9B%EF%B8%8F_DECISION_SANDBOX-Test_Router_%26_Merge_Gate-14b8a6?style=for-the-badge" alt="Queen Decision Sandbox"></a>
  <a href="https://github.com/musetee/musehive"><img src="https://img.shields.io/badge/%F0%9F%8D%AF_COMPANION_UI-musehive_Live_Console-3b82f6?style=for-the-badge" alt="Companion UI: musehive"></a>
</p>

<p align="center">
  <a href="https://musetee.org/muse-swarm/"><b>▶ Live Interactive Playground</b></a> ·
  <a href="https://musetee.org/muse-swarm/queen_decision_playground.html"><b>🎛️ Router &amp; Merge Gate Sandbox</b></a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#core-scripts">Core Scripts</a> ·
  <a href="docs/status-v1.md">Status Contract v1</a> ·
  <a href="docs/benchmarks.md">Benchmarks</a>
</p>

| 🧮 Burn-Pressure Quota Router | 🛡️ Strict Cross-Family Guard | ⚡ Zero-Bloat Architecture |
| --- | --- | --- |
| `route.py` scores live 5h/7d windows against reset countdowns so expiring quota gets spent first while protecting the Queen's lifeline (`EXIT 0 / 3 / 4`). | `verdict.py` blocks same-family self-review across clients and requires a clean `PASS` on the exact `HEAD` commit before merging. | Pure Python 3 standard library + Git worktrees + your existing agent CLIs. Install with one symlink; uninstall by deleting one symlink. |

---

## Interactive Playgrounds (Click to Play — Zero Install)

- **🐝 Swarm & Quota Math Playground**: [**▶ Launch Live (`musetee.org/muse-swarm`)**](https://musetee.org/muse-swarm/) · [Offline HTML](docs/muse_swarm_playground.html)
  - 4-screen interactive walkthrough (EN/ZH toggle, dark/light theme, `← / →` navigation): ① 10-second multi-vendor swarm overview; ② drag 5h/7d sliders & ablate any term in the formula (`min(5h,7d)` / `÷ max(h5,0.25)` / `× 0.15`) to watch 4-hour fast-forward failure modes; ③ 5 one-click scenarios exercising `EXIT 0 / 3 / 4`; ④ hidden cross-client same-family trap drill.
- **🎛️ Queen Decision & Merge-Gate Sandbox**: [**▶ Launch Live Sandbox**](https://musetee.org/muse-swarm/queen_decision_playground.html) · [Offline HTML](docs/queen_decision_playground.html)
  - Configure pool quotas, workers, and guards interactively to preview live `route.py` + `verdict.py` verdicts and generate copy-paste prompts (parity-tested against the real Python scripts on randomized cases via `queen/tests/test_playground_parity.py`).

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

- **Zero external Python dependencies** (when Node.js is installed, the suite automatically runs randomized JS-vs-Python playground parity tests).
- **Human-in-the-loop safety gates**: irreversible or high-risk actions, changing repo visibility / public releases, spending money, or merging without explicit approval always stop for human confirmation; institutional or restricted data must never leave approved boundaries.

## License

MIT — see [LICENSE](LICENSE).
