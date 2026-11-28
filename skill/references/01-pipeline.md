# 01 · 教学路径与工具流程

普通课程的开课顺序是 `session_open` → `goal_confirm` → `plan_launch`。模型决定教学内容、学习顺序和参考资料。调研笔记、简报和方案评分按需要记录。复杂领域可用 `research_log` 保存实际发现，用 `note_upsert(kind="brief")` 保存面向学习者的简报。

确认目标后会话到 B。写简报可进入 C，课程发布可从 B 或 C 直接进入学习阶段 D。续学先用 `learning_state(session_id=..., summary_only=true)` 拿当前阶段与下一步。若返回 `paused_until`，说明还在暂停中。若下一步是 `judge_answer`，按 `pending_answer` 补写判决和理由。调整路径或展示完整课程时使用普通 `learning_state`。日常派课用 `day_start`。阶段验收后用 `week_report` 复盘，`band_gate` 确认就绪后通过 `graduation` 结课。暂停可用 `pause_session`，到期或调用 `resume_session` 后恢复。

`path_compile` 供直接提交旧式 PathSpec 的调用者使用。该入口沿用简报、调研和方案评分契约。

## 模型提交的教学草案

`plan_launch` 按目标和资料编译整条教学链路。时间可在学习过程中补充或修改。按需要提交一到七个 `bands`，小目标可只用一个。每个阶段要有以下字段。

- `name` 和 `skills`。每个能力点用 `code`、`name`、`practice`、`minutes` 描述，前置能力通过 `requires` 引用编号，例如 `["n01"]`。默认教学模式还需要 `teaching={explanation,minutes,example:{prompt,walkthrough}}`，可附常见误区和资源编号。能力点工时包含讲解。用户明确只想做题时，可选 `teaching_mode="practice_only"`。
- `checkpoint.task` 是用户实际要做的检查任务。`checkpoint.criteria` 给出至少一条能据产出判断的标准。有明确检查时间时，可同时填写 `checkpoint.minutes` 和 `checkpoint.retest_minutes`。
- `first_exercises` 严格对照首个已解锁能力点及其讲解，题面所需概念、事实和操作都要在讲解或已掌握的前置中出现。需要新概念就安排到后面的能力点。提供题面、预计时间、参考答案和逐步提示。题目和讲解可以分次完成。可精确核对的短答题用 `verification={type:"numeric",expected:"4.2",tolerance:0.01}` 或 `{type:"exact",expected:"合并同类项"}`。提交原答案时由工具核对，迁移题用 `practice_role="transfer"`，并填写与先前练习相同的 `problem_family` 和不同的 `transfer_context`，以及可核对的 `transfer_criterion`。普通题也可标注这两个字段，便于后续判断。数字可用科学计数法，编程标识符等精确文本题应设置 `case_sensitive=true`。通过 `practice_exercises` 为后续能力点预备练习，每点通常给两道不同题。同一能力点在两个数组中合计最多三题。发布前可用 `preview=true` 查看草案问题和 `nodes_without_practice`。
- 阶段检查也逐项用同样方法核对：把每条 `checkpoint.criteria` 对回本阶段或前面课程里的具体讲解及示例，缺内容就补教学或缩小判据。给新课填写 `teaching.terms` 和练习的 `terms`，阶段判据可用 `criterion_alignment={"c1":{"nodes":["n01"],"terms":["垂直线"]}}` 指向已经讲解的能力。系统会检查声明的术语及明确出现在其他课的量化要求。模型仍要检查含义、难度和是否实际教到了。
- 用户给的材料与模型检索到的来源写入 `research_log`。有效资料填入 `resources`，定位用网址、章节或页码，讲解通过 `teaching.resource_ids` 引用相关条目。有限资料的课程先按可核查范围展开。需要时用 `out_of_scope` 说明暂不覆盖的内容。
- `weeks`、`sessions_per_week`、`session_minutes` 和 `first_session_minutes` 都是排课建议。按周可投入时间估算总课次，缺周预算时按自定节奏。期限或单次时间紧张时先发布课程，再分次学习、临时延长或改日期。日上限明确设置时仍生效，可用 `goal_confirm.constraints.daily_minutes=null` 撤回。

### 术语铺底

`teaching.terms` 列出讲解用到的术语，`new_terms` 标出本课首次引入的词。旧词要在前置能力的讲解中已登记。每个新词写一张 `cards` 对象，例如 `{"term":"振膜","oneline":"来回运动并推空气的薄片","contrast":"它直接推动空气","alias":"发声膜"}`。用白话解释，别名可省略。每课默认最多四个新词，可以通过 `max_new_terms` 设置更低的上限。没有新词时填写空数组。通读讲解与例题，必要的隐含专业词也应显式标出或改成白话。

工具生成前置边、权重、阶段工时和 PathSpec。发布后用 `card` 和 `first_session` 开始。调整之前读取 `learning_state` 并提交当前 `base_version`，相同草案重发会返回生效版本。新版本发布时替换旧待做题，已记录的作答与阶段检查仍可追溯。内容和名称都相同的课会保留已读状态和术语回看进度。
阶段检查与判据来自这条路径。能力练习就绪后，用 `band_gate` 取判据编号。收集到真实产物后，调用 `checkpoint_record(submission, results)`，每个编号分别填 `status` 和可核对的 `evidence`。文件作业可用 `submission_artifact_id` 或每项的 `artifact_id` 关联 `attach_artifact` 记录。判不出来记录 `undecidable`，并说清欠哪项材料。阶段检查未通过时，可按证据补充练习，再提交检查。

## 外部标准与确定性测量

- 需要按标准练习时，在目标约束标 `standard_based=true`，在路径写 `guideline_basis={title,edition,source,as_of}`。用实际核对日期，资料不齐时说明限制。
- 从用户确认的终点中提取明确列出的验收项，先用 `goal_confirm` 保存为 `required_criteria`。阶段的 `checkpoint.covers` 用 `c1` 等判据 ID 映射到每条必查项的原名，例如 `{"c1":"竖线偏移 ≤0.5mm"}`。判据按输入顺序编号，发布回执的 `checkpoints[].criteria` 给出编号和文本。判据与必查项原文一致时可自动映射。
- 需要精确复算的判据加入 `checkpoint.numeric_rules`。支持事件次数、每有效分钟事件率、最长观察间隔、活动占比、平均绝对误差、最大绝对误差和预报指标。预报按判据提交，例如 `forecasts_by_criterion={"c1":[{"probability":0.7,"observed":true}]}`。可用 `hit_rate`、`false_alarm_rate`、`false_alarm_ratio` 或 `brier`。误报率按实际未发生次数作分母，误报比按预报为发生的次数作分母。样本不足时标为待确认。分类指标可设 `probability_threshold`，默认 0.5。
- 试做成功率用 `metric="success_rate"`。例如 `trials={"c1":{"successes":8,"attempts":10},"c2":{"successes":7,"attempts":10}}`。每项按自己的尝试次数计算，`min_samples` 指该项最少尝试次数，可与其他数字判据一起验收。
- 测量数据使用 `duration_seconds`、`event_seconds`、`active_intervals` 或 `errors_by_criterion={"c1":[0.4,-0.5],"c2":[0.8,-0.7]}`。同类规则只有一条时兼容原数组 `errors` / `forecasts`。区间用 `min` 与 `max` 表达，端点包含在内。自报通过也只回诊断。用于阶段判定的 JSON 先 `attach_artifact`，再传 `measurement_artifact_id`。人工判据仍需给实际作品和观察。听觉或视觉判据在草案配置 `checkpoint.sensory_evidence={"c1":"audio","c2":"image"}`。验收时附原始文件 ID 和可复核的观察。由具备相应输入能力的模型或人工查看原件。

当事件时间和活动区间同时提供时，最长间隔取两套数据算出的较大值。活动区间还要与事件流相符。为混合数据配置 `event_gap_tolerance_seconds` 或有上限的 `max_gap_seconds`，供工具核对没有事件支持的活动时长。混合资料缺少这一约束时，活动比例与活动速率只能记为待确认。

## 范围与题型证据

指定课程、考试或资料出题时，在 `goal_confirm.constraints.assessment_profile` 写 `units`、`excluded_units`、`language` 和 `format`。使用明确的章节编号、语言和题型名称。

- 考试范围和样题可用在线链接。使用本地材料时先用 `source_dig`，在调研记录里传命中的相对路径和扫描号。只有明确要求本地材料时才设置 `require_local_scan=true`。扫描命中只能说明候选相关，范围须以大纲或用户确认的正式通知为依据。题型以样题或评分说明为依据。
- 用 `research_log.sources` 记录两类对象。可写 `quote` 和 `locator` 提供出处。对本地扫描命中的 UTF-8 材料，工具可核对引文是否出现。在线引文需要模型查看原网页。范围证据用 `{kind: "scope", locator, observed, units}`。题型证据用 `{kind: "question_style", locator, observed, language, format}`。本地来源另填扫描结果里的相对 `path`，并在同条记录传 `dig_id`。只记录需要的 定位和口径，避免整段复制资料。
- 首练和后续出题都使用 `assessment={unit, language, format}`。题面使用已确认的题型语言。没有匹配证据时，先向用户说明要补大纲或样题。范围更新后需重编译再派题。

## 每一步的自检问题

- 这一步的产物，用户看得懂吗？（看不懂就是没做完）
- 这个产物里有没有「我不确定」被写成了肯定句？
- 如果用户现在问「为什么是这样」，我能指到具体证据吗？

三条有一条答不上，就不要进下一步。

## 常见的违规

| 违规 | 长什么样 | 正确做法 |
|---|---|---|
| 跳段 | 没 brief 直接出方案卡 | 先跑 B 段，哪怕只写三行 |
| 假证据 | 「推荐《XX 训练法》」但没查过 | 查不到就写「这类资源我没查到可靠版本」 |
| 自判 | 「综合来看这条路可行」 | 只报分数、理由、风险，判定交给用户 |
| 抢答 | 用户刚说完题目，就把解法写出来 | 等用户说「卡住」，或等计时结束 |
