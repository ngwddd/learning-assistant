# 学习助手 · Learning Assistant

**从一个学习目标开始，跟着讲解、例题和练习学下去。**

**Turn a learning goal into a path with lessons, worked examples, and practice.**

[简体中文](#简体中文) · [English](#english) · [私有体验站 / Private preview](https://learning-assistant-production-1e109be9.up.railway.app/) · [版本发布 / Releases](https://github.com/ngwddd/learning-assistant/releases) · [MIT](LICENSE)

## 简体中文

试试「我想从零学数据库，每次有 15 分钟」。你可以补充自己的笔记，让学习助手先讲表、行和列，再用一个完整的例子带你做第一道题。下次打开同一工作区，可以从上次的进度继续。

| 学习方式 | 适合用来做什么 |
| --- | --- |
| 自动 | 从输入判断适合的学习方式，意图不明确时由你选择。 |
| 了解 | 解释一个具体问题，读完可以继续追问。 |
| 探索 | 看一个主题的导览，从感兴趣的分支深入。 |
| 学会 | 生成分阶段课程。先读讲解、看例子，再作答、看反馈。可以预览并调整后续章节。 |
| 记住 | 从已有讲解或当前主题生成选择题，逐题核对，完成后可以再测一次。 |

### 开始使用

- **网页体验**需要已有账号或工作区凭据。 [打开私有体验站](https://learning-assistant-production-1e109be9.up.railway.app/)
- **本地网页**需要 Python 3.10 或更高版本。安装后配置工作区令牌与服务端模型密钥，再运行下方命令。
- **MCP + Skill**适用于支持 MCP stdio 的模型客户端。启动命令用 `study-path`，传入 `--root` 和工作区绝对路径。客户端支持 Skill 时，导入整个 [`skill/`](skill/) 目录。 [客户端配置](docs/USER-GUIDE.md)

本地网页需要 `STUDY_WEB_CLIENTS`，其值为工作区名称到独立访问令牌的 JSON 映射。每个令牌使用至少 32 个随机 ASCII 字符。默认模型供应商为 DeepSeek，在服务端环境设置 `DEEPSEEK_API_KEY`。使用工作区令牌连接网页。

## English

Try “I want to learn databases from scratch. I have 15 minutes per session.” Add your notes if you have them. Learning Assistant can explain tables, rows, and columns, walk through an example, and give you a first exercise. Open the same workspace to pick up where you left off.

| Mode | What it does |
| --- | --- |
| Auto | Routes your request and asks you to choose when your intent is unclear. |
| Understand | Answers a specific question and lets you ask follow-ups. |
| Explore | Maps a topic and lets you follow the branches that interest you. |
| Learn | Builds a course with explanations, examples, practice, and feedback. You can preview changes to later chapters. |
| Review | Builds multiple-choice questions from the topic or a saved explanation. Check each answer and retry the completed quiz. |

### Get started

- **Private web preview** requires an existing account or workspace credential. [Open the preview](https://learning-assistant-production-1e109be9.up.railway.app/)
- **Local web workspace** requires Python 3.10 or later. Install the package, configure a workspace token and a server-side model key, then use the commands below.
- **MCP + Skill** works with MCP stdio clients. Use `study-path` with `--root` and an absolute workspace path. If the client supports Skills, import the full [`skill/`](skill/) directory. [Client setup (Chinese)](docs/USER-GUIDE.md)

Set `STUDY_WEB_CLIENTS` to a JSON object that maps each workspace name to a distinct random ASCII token of at least 32 characters. For the default DeepSeek provider, set `DEEPSEEK_API_KEY` in the server environment. Use your workspace token to connect in the browser.

## 本地安装 · Local install

```sh
git clone https://github.com/ngwddd/learning-assistant.git
cd learning-assistant
git checkout v0.4.3
python -m pip install .
study-path-http --root ./workspaces
```

[打开本地工作台 / Open the local workspace](http://127.0.0.1:8770/)

维护候选版见 [V0.4.4 RC2 整改与验收记录](docs/0.4.4-rc2.md) 和 [RC1 历史追踪](docs/0.4.4-rc1.md)。
目标版本的维护命令和正式发布验收见 [V0.4.4 发布准备记录](docs/0.4.4.md)。

See the [V0.4.4 RC2 maintenance and verification notes](docs/0.4.4-rc2.md) and the [RC1 findings register](docs/0.4.4-rc1.md).
V0.4.5 的维修进度、回归范围和正式版放行条件见 [V0.4.5 RC2](docs/0.4.5-rc2.md)。 / See [V0.4.5 RC2](docs/0.4.5-rc2.md) for the maintenance changes, regression scope and stable-release gates.
See the [V0.4.4 release readiness notes](docs/0.4.4.md) for maintenance commands and stable-release gates.

网页和 MCP 共用学习服务，每个工作区通过 SQLite 保存课程、作答和进度。独立托管可用 Railway 或 Render。 [部署手册](docs/DEPLOYMENT.md) · [代码结构](docs/COUPLING.md)

The web and MCP interfaces share learning services. Each workspace stores its courses, answers, and progress in SQLite. Railway and Render are supported deployment targets. [Deployment guide (Chinese)](docs/DEPLOYMENT.md) · [Architecture (Chinese)](docs/COUPLING.md)

## 验证与版本 · Verification and releases

在源码目录运行统一验收，覆盖 MCP、学习流程和数据库恢复。

Run the acceptance suites from the source checkout to verify MCP, the learning workflow, and database recovery.

```sh
python -X utf8 verify_mvp.py
```

私有 HTTPS 站点使用独立工作区登录。桌面与移动布局按可用宽度切换，浏览器听写受设备支持和权限影响。公开发布记录包含各版本的变更、制品和已知限制。 [V0.4.4 RC1 部署修订](https://github.com/ngwddd/learning-assistant/releases/tag/v0.4.4-rc1.post1) · [全部版本](https://github.com/ngwddd/learning-assistant/releases)

The private HTTPS site uses workspace sign-in. The layout adapts to available width, and dictation depends on browser support and microphone permission. Release pages list version-specific changes, artifacts, and known limitations. [V0.4.4 RC1 deployment revision](https://github.com/ngwddd/learning-assistant/releases/tag/v0.4.4-rc1.post1) · [Release history](https://github.com/ngwddd/learning-assistant/releases)
