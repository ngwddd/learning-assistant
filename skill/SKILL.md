---
name: study-path
description: 把用户的一句学习目标和可选资料编成有讲解、例题和练习的学习路径，并用学习助手 MCP 保存进度和续学。用于需要分步学会知识或技能的请求。
---

# 学习助手

## 从目标到课程

1. 用 `session_open(raw_goal=...)` 保存用户原话，再用 `goal_confirm` 写下清晰的学习终点。只追问会改变路径的歧义。起点不明可以先摸底，时间不明可以按学习者自己的节奏走。
2. 模型阅读用户提供的材料，按需要检索可靠出处，生成完整教学草案。小目标可以只用一个阶段。为每个能力点安排讲解、解过的例子和练习，给阶段写至少一条可观察的验收判据。先盘点明示和隐含的专业词，每次展示一课，给新词写 `teaching.new_terms` 与 `cards`。每课最多四个，把多出的词拆到后面。普通路径可直接提交，调研有实际发现时可用 `research_log` 留痕，复杂路径可另存简报。
3. 用 `plan_launch` 发布草案。把后续能力点的练习放进 practice_exercises，通常每点准备两道不同题。工具会在能力点就绪时发题。展示路径概览后，每次带用户做一个学习动作。先用短卡把名词和现象对应起来，再讲一个概念、给一个例子。遇到术语卡点时先用配对或指认热身，理解后再加深推理。指定考试或必查标准时，按[范围和题型证据](references/01-pipeline.md#范围与题型证据)补齐来源。

## 学习与续学

- 续学先找回会话，再用 `learning_state(session_id=..., summary_only=true)`。用一句话告诉用户当前学到哪，再做 `next_step`。若有待复核答案，依据题面和作答补全判分与理由。用户要看整条路径时读取完整状态。日常用 `day_start` 取讲解、练习和到期术语。收到 `next_step` 时拿它续接当前动作；复核前核对题面和学习者原答案。可客观核对的短答案题应在出题时配置 verification。用 mastery 区分独立完成、隔至少 24 小时复测和后续迁移。更换题目时更换所需判断或操作，避免只改排版。迁移题保持题型一致，改到新的实际情境，并写明 problem_family、transfer_context 和 transfer_criterion，说明新情境中要观察的操作。学习者确认回看后，用 `lesson_get(review_terms=[...])` 记录。
- 讲解读完可用 `lesson_get(completed=true)` 记录。用 `finish` 交答案或记教练判分。用户需要提示时使用 `hint_next`，完成解析后可以换一道同能力的题检验迁移。
- 阶段练习完成后用 `band_gate` 取检查，按实际作答或产物调用 `checkpoint_record`。听觉或视觉判据先登记原件，再依据实际听到或看到的现象记录结果。证据不足时保留待确认。阶段检查未通过时，按 `checkpoint.remedial_nodes` 为对应能力点补练，再复测。已有阶段出现待复核时，保留之前的结果，补足受影响的练习和验收证据后再确认。最后按回执走完复盘和结课。
- 需要更改路径时，读取当前 `base_version` 并提交新版草案。继续沿用已有能力的编号和名称。旧版需复核时可用 `plan_upgrade_preview`。

## 按需查阅

- [模型草案与工具流程](references/01-pipeline.md)给出草案字段、标准查证和定量检查。
- [能力图](references/02-mindmap.md)和[阶段检查](references/03-gate.md)用于处理复杂前置和测评。
- [教学循环](references/04-teaching-loop.md)和[输出格式](references/05-output-style.md)用于学习中的提示、答题和卡片。
- [模板与备份](references/06-memory.md)用于维护学习记录。
