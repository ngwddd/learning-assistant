# Phase 0 工程基线 · Alpha 0.0.6

**结论：Phase 0 Baseline Gate 通过。** 冻结基线为 `v0.0.5-alpha` 的 `4ed2f671211c619a36075ef45cbbfca2af324299`。Alpha 0.0.6 将资产核查、回归数据和架构决策纳入同一仓库，作为后续 Core 拆分的验收起点。[冻结标签](https://github.com/ngwddd/learning-assistant/tree/v0.0.5-alpha)

## 资产与验收

| 资产 | 核查结果 |
| --- | --- |
| 发布资产 | 旧标签保留。MIT 许可证、源码和安装命令有效，Schema 和 Skill 随 Python 安装包分发。 |
| 接口 | MCP stdio 原有 42 个工具。保留从一句话目标、模型教学草案到练习、复习、阶段检查和结课的 A–G 流程。 |
| 依赖 | Python 3.10+，运行时第三方依赖为零。0.0.6 将构建依赖固定到 `setuptools==78.1.0`，于隔离构建环境安装。 |
| 架构 | 60 个生产模块或包，188 条直接静态导入边，无静态导入环。[依赖图与继承矩阵](architecture/current.md) |
| 迁移 | 继续使用 SQLite 双库，保留 PathSpec v2 和既有工作区。迁移准备、职责归属及放行约束见 [ADR 0001](adr/0001-web-core.md)。 |

### 冻结版实测

Windows、Python 3.14.5、SQLite 3.50.4。用 `git archive` 从旧标签导出到独立临时目录，运行验收并在新建虚拟环境安装。

| 命令 | 实际结果 |
| --- | --- |
| `python -X utf8 verify_mvp.py` | 8/8 套通过，覆盖自动测试、MCP 联调、A–G 与双库回滚、分日教学与结课、存储自检、流程演示、八张卡片、SQL 示例。 |
| `python -m unittest discover -q` | 185 项通过，与 0.0.5 发布声明一致。 |
| `python -m pip install --no-deps .` | 安装成功，包版本 `0.0.5a0`。 |
| `study-path --version` | `study-path-engine 0.0.5-alpha`。 |
| `python -X utf8 -m unittest tests.test_golden_baseline -v` | 分别在冻结源码（临时加入测试）和 0.0.6 工作树通过。 |

### 冻结版 GitHub CI 记录

同一提交的八套验收、安装、版本检查均成功。链接为实际 Job 日志。

| 环境 | 结果 |
| --- | --- |
| Linux · Python 3.10 | [通过](https://github.com/ngwddd/learning-assistant/actions/runs/46135942291/job/140951141566) |
| Linux · Python 3.13 | [通过](https://github.com/ngwddd/learning-assistant/actions/runs/46135942291/job/140951141807) |
| Windows · Python 3.10 | [通过](https://github.com/ngwddd/learning-assistant/actions/runs/46135942291/job/140951141841) |
| Windows · Python 3.13 | [通过](https://github.com/ngwddd/learning-assistant/actions/runs/46135942291/job/140951141766) |

## 黄金数据与恢复记录

来源是固定的虚构电子表格课程输入。执行测试时才生成 SQLite 工作区和快照，标识符与时间按运行生成。测试无需模型密钥、外部资料或真实课程。源工作区与恢复工作区完全独立。

| 样例 | 恢复验收 |
| --- | --- |
| 学习中课程 | 同一课程保存路径 v1、v2，恢复后 MCP 读回阶段 D 和 v2 的路径 ID。 |
| 已结课课程 | 两笔提交保留作答，人工复核修订指向正确作答。阶段证据、结课依据和复习计划恢复，MCP 状态仍为 G / `valid`。 |
| 模板库 | 已审核的模板版本和审核记录逐行相同。 |
| 双库快照 | 核对两库全部业务表及数据行，验证回滚快照存在，重新启动 stdio 服务读取两个课程。 |

```sh
python -X utf8 -m unittest tests.test_golden_baseline -v
python -X utf8 verify_mvp.py
```

## 尚待处理的审计事项

| 风险 | 验收阶段及限制 |
| --- | --- |
| [#2 判分结果不变时，复核保障等级与结课依据的一致性](https://github.com/ngwddd/learning-assistant/issues/2) | Phase 1 / 2。使用共享证据规则或重规划继承前，复现并明确重确认行为。 |
| [#3 区分历史引用与当前资料时效](https://github.com/ngwddd/learning-assistant/issues/3) | Phase 2 / 3。明确发布时快照和重新打开材料时的状态。 |
| [#4 调研、扫描和附件引用的恢复校验](https://github.com/ngwddd/learning-assistant/issues/4) | Phase 1。接入真实迁移数据前确认引用契约和历史兼容性。 |
| [#1 开放式迁移题的评价一致性](https://github.com/ngwddd/learning-assistant/issues/1) | Phase 3 / 6。明确记录模型评估或人工评价的来源，真实教学效果留待实测。 |
