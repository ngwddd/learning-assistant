# 独立 Web 部署 / Standalone Web deployment

以 GitHub Release 标签固定版本，容器同时提供原版 UI 和 HTTP API。GitHub 负责源码与 CI，托管服务负责 HTTPS 和运行。测试服务通过现有独立工作区令牌限制数据及 API 访问。公开域名会提供登录页面。需要限制整个页面的试点应在入口配置额外身份访问控制。

Pin the deployment to a tested GitHub commit or immutable image. The app serves UI and API on the same HTTPS origin. Workspace bearer tokens protect records and API operations. An upstream access policy is needed if the landing page itself must be private.

## Railway

1. 连接仓库并选择已通过验收的提交。开启部署前 CI 检查，保持单副本。创建服务时暂停部署，先挂载持久卷到 `/data`，再启动。Dockerfile 将工作区根目录设为 `/data/workspaces`。无需额外配置 PORT，平台注入端口后，健康检查使用 `/healthz`。
2. 生成固定域名后，将完整 HTTPS origin 加入 `STUDY_WEB_ORIGINS`。多个 origin 用空格分隔，值不含路径或尾随斜杠。
3. 在托管平台配置 `STUDY_WEB_CLIENTS`。值为工作区到独立随机令牌的 JSON 映射，每个令牌至少 32 字符。将 `DEEPSEEK_API_KEY` 与可选 `DEEPSEEK_MODEL` 注入运行环境。用户使用工作区令牌，供应商密钥留在服务端。
4. 为持久卷设置计划备份，记录保留期。变更应用版本之前，验证独立双库备份可恢复。

Connect the repository, mount a volume at `/data`, keep one replica and deploy the tested commit. Generate a domain and use its HTTPS origin in the allowlist. Add workspace tokens and the provider key in the hosting settings. [Railway networking](https://docs.railway.com/networking/public-networking) · [Railway config](https://docs.railway.com/config-as-code/reference)

## Render

从 `render.yaml` 创建 Blueprint。它声明单实例付费磁盘、Docker、健康检查及手动更新。填写服务端变量，首次发布后核对实际 HTTPS origin。下次升级选取通过 CI 的提交，手动部署并保持同一挂载磁盘。

Create the Blueprint, populate secrets in the hosting dashboard, and deploy a verified commit with the attached disk. [Blueprint](https://render.com/docs/blueprint-spec) · [Persistent disks](https://render.com/docs/disks)

## 请求和模型预算 / Request and model budgets

`STUDY_WEB_REQUESTS_PER_MINUTE` 控制每个已鉴权工作区的请求频率，容器默认 120。该限制保存在单进程内，重启后重新计数。公网入口另配平台限流，以覆盖匿名与无效令牌流量。模型使用账本保存在 SQLite。可配置 `STUDY_CALL_LIMIT`、`STUDY_TOKEN_LIMIT`，或同时设置 `STUDY_BUDGET_USD`、`STUDY_INPUT_USD_PER_MILLION` 和 `STUDY_OUTPUT_USD_PER_MILLION`。按当前供应商费率配置；这项限制属于应用端预算估算。

The app applies a workspace rate limit and stores model usage in SQLite. Use the hosting ingress for anonymous traffic limits. Configure prices and a budget on the server when cost estimates are needed.

## 备份、回滚与复验 / Backup, rollback and retest

```sh
study-path-backup /data/workspaces/workspace-name /data/backups
```

在同一持久卷可访问的受控环境定时执行。备份采用 SQLite 快照并打包工作区普通文件，排除旧快照、运行锁和隐藏文件。工作区以外的授权资料需独立备份。任务应将完成的归档复制到受控的异地存储，并由运营者配置保留期。资料文件应在备份期间保持静止。测试恢复时先停止测试工作区写入，查看归档内容并解压到独立空目录，再以该副本启动相应版本。版本回滚前先保存当前双库和资料，使用托管平台回滚到已验证的构建。保持工作区路径及令牌映射。

Schedule the command where the volume is accessible, copy the archive off the volume, and test recovery in an isolated workspace. Keep the database and attachment paths consistent when rolling back.

固定 HTTPS 域名上线后，分别用桌面和手机提交目标、生成课程、练习和复习。记录 DeepSeek 回执，经刷新、重新输入令牌、重启与重新部署后读回同一学习记录。用两个独立工作区复核跨账号读取被拒绝，再在测试数据副本上验证回滚。稳定网址实测通过后再写入 README。
