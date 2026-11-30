# 兼容入口与生命周期 · Compatibility register

下表均为支持中的历史入口。由维护者在每次发布的安装环境中逐个独立导入并核对实现对象。弃用需先在一个公开版本中给出替代入口、迁移说明及影响证据，移除须经单独的兼容审查。

| 旧入口 | 当前实现 |
|---|---|
| `coach` | `learning_core.coach` |
| `learning_web.application` | `learning_services.application` |
| `learning_web.phase2` | `learning_services.course` |
| `learning_web.phase4` | `learning_services.ongoing` |
| `learning_web.phase5` | `learning_services.library` |
| `learning_web.prompts` | `learning_ai.prompts` |
| `learning_web.provider` | `learning_ai.provider` |
| `learning_web.records` | `storage.model_records` |
| `learning_web.research` | `learning_ai.research` |
| `learning_web.views` | `learning_contracts.results` |
| `lessons` | `learning_core.lessons` |
| `path_compiler` | `learning_core.path_compiler` |
| `plan_upgrade` | `learning_core.plan_upgrade` |
| `planner` | `learning_core.planner` |
| `planning_workflow` | `learning_core.planning_workflow` |

另有 server.t_* 的动态工具别名、Store 的领域方法、CLI 及 Skill 资源，分别由冻结工具摘要、黄金数据库测试、Wheel 安装测试与 MCP 端到端测试覆盖。
