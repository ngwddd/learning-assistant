# 学习助手 · Learning Assistant

把一句学习目标和可选资料变成一条可以边学边调整的路径。比如「我想学会用表格汇总每月开支，每次有 15 分钟」。助手可以据此安排第一课，记录你独立完成了哪些练习，并在下次打开时接着教。

Turn a learning goal and optional materials into a path you can adjust as you go. Try “I want to summarize my monthly spending in a spreadsheet. I have 15 minutes per session.” The assistant can plan your first lesson, track which exercises you completed independently, and pick up where you left off.

[0.3.0 · 领域学习证据与七日复测 / Domain evidence and delayed assessment](https://github.com/ngwddd/learning-assistant/releases/tag/v0.3.0) · [MIT License](LICENSE)

0.2 改善工作区重复打开的开销，并验证与 0.1.9 的双向快照恢复。Version 0.2 reduces repeated workspace initialization and verifies snapshot recovery in both directions with 0.1.9.

在课程中选择「开始或继续节点训练」，可先读讲解、闭卷回忆，或直接用新题独立尝试。Open a course and select the node training action to study a worked example, recall the idea, or try a fresh exercise independently.

在课程节点选择「独立专项测评」可保存作答、交卷、查看评分并申请复核。「视频与主动回忆」提供可选的官方资源及文字学习入口。

At a course node, open an independent assessment to save answers, submit, review marks or appeal. Video and recall activities offer optional publisher links and a text alternative.

## 学习体验 · What you can do

| 功能 | How it works |
|---|---|
| **自动、了解与探索** · 自动根据需求选入口；了解直接答题；探索提供主题导览和追问分支。 | **Auto, Answer and Explore.** Auto picks an entry point, Answer handles a single question, and Explore opens a topic with follow-up branches. |
| **系统学习** · 从目标生成分阶段课程，按先修关系学习讲解、做练习、用提示，并在阶段末检查掌握情况。 | **Take a course.** Follow prerequisite-aware lessons and exercises, request hints, and check progress at each milestone. |
| **调整路径** · 学完前两章后，可以要求「第三章多做项目」。先预览差异，再应用调整；仍适用的学习记录会保留。 | **Replan as you learn.** After two chapters, ask for more projects in chapter three. Preview the changes and carry forward evidence that still applies. |
| **按领域练习** · 数学节点可以提交推导和反例，编程节点记录实现和边界测试，实践节点记录活动与恢复情况。 | **Practise by domain.** Submit derivations and counterexamples in maths, implementations and boundary tests in programming, or activity and recovery observations in practical training. |
| **持续复习** · 用主动回忆和间隔复习巩固记忆，在今日任务中安排课程复测与周期实践。 | **Keep learning.** Use active recall and spaced review, with course retests and recurring practice in your daily agenda. |

## 开始使用 · Quick start

需要 Python 3.10 或更新版本。运行时仅使用 Python 标准库。两种入口共享学习服务，课程、作答、复核和进度保存在工作区的 SQLite 数据库中。

Requires Python 3.10 or later and uses only the Python standard library at runtime. Both interfaces use the same learning services. Each workspace stores its courses, answers, reviews and progress in SQLite.

```sh
git clone https://github.com/ngwddd/learning-assistant.git
cd learning-assistant
python -m pip install .
```

### 模型客户端 · MCP + Skill

在支持 MCP stdio 的客户端中，将启动命令设为 `study-path`，参数设为 `--root` 和工作区的绝对路径。若客户端支持 Skill，导入整个 `skill/` 目录，包括 `references/`。告诉模型你的目标，下次使用同一工作区说「继续上次的学习」即可。也可以直接通过 Python 启动 `server.py`。[客户端配置示例](docs/USER-GUIDE.md)

In an MCP stdio client, set the command to `study-path` and pass `--root` followed by the absolute path to your workspace. If the client supports Skills, import the entire `skill/` directory, including `references/`. Give the model your goal. Next time, use the same workspace and ask it to resume. You can also launch `server.py` directly with Python. [Client configuration example (Chinese)](docs/USER-GUIDE.md)

### 本地浏览器 · Local web workspace

设置 `STUDY_WEB_CLIENTS`，值为工作区名称到独立访问令牌的 JSON 映射；每个令牌使用至少 32 个字符的随机 ASCII 字符串。默认模型供应商为 DeepSeek，将 `DEEPSEEK_API_KEY` 配在服务端环境中。启动后在浏览器打开本地地址，使用对应的工作区令牌连接。

Set `STUDY_WEB_CLIENTS` to a JSON object mapping workspace names to distinct random ASCII tokens of at least 32 characters each. For the default DeepSeek provider, set `DEEPSEEK_API_KEY` in the server environment. Start the server, open the local address in your browser, and connect with your workspace token.

```sh
study-path-http --root ./workspaces
```

[打开本地工作台 · Open local workspace](http://127.0.0.1:8770/)

### 独立 Web · Hosted Web


使用原版 UI 和 Python 服务，通过 Railway 或 Render 提供 HTTPS。托管步骤、持久卷、密钥和回滚见部署手册。Host the original UI and Python service on Railway or Render. [部署手册 · Deployment guide](docs/DEPLOYMENT.md)

[打开私有测试站 · Open the private preview](https://learning-assistant-production-1e109be9.up.railway.app/)

## 验证与适用范围 · Verification and scope

在源码目录运行下列命令，可在临时数据库中验证 MCP、课程流程、恢复和学习示例。0.1.7 基线已通过 241 项自动化测试和 8 套验收，真实 DeepSeek 已验证课程生成与固定题复核。真人学习者的 24 小时及 7 天保持率、真实远端部署的恢复能力仍待实测。音频和图片的内容评价需要相应模型或人工复核。

Run the command below from the source checkout to check the MCP interface, course workflow, recovery and examples against temporary databases. The 0.1.7 baseline passed 241 automated tests and eight acceptance suites. Live DeepSeek calls covered course generation and review of a fixed exercise. Learner retention at 24 hours and seven days, and recovery on a real remote deployment, still await field testing. Audio and image assessment requires a capable model or human review.

```sh
python -X utf8 verify_mvp.py
```

[代码结构 · Architecture (中文)](docs/COUPLING.md) · [版本说明 · Release notes](docs/0.3.0.md) · [历次发布 · Release history](https://github.com/ngwddd/learning-assistant/releases)

<details>
<summary>版本文档索引 · Version documentation index (中文)</summary>

[0.1.7](docs/0.1.7.md) · [0.1.6](docs/0.1.6.md) · [0.1.5](docs/0.1.5.md) · [0.1.4](docs/0.1.4.md) · [0.1.3](docs/0.1.3.md) · [0.1.2](docs/0.1.2.md) · [0.1.1](docs/0.1.1.md) · [0.1](docs/RC2-0.1.md) · [0.1.0](docs/PHASE-4.md) · [0.09](docs/RC3-0.09.md) · [0.09](docs/RC2-0.09.md) · [0.09](docs/PHASE-3.md) · [0.08](docs/RC2-0.08.md) · [0.08](docs/ALPHA-0.0.8.md) · [RC2](docs/RC2-0.07.md) · [Alpha](docs/PHASE-1.md) · [Alpha](docs/baseline.md) · [Alpha](docs/ALPHA-0.0.5.md)

</details>
