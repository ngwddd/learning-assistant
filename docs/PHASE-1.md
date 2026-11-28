# Alpha 0.0.7 · Phase 1 本地工程验收

现行版本及 DeepSeek 接入说明见 [RC2 0.07](RC2-0.07.md)。本页记录 0.0.7 Alpha 基线。

0.0.7 提供可独立启动的 HTTP 服务、MCP 共用业务规则和 OpenAI Responses 适配器。当前放行范围为本地与 CI 工程验收。真实模型、Sites 或独立 HTTPS 托管的验收按本轮安排暂缓，Phase 1 产品闸门仍待通过。

## 本地运行

使用 Python 3.10 或以上。现有 `study-path` 仍启动 MCP。新命令 `study-path-http` 监听本机回环地址。

```powershell
python -m pip install --no-deps .
$env:STUDY_WEB_CLIENTS = python -c "import json,secrets; print(json.dumps({'alice':secrets.token_urlsafe(32),'bob':secrets.token_urlsafe(32)}))"
study-path-http --root ./local-workspaces --port 8770
```

服务端从 `STUDY_WEB_CLIENTS` 读取工作区名称和高熵 Bearer 令牌，令牌决定访问哪一个工作区。若需 MCP 读取同一工作区，使用 `study-path --root ./local-workspaces/alice`。同一主机使用短事务、请求级 SQLite 连接及同一个工作区锁。在远程推理过程中释放工作区锁，再按最新版本及判分状态确认写入。现有本地课程可由用户显式选择迁入测试工作区。

每个工作区的 `data/web/ledger.db` 保存私有草案、幂等回执和模型执行元数据，并与原双库独立。它不属于 MVP 的双库快照。测试部署需要备份整个工作区时，先停止 MCP 和 HTTP 服务再复制；持续写入的云端备份方案留待实际部署验证。

## HTTP 契约

每条请求均使用 `POST /v1/<路径>`、`Authorization: Bearer ...`、`Content-Type: application/json`。除查询学习状态外，其他操作需要 `Idempotency-Key`。同键同请求返回原回执，不重复生成或保存；改请求应使用新键。进程中止且回执未完成时，同键返回冲突，先重读学习状态再恢复操作。

| 路径 | 参数与行为 |
| --- | --- |
| `goals/open`、`goals/confirm` | 读入 `raw_goal`，随后用 `session_id` 和 `terminal` 确认。可提供原有时间和目标参数。 |
| `plans/generate` | `session_id`、可选 `materials`。调用模型并用 Core 预览，返回草案 ID、摘要和用量。旧路径仍有效。 |
| `plans/publish` | `draft_id`。重新核对目标和路径版本并提交。沿用完整课程版本，后续局部重规划属于 Phase 2。 |
| `learning/state`、`learning/day` | MCP 同款状态与今日安排。 |
| `learning/lesson` | `session_id`、`node_code`、可选 `completed`。使用共享的当前路径与章节校验。 |
| `learning/submit` | `session_id`、`task_id`、`answer`、可选 `elapsed_s`。有答案键时规则判分，开放题保存为待复核。 |
| `learning/evaluate` | `session_id`、`task_id`、`attempt_id`。核对作答仍待复核再保存模型判定。中途失败时保留原作答。 |

学习者 HTTP 接口不能指定判分结果、审核等级、他人工作区或访问答案键。MCP 与 HTTP 共用会话、目标、路径、章节及作答校验。MCP 的其他教学与维护工具仍可照常使用。

## 模型与托管验收

- 测试项目通过安全环境变量提供 `OPENAI_API_KEY` 和 `OPENAI_MODEL`。适配器要求模型支持结构化输出，用已版本化的 Skill 衍生提示生成课程或评价开放题。仅发送任务所需的目标、资料片段或原始作答。当前资料检索由客户端提供，系统不会宣称自己已经检索。
- 服务记录供应商、模型、提示词和 Schema 版本、请求 ID、用量、时间及结果状态。调用数及令牌预算按工作区累计。可额外配置美元预算和模型费率，其换算采用较高费率及保守令牌估算；模型真实费用以供应商账单为准。
- 后端供独立部署或私有 Sites 使用。实际托管需持久卷和反向代理 HTTPS，仅放行准确的站点来源，令牌由服务端管理；生产认证、跨账号联调及回滚需在目标环境做验收。部署决策见 [ADR 0002](adr/0002-phase1-runtime.md)。
- 获得测试环境后，使用测试工作区执行 `python -X utf8 scripts/verify_live_http.py <base_url>`。脚本走目标、生成、预览、发布、作答、模型复核和续学，记录用量和结论。

## 旧版遗留项

- #2 保障等级变更可以使已有结课进入待确认，保留旧记录。旧版本已确认且之后没有变化的结课可以沿用。
- #4 恢复时核对调研和扫描归属、阶段证据的附件归属以及量化附件哈希。外部文件可以在另一台机器重新挂载，恢复验证只查数据库与记录之间的关系。
- 0.0.5 冻结版生成独立合成课程和双库快照，0.0.7 恢复并逐表核对，用 MCP 重启读回阶段及证据。依赖边检查和统一 Wheel 构建、矩阵安装在 CI 运行。
- #3 历史资料与目前时效的细分，#1 开放迁移效果与跨模型一致性，仍留给原定的产品验证阶段。

```powershell
python -X utf8 verify_mvp.py
python -X utf8 scripts/verify_cross_version.py
python -X utf8 scripts/baseline_imports.py HEAD --check-core
```
