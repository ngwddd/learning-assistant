# V0.4.6 收官验收 / Final assurance

基线为 `v0.4.5.post2`（`298c437`）。正式版按项目所有者的发布决定交付。下表记录已取得的证据及仍需现场或独立验收的项目。

| 验收方向 / Area | 证据和状态 / Evidence and status |
| --- | --- |
| 功能与回归 / Functionality | 统一套件涵盖 MCP、A–G 课程、阶段六协议及本地恢复。Web 浏览器任务含三种浏览器及两套 206 专项。 |
| 数据兼容 / Compatibility | 冻结版本矩阵覆盖 V0.4.5.post2 和 V0.4.6 RC1 的可移植备份及双库恢复，验证原路径、人工复核和续学。 |
| 安全及恢复 / Security and recovery | 合成账号及工作区隔离、会话撤销、删除账本、旧备份恢复、账本保护和 Docker 扫描有测试。独立审计及异地生产恢复待签核。 |
| 治理 / Governance | 候选基线的全库 Python 分支覆盖为 4,936 / 6,884（71.7%）。核心安全决策 100%、变更模块 85% 以及热点有害耦合降低 20% 暂无达标证据。 |
| 真实模型 / Live provider | 用 DeepSeek Flash 和两个临时工作区完成合成课程生成、题目对齐、固定开放题判分和续学。共 4 次供应商请求，输入 5,088 tokens，输出 1,514 tokens；固定题判为通过并标注模型复核。复测确认重启及恢复后，作答回执和课程状态仍可读取。 |
| 现场 / Field testing | 实体 iOS/Android 和真人延迟掌握待实测。 |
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
| FIX206-05 | 跨卡组同一词义对的反向题面曝光纳入 15 分钟窗口。倒置卡片顺序仍算辅助，窗口结束后可重新取得独立证据。 |
| 其余原始编号 | 缺原始记录，保留待比对状态。 |

V0.4.6 is the formal maintenance release. Its engineering evidence includes the DeepSeek Flash smoke test with synthetic study materials. Independent security sign-off, off-site production recovery and the complete original findings register remain separate evidence gaps.
