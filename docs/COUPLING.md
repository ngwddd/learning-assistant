# 学习助手模块职责 · Architecture

0.1.9 的 HTTP 与 MCP 入口通过共享契约调用 learning_services 或 Core。模型调用和预算结算位于 learning_ai，工作区事务与历史查询位于 storage。Contracts 只定义数据与公共词汇。其余事务内 SQL 按函数登记，新增调用由 CI 拦截。

[依赖矩阵与例外](adr/0003-maintenance.md) · [维护流程](MAINTENANCE.md) · [兼容入口](architecture/compatibility.md)

V0.4.0 将账号、会话和身份管理留在 `learning_web`。工作区注册表通过固定映射取得现有 Application，学习服务与 MCP 不依赖账号库。部署、数据字典和迁移见 [Private accounts](ACCOUNTS.md)。

## 原始 MVP 模块索引

适用于 Alpha 0.0.5。模型生成课程，MCP 校验、保存和恢复学习。普通课程的工具入口依次为 `session_open`、`goal_confirm`、`plan_launch`。

| 模块 | 职责 |
| --- | --- |
| `server.py`、`tools_registry.py`、`mcp_tools/` | stdio、工具契约、参数和入口。 |
| `planning_workflow.py` | 组织发布、检查历史版本和恢复会话视图。 |
| `planner.py`、`course_content.py` | 将模型草案组合成 PathSpec，整理内容、前置和阶段检查。 |
| `teaching_policy.py`、`lessons.py`、`term_reviews.py` | 分开校验教学内容、呈现当前讲解及计算术语回看到期日。 |
| `assessment_policy.py`、`measurement.py` | 正式测评证据和版本判断，独立复算已配置的量化判据。 |
| `path_compiler.py`、`plan_upgrade.py` | 验证 PathSpec 并交给存储事务，按需预览旧路径升级。 |
| `coaching/practice.py`、`coaching/budget.py`、`coaching/feedback.py` | 分别组织今日学习、核算可用时间及安排、负责单题提示和判分反馈。 |
| `coaching/progress.py`、`coaching/assessment.py`、`coaching/reports.py` | 能力解锁、检查、复盘与结课。 |
| `store.py`、`storage/` | 管理双库和事务，保存目标、路径、进度与模板。 |

发布与续学逻辑可独立于 MCP 入口调用。规划不依赖日常工具入口。低层 PathSpec、模板和历史迁移可通过各自入口使用。运行 `python -X utf8 verify_mvp.py` 验收。
