## 0.1.9 · 当前边界

[依赖规则与事务例外](../adr/0003-maintenance.md) · [函数级审计](dead-code-audit.md) · [月度与季度维护](../MAINTENANCE.md)。以下保留 0.1.8 的基线以便复核。

# 0.1.8 架构与兼容性验收

```text
MCP stdio → mcp_tools → learning_services / learning_core
HTTP + workspace token → learning_services.Application → learning_core
两个入口 → learning_contracts（参数、校验和公开结果）
模型任务 → learning_ai.gateway → ModelProvider
WorkspaceAccess → SQLite Store / storage → study.db + templates.db
```

0.1.7 的 42 个工具继续通过冻结摘要核对。核心课程旅程使用实际 MCP 与 HTTP 回归。阶段 0 和 1 的独立复核分别确认基线图、动态入口、冻结契约、Web 开课和 MCP 续学。阶段 2 的独立审查发现规划工作流中仍有三个旧门面导入，现已改为直接调用 Core。

**数据兼容。** 从 0.0.5 和 0.1.7 的冻结源码分别生成包含多版本路径、作答、人工改判与结课记录的双库，在新引擎恢复，逐表对照并重启 MCP 续学。0.1.7 快照还要求恢复前后表集合一致。复现命令为 `python -X utf8 scripts/verify_cross_version.py`。

[边界与剩余事务耦合](../adr/0002-stab-boundaries.md)

## STAB-01 基线 · v0.1.7

- Tag v0.1.7 对应 dac8f193038d2febaa99b4095938b4cba2985bd7；Git tree 为 3a8d7b2cd4c8f7257b22149c32367e53087929eb。维护分支 release/0.1.8 从包含双语说明的 main 开始。
- [发布制品](https://github.com/ngwddd/learning-assistant/releases/tag/v0.1.7) · [主分支 CI](https://github.com/ngwddd/learning-assistant/actions/runs/46290514123) · Wheel SHA-256 cb47386e1c3ca8e8db49a5e4a6fa5ef0ad7cfdf8a592714459c078073df05125。
- 42 个工具按 server.tool_listing() 冻结名称、顺序、描述、输入 Schema；摘要见 tests/fixtures/stab_mcp_digest.txt。输出为 JSON 对象，由现有成功/错误响应、黄金测试及端到端断言固定，原协议没有统一的 MCP outputSchema。
- CLI 由 pyproject.toml 注册。tools_registry 的字符串 handler 由 getattr(mcp_tools, name) 解析，server.__getattr__ 保留历史脚本入口；Skill 以标签下整个 skill/ 目录为版本。SQLite DDL、迁移、备份流程以同标签 storage/ 和 store.py 为准。
- 回归入口为 scripts/verify_cross_version.py 和 verify_mvp.py。前者从冻结 0.0.5 生成双库并恢复，后者覆盖学习路径、历史、证据、分日教学、MCP、恢复与工作区隔离。

[静态依赖全图](dependency-map.md) · [目标及迁移顺序](target.md)

## 历史记录 · Alpha 0.0.5 当前架构与继承矩阵

## 运行入口与数据流

```mermaid
flowchart TD
    Skill["Skill 教学规则"] --> Client["外部模型客户端"]
    Client -->|"MCP stdio + JSON-RPC"| Server["server · tools_registry · mcp_tools"]
    Terminal["本机维护命令"] --> Server
    Server --> Plan["规划发布 · 编译"]
    Server --> Coach["练习 · 阶段测评 · 结课"]
    Plan --> Coach
    Plan --> Store["Store · storage"]
    Coach --> Store
    Plan --> Cards["结构化卡片"]
    Coach --> Cards
    Store --> DB["study.db · templates.db"]
    Store --> Files["授权本地资料 · 快照"]
```

| 现有资产 | 继承目标 | 拆分前需保留的行为 |
| --- | --- | --- |
| `planner.py`、`course_content.py`、`path_compiler.py` | 课程规划、编译、校验 | 现有 PathSpec 承载课程路径。把能力图、预算、阶段和证据校验复用于各入口。 |
| `planning_workflow.py` | 发布、预览、续学服务 | 当前按完整路径发布版本，有已练能力点检查和基础版本冲突控制。后续局部更新沿用旧节点证据。 |
| `coach.py`、`coaching/` | 教学、练习、进度、评估 | 保留 A–G 的复习和结课语义。轻量求知的流程由后续产品阶段决定。 |
| `answer_verification.py`、`learning_policy.py` | 判分、证据规则 | 带答案键时程序执行规则比对。区分模型评价和人工复核。 |
| `problem_identity.py` | 题目身份与相似度 | 现有近似判断属于启发式，迁移题依赖模型或人工评价。 |
| `assessment_policy.py`、`measurement.py` | 测评资料、量化证据 | 根据目标启用证据要求，保留结构化量化核算。 |
| `store.py`、`storage/` | 数据访问、事务、迁移、备份 | 当前双库、工作区文件和 SQLite 连接集中在这里。 |
| `server.py`、`tools_registry.py`、`mcp_tools/` | MCP 传输及适配器 | 保留 42 工具的参数和返回契约。HTTP 复用其中散落的业务校验。 |
| `skill/` | 版本化教学编排资产 | 教学提示和已有流程独立于具体模型客户端。 |
| `cards.py` | 结构化输出视图 | 复用字段含义。Web 负责呈现，终端继续使用 `render`。 |

## 实际耦合及抽离先后

| 耦合点 | 当前依赖 | 先处理的契约 |
| --- | --- | --- |
| MCP 参数 | `server.call_tool`、`tools_registry.specs`、`mcp_tools.common`，及 `t_plan_launch`、`t_task_add`、`t_finish`、`t_judge_answer`、`t_checkpoint_record` | 参数形状由适配器校验，业务层共享会话归属、可作答状态、路径版本、证据前置和阶段推进规则。 |
| 计划与结课 | `launch_plan`、`compile_path`、`PlanRecords.path_compile`、`LearningProgress.graduation_plan_issues`、`LearningReports.graduate` | 先确定发布事务及目标版本、阶段证据、判分修订和历史结课的约束。 |
| 终端 | `server.main`、`server._operator_confirmed`、`server.serve`、`cards.render` | stdio 生命周期、维护确认与课程业务保持独立。 |
| 工作区 | `Store.__init__`、`Store.operation`、`Store.local_input` | 路径和输入授权按运行上下文注入。服务层不默认使用本机数据根目录。 |
| 卡片 | `planning_workflow.learning_state`、`coaching.practice`、`coaching.reports` 向 `cards` 构建视图 | 区分业务返回值、共享字段与客户端排版。 |
| 文件 | `t_source_dig`、`_source_provenance`、`_current_assessment_research`、`open_checked`、`file_fingerprint` | 显式注入经授权的文件访问，保留路径和引文版本核验。 |
| SQLite | `Store.open`、`PlanRecords.path_compile`、`PracticeRecords.judge_answer`、`BackupRecords.restore` | 保存练习与改判的原子性，保留恢复暂存验证、回滚快照以及历史引用关系。 |

## 当前存储与迁移

- 主库 `study.db` 有 17 张表，保存会话、目标、术语、导图、路径、关卡、任务、作答、复习、测评、资料和放行。模板库 `templates.db` 有 `template` 和 `tpl_review` 两张表。
- 主库 `meta.schema_version=1.0`，两库 `PRAGMA user_version=0`。`migrate_main` 和 `migrate_tpl` 通过字段、索引及表的探测补齐历史结构。PathSpec 的 `launch.contract_version=2` 独立于数据库结构版本。
- 课程内节点由 `session_id + code` 定位，路径使用独立 ID 和会话内递增版本。`plan_contracts.CODE` 要求非空白编码，例如 `n01`。稳定编码可继承证据，已作答节点修改名称、练习范围或前置时使用新编码。
- 作答与任务须同属一个会话，改判事件引用作答及任务，阶段记录按路径及阶段归属，结课依据引用路径、阶段记录和作答证据。目录中的附件另有文件哈希。备份使用 SQLite backup API，恢复按库先迁移暂存副本，执行 `quick_check`、字段与索引对照及业务引用检查，通过后创建恢复前快照并写入目标库。

## 可复核的静态导入图

从冻结标签的生产 Python 源码以 AST 提取，包含函数内导入。下图以邻接表呈现，每行是实际直接导入。生成器排除测试、演示与验收入口，也不推导 mixin 的 `self` 调用、动态导入或协议依赖，前面的耦合表补充了这些运行边界。

```sh
python -X utf8 scripts/baseline_imports.py v0.0.5-alpha
```

```text
Modules: 60 | Direct edges: 188
Cycles: none
adapters -> -
answer_verification -> errors
artifact_files -> local_inputs
assessment_policy -> errors, learning_clock, learning_policy
briefing -> -
cards -> validate
checks -> domain_constants, errors
coach -> coaching.assessment, coaching.feedback, coaching.practice, coaching.progress, coaching.reports
coaching -> -
coaching.assessment -> artifact_files, cards, errors, local_inputs
coaching.budget -> learning_clock, learning_policy, study_schedule
coaching.feedback -> learning_policy
coaching.practice -> cards, coaching.budget, learning_clock, learning_policy, lessons, term_reviews
coaching.progress -> answer_verification, assessment_policy, learning_clock, learning_policy, measurement, plan_upgrade, problem_identity
coaching.reports -> answer_verification, cards, errors, learning_clock, learning_policy
course_content -> answer_verification, assessment_policy, domain_graph, errors, learning_policy, measurement, problem_identity, teaching_policy, validate
domain_constants -> -
domain_graph -> -
errors -> -
feasibility -> -
learning_clock -> -
learning_policy -> -
lessons -> teaching_policy
local_inputs -> errors
mcp_tools -> mcp_tools.assessment, mcp_tools.maintenance, mcp_tools.planning, mcp_tools.practice, mcp_tools.research, mcp_tools.sessions, mcp_tools.teaching
mcp_tools.assessment -> artifact_files, assessment_policy, coach, errors, learning_policy, local_inputs, mcp_tools.common, measurement, plan_upgrade
mcp_tools.common -> assessment_policy, errors
mcp_tools.maintenance -> errors, mcp_tools.common
mcp_tools.planning -> errors, lessons, mcp_tools.common, path_compiler, plan_upgrade, planning_workflow, schema_catalog, validate
mcp_tools.practice -> assessment_policy, coach, coaching.practice, domain_constants, errors, learning_policy, lessons, mcp_tools.common, teaching_policy
mcp_tools.research -> adapters, errors, feasibility, learning_clock, local_inputs, mcp_tools.common
mcp_tools.sessions -> briefing, errors, learning_policy, mcp_tools.common, plan_contracts, schema_catalog, validate
mcp_tools.teaching -> errors, lessons, mcp_tools.common, teaching_policy, term_reviews
measurement -> errors, plan_contracts, validate
path_compiler -> briefing, checks, domain_graph, errors, schema_catalog, validate
plan_contracts -> domain_constants, schema_catalog
plan_upgrade -> measurement, plan_contracts
planner -> assessment_policy, briefing, course_content, errors, plan_contracts, study_schedule, teaching_policy
planning_workflow -> assessment_policy, cards, coach, errors, learning_policy, local_inputs, path_compiler, plan_upgrade, planner
problem_identity -> errors, learning_policy
schema_catalog -> -
server -> checks, domain_constants, errors, mcp_tools, plan_contracts, schema_catalog, store, tools_registry, validate
storage -> -
storage.assessments -> errors, storage.common
storage.backups -> learning_clock, storage.schema
storage.common -> learning_clock
storage.evidence -> artifact_files, storage.common
storage.lessons -> errors, storage.common, teaching_policy
storage.plans -> domain_graph, errors, storage.common
storage.practice -> answer_verification, domain_constants, errors, learning_policy, problem_identity, storage.common
storage.schema -> -
storage.sessions -> learning_clock, storage.common
storage.templates -> storage.common
storage.workspace_lock -> errors
store -> local_inputs, storage.assessments, storage.backups, storage.evidence, storage.lessons, storage.plans, storage.practice, storage.schema, storage.sessions, storage.templates, storage.workspace_lock
study_schedule -> learning_clock, learning_policy
teaching_policy -> errors, learning_policy, plan_contracts
term_reviews -> errors, learning_clock, lessons
tools_registry -> plan_contracts
validate -> -
```
