# 阶段 6 · 冻结计划、封存观察与独立盲评

脚本在本地读写标准输出。试点负责人在仓库外的受控存储保存身份映射、知情同意、随机分组、计划和观察文件。各时点摘要须由独立记录或有版本记录的私有存储保存。

1. **冻结计划。** 计划 JSON 包含 protocol、data、frozen_at、participants、slots。protocol 为 phase6-recall-v1。data 为 synthetic 或 pilot_pseudonymous。参与者包含随机 id 与 arm，arm 为 control 或 intervention。每个计划任务包含独立 id、participant、item、baseline_item、window 和 window_closes_at。所有时间含时区。运行 `python -X utf8 scripts/phase6_study.py freeze 计划文件`，在测量开始前独立保存 plan_digest。
2. **封存观察。** 观察文件含 protocol、data、sealed_at、participants、reviewers、teaching_staff、observations 以及评阅阶段才加入的 reviews。参与者声明 consented、consented_at、withdrawn；评阅者只登记随机 id。观察项保存 id、participant、item、window、baseline_at、tested_at、answer、exposure 与 assisted。显式缺测用空 tested_at 和 missing_reason。同意后才记录作答。退出后删除对应观察与评阅，按留存协议封存新一批记录。
3. **校验窗口。** 窗口结束后运行 `python -X utf8 scripts/phase6_study.py seal 计划文件 --records 观察文件 --plan-digest 冻结摘要`，在发出盲评包前独立保存 records_digest。所有 ID 为 32 位随机十六进制。未提交观察的预定任务计作 missing_record，退出和未同意也单列，均计入预定分母。
4. **独立盲评。** 用同一命令的 blind 模式再加 `--records-digest 封存摘要`，导出盲评包。分组、时间和参与者标识不出包。负责人另检查自由文本可能暴露的身份信息。每位评阅者填写 observation、reviewer、reviewed_at、blinded、rubric_version、evidence_digest、checks、reason。逐项填 pass、fail 或 insufficient。最终等级相同但判据不一致，继续标记分歧。
5. **汇总。** 用同样参数的 report 模式读取新增评阅，保留预定分母、有效测量数、各分类及重叠排除。观察、分组与时间不能用新增评阅覆盖。盲评摘要与独立封存摘要分别验证，前者绑定题目、量表与作答，后者绑定原始实验数据。摘要由操作者在规定时点独立保存，不能认证操作者身份或自行证明记录时间。

[冻结题组](phase6-pilot-rubrics-v2.json)为数学、Python 和英语各提供一对候选题。计划要求同一学习者在同一题型家族只做一个延迟窗口，避免 24 小时复测强化 7 天结果。试点前需用独立样本检查两题难度及评阅一致性。0.1.5 的预备数据缺少独立计划或封存证据时，不作为新协议下的真人结果。
