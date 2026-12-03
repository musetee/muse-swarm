# `muse-swarm` 发布文案与视频简介（中英双语）

## 零、推荐视频标题与标签（标 ★ 为首选）

### YouTube 英文标题

1. **★ 综合最稳**：`I Built a Lightweight Multi-AI Coding Swarm on Antigravity (Claude + Codex + Gemini + Devin)`
2. **数学省额度钩子版**：`One Simple Math Formula to Orchestrate Claude, Codex & Gemini Without Wasting Quota (muse-swarm)`
3. **轻量化反重框架版**：`No Heavy Frameworks: Orchestrating a Self-Regulating AI Swarm on Antigravity in 2 Minutes`

**YouTube Tags**：`Antigravity, AI Agents, Claude, Codex, Gemini, Devin, AI Coding Swarm, Multi-Agent, Developer Tools`

### B站 中文标题

1. **★ 综合最稳**：`用一道数学公式让 Claude、Codex、Gemini 组成“AI蜂群”自动干活！基于 Antigravity 的极简多模型调度系统 muse-swarm`
2. **省额度/防踩坑钩子版**：`还在手动切 AI 额度？我用一道公式做了套轻量“AI蜂群”：自动吃净快过期额度，绝不让 AI 自己审自己！`
3. **极客干脆版**：`拒绝庞杂重框架！2分钟看懂我在 Antigravity 上搭的轻量多厂家 AI 蜂群（含可交互原理沙盒）`

**B站分区 & 标签**：科技 → 计算机技术 / 软件应用；标签：`AI编程`、`Antigravity`、`Claude`、`Codex`、`Gemini`、`多Agent`、`开源项目`

---

## 一、极致一句话版（封面副标 / 置顶评论 / 推文）

### 中文版

> `muse-swarm` 是一套跑在 Antigravity 上的极简多厂家 AI 蜂群系统：蜂后用一道“额度过期压力”公式动态调度 Claude、Codex、Gemini、Devin 并行写码并强制跨家族独立验收——灵感汲取自 AGY 原生 Swarm、土豆姐（Poteto）的隔夜值守技能组以及 Orca 等调度实践，但拒绝照搬庞杂重框架，按奥卡姆剃刀把一切做到了极致的轻量化。

### English Version

> `muse-swarm` is a lightweight multi-vendor AI coding swarm built on Antigravity—using a single burn-pressure quota formula to orchestrate Claude, Codex, Gemini, and Devin in parallel with strict cross-family review; inspired by AGY's native Swarm, Poteto's overnight autopilot skills, and schedulers like Orca, yet intentionally stripped of heavy orchestration bloat down to the minimal scripts that actually solve real problems.

---

## 二、YouTube / B站 / 小红书 完整简介（直接复制）

### 中文版

```text
只需要给蜂后（Queen）交代一次任务，muse-swarm 就会按各家 AI 的实时 5h/7d 额度余量，通过一道“过期压力”公式自动挑选最划算的模型池（Claude / Codex / Gemini / Devin），派工蜂在各自独立的 Git worktree 里并行写代码，最后强制换另一家异家族 AI 独立验收、全绿才合并。

关于设计灵感与取舍：
这套系统借鉴了 AGY 原生 swarm 技能、土豆姐（Poteto）的隔夜无人值守技能组，以及社区里关于 Orca 等多 Agent 调度系统的几篇分享。但我们没有照抄或引入庞大复杂的多层编排框架，而是遵循轻量化与奥卡姆剃刀原则——只保留解决真实痛点的几个短脚本（额度路由、并发负载闸、跨家族合并闸与 GitHub issue 断线交接），零额外后台服务，装上就能跑。

🔗 离线互动原理沙盒 & 源码：https://github.com/musetee/muse-swarm

⏱️ 视频章节：
00:00 开场 —— 基于 Antigravity 的多厂家 AI 蜂群
00:06 什么是 muse-swarm？（蜂后、工蜂、侦察蜂与守卫蜂）
00:26 额度过期压力数学公式
00:45 消融实验 1：拆掉“距重置小时数”会浪费多少额度？
00:59 消融实验 2：拆掉短板 min(5h, 7d) 撞穿周限额
01:11 消融实验 3：拆掉 0.15 保护盾导致蜂后见底停机
01:31 完整选池流水线与 4 道硬闸（EXIT 0 / 3 / 4）
01:51 防“自己审自己”：拦截跨客户端隐性同源陷阱
02:10 结语 & 离线互动沙盒体验
```

### English Version

```text
Give one goal to the Queen, and muse-swarm scores live 5h/7d quotas with a simple burn-pressure formula to dispatch Claude, Codex, Gemini, and Devin in parallel across isolated Git worktrees—enforcing a strict cross-family Guard so no AI ever grades its own homework.

Inspiration & Philosophy:
Built on Antigravity (AGY) and inspired by AGY's native swarm skill, Poteto's overnight autopilot workflow, and community posts around schedulers like Orca. Rather than cloning a heavy, sprawling orchestration platform, we deliberately took a lightweight, Occam's-razor approach—keeping only a handful of small, auditable scripts (quota router, host load gate, cross-family merge gate, and GitHub issue handoff) with zero heavy infrastructure.

🔗 Interactive offline playground & repo: https://github.com/musetee/muse-swarm

⏱️ Chapters:
00:00 Intro — Multi-Vendor AI Swarm on Antigravity
00:06 What Is muse-swarm? (Queen, Workers, Scout & Guard)
00:26 The Burn-Pressure Quota Formula
00:45 Ablation 1: What Happens Without the Reset Timer?
00:59 Ablation 2: The Weekly Bottleneck Trap
01:11 Ablation 3: Protecting the Queen's Reserve
01:31 4 Hard Safety Gates & Exit Codes (EXIT 0 / 3 / 4)
01:51 Anti-Self-Review: Catching Hidden Same-Family Traps
02:10 Try the Interactive Playground
```
