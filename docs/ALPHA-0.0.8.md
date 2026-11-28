# 学习助手 Alpha 0.0.8 · Phase 2 首个原型

0.08 对应 Git 标签 `v0.0.8-alpha` 和 Python 包 `0.0.8a0`。原有 MCP 继续提供 42 个工具。

## 启动本机工作台

```powershell
python -m pip install --no-deps .
$env:STUDY_WEB_CLIENTS = python -c "import json,secrets; print(json.dumps({'local':secrets.token_urlsafe(32)}))"
study-path-http --root ./local-workspaces --port 8770
```

在本机浏览器打开 `http://127.0.0.1:8770/`，用配置里对应工作区的令牌连接。使用服务端环境变量 `DEEPSEEK_API_KEY` 启用默认 DeepSeek Flash。可切换到 `--provider openai`。未配置模型时，仍可读取课程、提交确定性题、复习已有卡片及恢复历史版本。模型请求通过本机后端，供应商密钥由服务端读取。

同源请求可以访问本机服务。远端反代需配置 HTTPS、持久卷、真实身份和精确的站点来源。上一版真实 DeepSeek 与本机 TLS 的记录继续保留。0.08 验收未使用新供应商凭据，GPT Sites、远端持久托管和真实手机远程访问仍待验证。[RC2 真实验收](RC2-0.07-validation.md)

## Phase 0 和 Phase 1 补项

| 审计问题 | 处理 |
| --- | --- |
| 首练与节点语义不符 | 新课程首练和 Web 后续习题都先做单独的模型匹配检查，匹配失败时拒绝草案或出题。随后仍由 Core 检查归属和前置。 |
| 费用只显示成功响应 | 分别显示成功响应费用和包含回退、无用量重试的保守估计。无费率时保留令牌与物理请求次数。 |
| 仅最近三条复核证据 | 保留全文历史，按顺序去重并做总量受控的节选。节选及因限额省略的条目会明确标记。 |
| 模型忙碌等待不明确 | 返回处理状态和重试间隔。复用同一幂等键能取回已完成结果。 |
| 恢复旧库会重置预算 | 同一工作区恢复课程快照时会合并当前模型用量。转移到新工作区时带入源快照记录。 |
| 深层公开字段及超时 | HTTP 分层投影只返回公开字段。模型调用按任务截止时间返回，已经发出的供应商请求仍可能计费。 |
| 已发布资料时效 | 区分当前匹配的本地引文、历史快照与用户报告的来源。 |

## Phase 2 已实现

- **了解、探索、学会、记住。** 即时问答不创建课程；探索只生成用户选中的问题；学会接受目标及资料片段；记忆卡支持保存和翻看。
- **教学工作台。** 公开课程预览、讲解、分级提示、下一题和复习题、作答复核、阶段检查及结课。正式考核的专业题和量化附件仍走 MCP。
- **局部调节。** 在锚点后按自然语言生成替换段，可由 API 限定为指定阶段。预览显示保留与替换范围；确认时校验活动版本与事件水位。保留未修改节点、待做题、原始作答与通过证据，取消或失败保持旧路径可用。恢复历史课程也会生成新版本。已有学习记录的阶段受到保护。
- **显示范围。** Web 采用深浅两种主题，移动端单列。基础即时问答标注来源未核验。联网专业调研、完整记忆调度、任意节点粒度的重规划和正式远端部署留待后续验证。

## 新接口

学习接口与 RC2 使用相同的 Bearer 认证。写入、模型任务和阶段推进需要 `Idempotency-Key`。

| 路径 | 输入和返回 |
| --- | --- |
| `knowledge/answer` | `question`、可选 `parent`，返回答案、选择性延伸问题与来源状态。 |
| `memory/save`、`memory/list` | 保存或列出当前工作区卡片。 |
| `learning/next_exercise`、`learning/hint` | 能力点 ID 生成下一题，可选 `review`；按课程和任务 ID 逐级取提示。 |
| `learning/gate`、`learning/checkpoint`、`learning/week`、`learning/graduate` | 查看或提交阶段检查并推进结课。开放式阶段检查由模型评估判据。 |
| `learning/sources` | 读取已有课的资料及当前核验状态。 |
| `plans/replan` | `session_id`、`after_band`、`instruction`、可选 `band_codes`，返回差异与有效期内的草案 ID。 |
| `plans/apply_replan`、`plans/cancel_replan` | 确认或取消指定草案。 |
| `plans/history`、`plans/restore_preview` | 列举路径历史、预览恢复指定版本。 |

## 验收

```powershell
python -X utf8 verify_mvp.py
python -X utf8 scripts/verify_cross_version.py
python -X utf8 scripts/baseline_imports.py HEAD --check-core
```

新增测试覆盖课程前两阶段通过后替换第三阶段、保留旁支待办、冲突拒绝、重发幂等、历史恢复、题目匹配拦截、知识问答隔离、模型忙碌和超时、恢复后的工作区预算。使用固定测试模型在浏览器验证了即时问答、保存卡片、课程预览与发布、调节应用和移动宽度下的刷新续学。
