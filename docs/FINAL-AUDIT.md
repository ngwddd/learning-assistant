# V0.4.6 收官验收 / Final assurance

基线为 `v0.4.5.post2`（`298c437`）。验收覆盖本地合成数据及 CI 管理的测试环境。候选版保留正式冻结条件，待取得下表标明的现场及独立证据。

| 验收方向 / Area | 证据和状态 / Evidence and status |
| --- | --- |
| 功能与回归 / Functionality | 本地 398 项 Python 测试；统一套件涵盖 MCP、A–G 课程、阶段六协议及本地恢复。Web 浏览器任务含三种浏览器及两套 206 专项。 |
| 数据兼容 / Compatibility | 23 个冻结版本；新增 V0.4.5.post2 可移植备份及双库恢复，验证原路径、人工复核和续学。 |
| 安全及恢复 / Security and recovery | 合成账号及工作区隔离、会话撤销、删除账本、旧备份恢复、账本保护和 Docker 扫描有测试。独立审计及异地生产恢复待签核。 |
| 治理 / Governance | 通过架构规则后记录循环结果。本机全库 Python 分支覆盖为 4,936 / 6,884（71.7%）；各核心决策的 100%、变更模块的 85% 以及热点耦合下降 20% 暂无达标证据。 |
| 现场 / Field testing | 实体 iOS/Android、真实模型完整学习旅程、真人延迟掌握待实测。 |
| 制品 / Artifacts | GitHub Actions 构建并验证同一 Wheel，并生成容器依赖和扫描报告。发行页提供源码归档与制品。 |

## 历史问题证据 / Historical findings

原始 206 项编号清单暂未在本地附件或仓库找到。下表只记录报告明确列出的编号；交付时不得据此认定其余编号已经关闭。

| 编号 | 对照证据 |
| --- | --- |
| H020 | 讲解编辑的内容摘要和冲突回归。 |
| H025 | 真实 HTTP 测试观察模型实际收到的资料范围。 |
| H034 / H043 | 教学反馈与勘误历史，及历史复测回归。 |
| H046 | 中文数量格式的迁移证据归一化回归。 |
| H048 | 独立模板库恢复后验证学习读取和就绪。 |
| H058 | 12 周、每周 2 次、每次 45 分钟的课程恢复后保持原预算。 |
| H059 | 无效工作区令牌得到拒绝后，当前问题和附件仍在。 |
| G006 | 考试事件归档时间边界与恢复测试。 |
| 其余原始编号 | 缺原始记录，保留待比对状态。 |

V0.4.6 may be archived as a release candidate with reproducible engineering evidence. Stable sign-off awaits the original issue register, independent assurance and the field checks above.
