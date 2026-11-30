# 0003 · 共享契约与事务边界 / Contracts and transaction boundaries

**Accepted for v0.1.9. Owner: repository maintainer.**

| 调用层 / Caller | 允许的职责 / Boundary |
|---|---|
| Contracts | Data, schema validation and shared vocabulary. Transitive imports of business, model, transport and database modules fail CI. |
| Core | Learning rules and repository operations. Transport, application services and AI imports are prohibited. |
| AI | Provider capabilities, generation, validation and usage accounting. No transport or application-service imports. |
| Services | Orchestrate workspace transactions, model calls and core workflows. Transport entry points cannot be imported here. |
| Storage | Own SQLite access and restore. Storage cannot reach transport entry points. |
| Web / MCP | Call shared services; the two transports cannot import one another. |

对每个生产模块执行传递可达性检查。Core 可达模块到存储的已有直接边在 `scripts/baseline_imports.py` 中逐项列出。服务可协调存储与模型调用，选择紧凑课程或证据复核格式时读取供应商能力声明。供应商名称只用于识别、配置与记账。

The per-function SQL inventory caps existing Core calls to execute, executemany and executescript. Counts are a regression signal; SQL semantics still require review. Retained agenda, cycle, memory and knowledge operations share a connection with the surrounding transaction. Moving these piecemeal could commit an operation separately from its receipt. Where the transaction boundary already exists, queries belong to the repository. The method event reader and retest writer now follow that rule.

新增或放宽例外必须标出函数、事务所有者、失败与回滚测试，由维护者审核。同名函数内更换 SQL 仍需人工复核。每季度按调用点及事务逐项复查，能够独立迁移的查询移入存储并收紧额度。静态工具仅用于开发，运行时保留 Python 标准库。
