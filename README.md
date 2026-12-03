# muse-swarm

## 交互式原理沙盒（Start Here）

- **蜂群选池数学原理互动玩具**：[docs/muse_swarm_playground.html](docs/muse_swarm_playground.html)
  - 16:9 极简 4 屏分页（默认英文，右上角一键切换中英双语、滚动全览与明暗主题，支持 `← / →` 翻页）：① **10 秒看懂什么是多厂家 AI 蜂群**（老板派单 → 蜂后调度不同厂家 AI 并行干活 → 异家族守卫独立验收，支持分步动画演示）；② **30 秒公式直觉动画**（画布直接拖 5h/7d 水位与重置倒计时，一键拆掉 `min(5h,7d)` / `÷ max(h5,0.25)` / `× 0.15` 任意一块公式，播放 4 小时快进亲眼看浪费与翻车）；③ **流动 SVG 选池流水线**（5 个一键剧本演示 `EXIT 0/3/4` 与源码节点透视）；④ **跨家族防同源演练 & 硬阈值速查表**。
- **蜂后决策沙盒**：[docs/queen_decision_playground.html](docs/queen_decision_playground.html)
  - 自己摆场景：拖各通道额度、摆工蜂和守卫蜂，实时看 `route.py` 选谁、`verdict.py` 放不放行，并生成可直接贴给智能体的提示词。
  - 页面里的规则是脚本的移植，由 `queen/tests/test_playground_parity.py` 拿随机场景和真实脚本对拍；改了路由或合并闸规则而测试变红时，把同样的改动移植进页面的 `<script id="core">`。

## 我为什么设计 muse-swarm

我希望把一项科研或开发任务交代一次，几只工蜂就能分头做。交付时，我能看到每块改了什么、谁复核过、结果能不能复现。中途关掉会话，下一位蜂后也能从项目记录接手，省下我重新讲背景、转述进度的时间。

**第一性原理决定要解决什么。** 工蜂同时写代码，需要各自的工作目录，Git worktree 已经能提供。两块工作如果要改同一段代码，蜂后仍要把它们合在一起做，或排出先后。复核需要明确的对象和判据，就给新的会话一个提交号和可复跑的验收条件。接手需要知道做到哪一步，就把提交、复核结果和待办留在同一个项目 issue 里。

**奥卡姆剃刀决定留下什么。** 每加一个组件，我先问：“拿掉它，哪件事会做不到，或者哪个已知故障会重现？” 并发过高曾让机器卡住，所以蜂后保留一个短脚本，在派工前读取实际负载。启动工蜂已有厂商客户端可用；技能本身只需链接一个目录，卸载时移除这个链接。以后要加功能，也从实际任务遇到的问题出发，选足以解决它的最小改动。

## 安装与使用

`queen/` 是一个可单独使用的蜂后技能。运行环境为 Linux / WSL2、Python 3.11+、Git 和用户选定的智能体客户端（如 Claude Code、Codex、Devin、Antigravity）。使用 GitHub issue 跨会话交接时，还需要能读写目标仓库的 `gh` 授权。

- **实时额度与可视化面板（可选配套）**：配合只读前端控制台 [`musetee/musehive`](https://github.com/musetee/musehive) 使用时，`route.py` 会自动探测相邻目录的 `musehive/scripts/quota.py`（也可用 `--quota-script`、环境变量 `MUSEHIVE_QUOTA_SCRIPT`，或离线 `--quota-json <file>` 独立运行）。

在仓库根目录，为需要的客户端创建一个链接。下面以 Codex 为例，Claude 可使用 `~/.claude/skills`。同名入口已存在时，先检查它指向哪个技能。

```sh
mkdir -p ~/.codex/skills
ln -sT "$PWD/queen" ~/.codex/skills/queen
```

只在一个 Devin 项目中使用时，在该项目下创建 `.devin/skills/`，把其中的 `queen` 链接到本仓库的 `queen/`。运行 `devin skills show queen` 可检查客户端识别到的技能。卸载同样只移除这个链接。

在新会话说“蜂后，接手这个 issue”，或给出要拆分的任务。卸载时在同一仓库根目录运行：

```sh
skill_link="$HOME/.codex/skills/queen"
if [ -L "$skill_link" ] && [ "$(readlink -f "$skill_link")" = "$(realpath queen)" ]; then
  unlink "$skill_link"
fi
```

## 运行测试

零外部 Python 依赖（标准库即可；如本机装有 Node.js 会自动加跑沙盒规则对拍测试）：

```sh
python3 -m unittest discover -s queen/tests -v
```

## 安全与合并边界

- **跨家族复核**：合并前由 `queen/scripts/verdict.py` 校验守卫蜂 `PASS` 且与本轮全部工蜂来自不同模型家族。
- **人类拍板边界**：涉及不可逆高风险操作、修改可见性/对外发布、花钱或未经明确授权合并主线时停下交回用户确认；机构/受控敏感数据不得外传至未授权第三方云。

[状态契约 v1](docs/status-v1.md) · [模型与引擎实测对比](docs/benchmarks.md) · [配套只读蜂巢控制台 musehive](https://github.com/musetee/musehive)
