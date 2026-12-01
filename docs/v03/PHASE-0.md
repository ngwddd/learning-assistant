# V0.3 工程基线与实验边界 · 2026-12-01

冻结 v0.2.5。源码、树、Windows 本地 5,000 项性能样本和 CI 编号见 [baseline.json](baseline.json)。独立执行 `python -X utf8 verify_mvp.py` 得到八套通过；`python scripts/baseline_imports.py v0.2.5 --check-core` 得到 131 个模块、432 条边、无环。生产 Railway 部署记录的 SHA 与 tag 一致，原环境 /data 持久卷仍挂载，公网 /readyz 返回 200。此探针只证明该时刻服务可达。部署历史和上轮路由故障记录见 [0.2.5](../0.2.5.md)。

## ADR · 接入位置与存储

Web 浏览器 → 已认证工作区 → Application.execute → get_lesson。MCP lesson_get → 相同 get_lesson。二者在同一事务中核对 session、当前 path、节点、讲解摘要和活动 revision。节点状态与历史写入现有 eval 表；评分继续使用 task / attempt，复测继续使用 review。42 个 MCP 工具保留，lesson_get 新增可选 activity 对象。读取状态无回执写入；写入复用原 HTTP 幂等收据及 MCP 的 revision 比较。

已有模型任务 → Application._model → gateway.generate → 编译可信教学规则、预留额度 → Provider → 结构及语义检查 → 结算。任务清单见 learning_ai/policy.py 的 ACTIONS。学习者输入、资料和作答保留在 input。每个工作区默认预算为累计 25 次上游请求、250000 token，部署环境可覆盖；本轮不改生产限额。

## 迁移与回滚

0.2.5 原有 eval 事件与账本继续读取。迁移为 web_model_run 增加两个可空列，旧记录保持原状；首个新活动由学习者主动开启。运行 `python scripts/verify_cross_version.py` 生成冻结版双库、恢复并检查逐表数据和续学。提示词可用服务端 STUDY_TEACHING_POLICY=legacy 回退。程序回滚前先保存当前卷快照，在副本演练，保留新增证据及当前费用记录；不使用旧账本覆盖已发生费用。

## 复核清单

- 密码验证：缓存已验证凭据的短期、进程内带密钥摘要；错误凭据仍受校验和速率限制。账号数决定缓存上限。
- PDF：并发解析上限为 2，沿用文件、页数和超时限制；单个解析子进程的内存峰值仍需宿主限制。
- 恢复：已隔离的恢复工作区与带模型的普通工作区可共同启动；全隔离环境仍要求关闭模型。备份排除运行时 web 子目录。跨平台不兼容文件名、压缩包大小边界仍需在备份时进一步对齐。
- 公网探针从发布 HTML 提取完整脚本和样式清单。授权 model/status 返回配置状态；不消耗 token。生产重新部署与持久卷重启验收单列。

## 对照设计

模型行为对照固定六份合成作答、模型别名、schema 和请求上限，逐案比较旧提示与 PTP。另有 120 份合成契约案例，其中固定留出 24 份。人工自然语言评分与真人学习结果单列。后续真人对照拟使用志愿者同意后的四对等难主题，随机交叉分配，等时学习；使用未曝光的平行题，按事先冻结的参考和步骤 rubric 独立评分。记录即时、24 小时及 7 日结果和缺测，主要终点为第七天独立成绩。公开仓库中的例题仅供工程回归，不得用作该实验的盲测题。真人题库封存、盲评和招募尚待执行。
