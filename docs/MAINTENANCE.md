# 长期维护 / Ongoing maintenance

维护负责人为 GitHub 仓库维护者 ngwddd。每次记录附提交、运行链接、对照基线和未关闭问题。首次基线见 [0.1.9](0.1.9.md)。

| 时点 | 操作与记录 |
|---|---|
| 每个 PR | 核对分层矩阵、事务例外、冻结契约、工作区隔离与幂等。为变动的业务规则运行回归；在 PR 中说明风险、兼容影响、验证链接。 |
| 每次发布 | 在 Windows/Linux、Python 3.10/3.13 安装同一份 Wheel；验证历史双库、恢复续学、42 个 MCP 工具、Skill 及 Web 旅程。核对发布树、资产 SHA-256、双语说明和回滚版本。 |
| 每月 | 每月 1 日 02:17 UTC 自动运行 CI、函数审计、覆盖率及混合并发基准。维护者对照上月制品，复核死代码、重复规则、架构趋势、过时兼容入口、依赖更新及安全公告和未关闭 Issues。记录决定及负责人。 |
| 每季度 | 由非实施者在隔离工作区独立演练双库恢复、导出与删除，验证权限和通知投递，记录备份保留期、RPO/RTO 目标与实测。核对模型价格、供应商能力、依赖维护状态、技术债及 ADR；需要实际站点或试点数据的项目保留原裁决。 |

## 报告字段 / Reporting fields

每月保存日期、Git SHA、上次对照版本；模块数、依赖边、循环、未批准越界；确认删除数量、保留候选与理由、重复规则裁决；四组 CI 的通过数与总数、关键旅程、覆盖率、迁移及恢复通过数；按数据规模、并发与操作记录 P50/P95/P99、锁等待、分配峰值和失败数。由维护者补录发布后回滚次数、开放 P0/P1、负责人和下次复核日期。未观测指标填“待测”。

The monthly workflow publishes machine-readable inventories, coverage and benchmark output. The maintainer compares runs and records decisions on the PR or a tracking issue. Quarterly sign-off requires an independent reviewer, actual outcomes and follow-up owners. Human retention and hosted recovery retain their own release gates.

[试点审核](PHASE-6-PILOT.md) · [远端演练](PHASE-7-REHEARSAL.md) · [兼容入口生命周期](architecture/compatibility.md)

## 0.2 日常维护 / Routine maintenance

CI 输出 Python 限定名称的静态调用候选、SQL 表达式摘要以及 JavaScript/CSS 清单。动态属性、闭包和选择器须人工复核。即使数量不变，修改 Core 的 SQL 参数表达式也需要更新摘要并核对行为测试；表达式引用外部变量时仍需检查其定义。覆盖率门槛现覆盖记忆、重规划和备份恢复。Windows 对运行中断线执行十次回归，保留每次 CI 尝试的原始结果。

Run `npm ci --prefix scripts/web-audit --ignore-scripts` and `node scripts/web-audit/inventory.mjs maintenance-web.json` for the front-end inventory. The runtime has no npm dependency. For tenant capacity comparisons, use the memory benchmark with `--workspaces 4 --mixed --workers 10`; each tenant starts with its own copy of the complete synthetic dataset.
## 冻结后的接手、恢复与停服 / Handover, recovery and shutdown

1. 下载已发布的源码及 Wheel，保留提交、制品摘要和对应 CI。密钥及数据备份存入维护者管理的独立安全位置。
2. 升级或停服前先制作账号与全部工作区的协调备份。把删除账本、可信清单摘要和备份分开保管。使用隔离目录执行恢复演练，核对身份绑定、已删除账号、学习记录和模型账本，再决定切换流量。
3. 退役时先处理仍需保留或导出的用户数据，然后降低入口访问权限，确认存档保留政策，再暂停服务。保留生产数据卷的决定由维护者记录。

Keep a verified release, independent backup storage and deletion evidence. Restore into isolation and check account bindings, deletion holds, learning records and model accounting before changing the service. See [account operations](ACCOUNTS.md) and [hosted rehearsal](PHASE-7-REHEARSAL.md).
