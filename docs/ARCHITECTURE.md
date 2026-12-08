# 架构与运行原理 / Architecture

```mermaid
flowchart LR
  Browser[Web UI] --> HTTP[HTTP and account boundary]
  Client[MCP client and Skill] --> MCP[MCP tools]
  HTTP --> Services[Learning services and contracts]
  MCP --> Services
  Services --> Core[Curriculum, practice and evidence]
  Services --> Gateway[Model gateway]
  Gateway --> Provider[Model provider]
  Core --> Store[Workspace storage]
  HTTP --> Identity[Account database]
  Store --> DB[(Workspace SQLite databases)]
```

前端通过同源 HTTP 发起请求。HTTP 层处理会话、授权、CSRF 和幂等边界。学习服务校验业务输入，核心负责路径、证据、判分状态和复习。模型网关管理任务、结构校验和用量，模型输出仍要经过学习业务规则。MCP 入口使用相同的核心服务。账号库与各工作区的学习库独立存放，托管环境把它们放到持久卷。

The same-origin Web API owns session, authorization and CSRF checks. Services validate inputs and call the shared learning core. The model gateway handles task dispatch, structured outputs and metering. Workspace SQLite files hold course and evidence state, while the separate account database owns identity and workspace bindings.

- [依赖现状及边界 / Dependency boundaries](architecture/current.md)
- [兼容入口 / Compatibility](architecture/compatibility.md)
- [权限与账号运维 / Account operations](ACCOUNTS.md)
- [部署与恢复 / Deployment](DEPLOYMENT.md)
