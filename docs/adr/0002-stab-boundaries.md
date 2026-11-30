# ADR 0002 · STAB 服务、模型与数据边界

0.1.8 保持模块化单体。learning_contracts 分开保存操作输入、验证与可见结果。MCP 绑定 handler、协议及描述，HTTP 选择令牌对应的工作区、编排请求并输出公开视图。learning_services 负责业务调用，learning_core 负责课程推进及证据规则。已发布模块名继续转发至同一实现对象，包括使用模块替换的测试入口。

模型供应商遵守 ModelProvider。learning_ai.gateway 在每次真实网络尝试前预留配额；结构化输出通过校验才进入应用的最终事务。失败也要结算已发生的请求。SQLite 版本与表结构沿用 0.1.7。应用通过 WorkspaceAccess.open 进入工作区；会话、规划、练习、考核、证据和备份沿用 Store 的现有领域仓储。版本化知识、记忆查询和模型台账的实现分别在 storage.knowledge、storage.memory 和 storage.model_records。路径查询方法保留原排序与参数绑定，工作区路径及本机恢复权限保持既有边界。

**保留的耦合。** 部分 retention、cycles、agenda、method_execution、domain 和服务编排仍接收当前事务中的 SQLite 连接；其中状态读写、证据绑定、限额及回执要求共享同一事务。storage.history 仍含证据复用判据。渐进迁移这些部分时，先使用冻结数据对比行为，再移动事务。Core 没有 Web、MCP、模型供应商的直接或传递依赖。产品阶段六的真实学习实验与阶段七的远端部署继续独立验收。
