# 学习助手

**0.1.7** · MCP + Skill · Python + SQLite

把一句学习目标和可选资料变成一条可以持续学习的路径。模型负责查资料、写讲解、安排示例和练习。MCP 保存课程、学习进度和判定记录。

## 开始使用

需要 Python 3.10 或更新版本，以及支持 MCP stdio 的模型客户端。项目运行只使用 Python 标准库。

1. 克隆仓库：`git clone https://github.com/ngwddd/learning-assistant.git`。
2. 按[使用说明](docs/USER-GUIDE.md)中的配置连接 `server.py`，并在支持 Skill 的客户端导入整个 `skill/` 目录。
3. 对模型说一句学习目标。比如「我想学会用表格做一份月度支出汇总，每次能学 15 分钟」。有课本、样例或参考文件时，可以一起提供。
4. 下次说「继续上次的学习」，模型可用 `learning_state` 找回课程和进度。

也可运行 `python -m pip install .`，然后用 `study-path --root <数据目录>` 启动。安装包内包含 JSON Schema 和 Skill。

## Alpha 范围

- 一句话开课，支持可选资料、分阶段路径和首次学习安排。
- 按前置能力派发讲解与练习，支持分级提示、作答复核和术语回看。
- 支持阶段检查、量化观测复算、学习记录和 SQLite 快照。
- 通过模型客户端使用。音频与图片的内容判断由具备相应能力的模型或人工完成。

源码采用 MIT 许可证，见 [LICENSE](LICENSE)。

运行 `python -X utf8 verify_mvp.py`，在隔离数据库中验收。模块职责见[代码结构](docs/COUPLING.md)。

[0.1.7](docs/0.1.7.md) · [0.1.6 试点冻结与部署准备](docs/0.1.6.md) · [0.1.5 阶段六证据与阶段七设计](docs/0.1.5.md) · [0.1.4 阶段六验证起步](docs/0.1.4.md) · [0.1.3 阶段五收尾与阶段六设计](docs/0.1.3.md) · [0.1.2 知识溯源与能力复用](docs/0.1.2.md) · [0.1.1 持续学习与跨模式融合](docs/0.1.1.md) · [0.1 RC2 稳定性说明](docs/RC2-0.1.md) · [0.1.0 记忆与周期实践](docs/PHASE-4.md) · [0.09 RC3 融合验收](docs/RC3-0.09.md) · [0.09 RC2 专项验收](docs/RC2-0.09.md) · [0.09 领域学习与验收](docs/PHASE-3.md) · [0.08 RC2 修复与验收](docs/RC2-0.08.md) · [0.08 工作台与验收](docs/ALPHA-0.0.8.md) · [RC2 0.07 安装与验收](docs/RC2-0.07.md) · [Alpha 0.0.7 本地工程验收](docs/PHASE-1.md) · [Alpha 0.0.6 工程基线与验收记录](docs/baseline.md) · [Alpha 0.0.5 发布说明](docs/ALPHA-0.0.5.md)
