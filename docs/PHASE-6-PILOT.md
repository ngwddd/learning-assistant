# 阶段 6 · 本地试点与盲评操作

本地脚本读取操作者准备的匿名化 JSON，无后台上传。请将文件保存在仓库外。只纳入明确同意且尚未退出的学习者。对照组分配、身份映射及同意记录由试点负责人在独立受控存储中保存。

## 文件和评阅

- 根级字段为 protocol、data、participants、reviewers、teaching_staff、observations、reviews。protocol 使用 phase6-recall-v1，data 使用 synthetic 或 pilot_pseudonymous。
- 学习者与评阅者的 id 独立使用随机 32 位十六进制标识；观察记录使用第三类随机标识。学习者字段为 id、arm、consented、consented_at、withdrawn。arm 为 control 或 intervention。reviewers 记录 id，teaching_staff 保存授课、分组或出题人员的标识，并从可评分人员中排除。
- observations 保存 id、participant、item、window、baseline_at、tested_at、answer、exposure、assisted。缺测时 tested_at 为空，另写 missing_reason。时间使用带时区的实际时钟。exposure 为 none_reported、additional 或 unknown。拒绝记录明确同意之前的基线。
- 使用 python -X utf8 scripts/phase6_study.py blind 数据文件 生成盲评材料。材料含独立观察 ID、题目、量表、作答及摘要，省略分组、学习者标识及时间。发出前由操作人检查是否存在作答中的身份线索。
- 独立人员各填一条 reviews 记录，字段为 observation、reviewer、reviewed_at、blinded、rubric_version、evidence_digest、checks、reason。checks 按固定判据 ID 填 pass、fail 或 insufficient。至少两位独立评阅者结论一致才计量；冲突保持未测量，另记分歧。评分人员标识、盲评声明及时间由试点操作人核验。
- 使用 python -X utf8 scripts/phase6_study.py report 数据文件 生成分组计数。主分类沿用冻结协议，排除标记可以重叠。报表显示计划数、可测量数、分类和排除原因。只在预先确定的试点条件下比较两组结果，公开时去掉可能暴露个人身份的小分组。

[固定题与量表](phase6-pilot-rubrics-v1.json)提供数学证明、Python 边界和英语回忆的初始试点案例。同一学习者参加多次测量时，需要事先冻结不同且等难的题目，并验证材料没有暴露正式测试答案。原始学习者、评阅和远端记录本版为空。
