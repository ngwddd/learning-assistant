# -*- coding: utf-8 -*-
"""工具注册表：只有数据，不含实现。

从 server.py 拆出来的（第 36 轮解耦）。handler 是函数名字符串，
由 server 启动时按名字解析 —— 加一个工具只改这个文件。
"""


from plan_contracts import ANSWER_VERIFICATION, PRACTICE_ROLE, PROBLEM_LABEL
from plan_contracts import ASSESSMENT_PROFILE, ASSESSMENT_TAGS, CHECKPOINT_RESULTS, PLAN_PROPERTIES, PLAN_REQUIRED
from plan_contracts import LESSON, MEASUREMENT_DATA, REQUIRED_CRITERIA


def specs(env):
    TASK_KINDS = env.get("TASK_KINDS")
    daily_params = {'session_id': {'type': 'string'}, 'minutes': {'type': 'integer', 'minimum': 1},
                    'extension_minutes': {'type': 'integer', 'minimum': 0}, 'lesson_only': {'type': 'boolean'}}
    return [
        ('session_open', '开一个学习项目（七段的 A 段）。存用户原话，不做任何解释。', 't_session_open', {'title': {'type': 'string', 'pattern': r'\S'}, 'raw_goal': {'type': 'string', 'pattern': r'\S'}}, ['raw_goal']),
        ('goal_confirm', '确认目标：终点 / 期限 / 每周小时 / 硬约束 / 备选判据。确认后自动 A→B。起点和时间可稍后补充。', 't_goal_confirm', {'session_id': {'type': 'string'}, 'terminal': {'type': 'string'}, 'baseline': {'type': 'string'}, 'deadline': {'type': 'string'}, 'hours_week': {'type': 'number', 'minimum': 0, 'maximum': 60}, 'constraints': {'type': 'object', 'properties': {'assessment_profile': {'anyOf': [ASSESSMENT_PROFILE, {'type': 'null'}]},
          'required_mastery': {'enum': ['independent', 'delayed', 'transfer', None]},
          'daily_minutes': {'type': ['integer', 'null'], 'minimum': 1}, 'required_criteria': {'anyOf': [REQUIRED_CRITERIA, {'type': 'null'}]}, 'standard_based': {'type': ['boolean', 'null']}}}, 'success_backup': {'type': 'string'}}, ['session_id', 'terminal']),
        ('learning_state', '找回学习会话。无 session_id 时可按标题或目标搜索。有 session_id 时可用 summary_only=true，只取当前进度和下一步。', 't_learning_state',
         {'session_id': {'type': 'string', 'minLength': 1}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50},
          'query': {'type': 'string'}, 'summary_only': {'type': 'boolean'}}, []),
        ('plan_launch', '发布模型生成的教学草案，一次保存路径、讲解和练习；preview=true 可先检查。先确认目标，小目标可只填一个阶段。指定考试须有范围和题型来源；普通课程可直接发布。更新时传 base_version。', 't_plan_launch',
         PLAN_PROPERTIES, PLAN_REQUIRED),
        ('plan_upgrade_preview', '只读转换旧路径为新版草案，返回待核对的旧判据和当前版本。审阅并补首练后，用 plan_launch 发布。', 't_plan_upgrade_preview',
         {'session_id': {'type': 'string', 'minLength': 1}}, ['session_id']),
        ('term_upsert', '写一张术语消歧卡：这个词可能几个意思，这次选哪个，依据是什么。', 't_term_upsert', {'session_id': {'type': 'string'}, 'term': {'type': 'string'}, 'senses': {'type': 'array', 'minItems': 1, 'items': {'type': 'object',
            'description': '每个义项填写 label 与 def'}}, 'chosen': {'type': 'string'}, 'basis': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'term', 'senses', 'chosen']),
        ('note_upsert', '写笔记：brief（领域简报）/ backdrop（领域底色）/ weekly（周报）/ report（结课）。写 brief 后自动 B→C。', 't_note_upsert', {'session_id': {'type': 'string'}, 'kind': {'type': 'string', 'enum': ['brief', 'backdrop', 'weekly', 'report']}, 'body_md': {'type': 'string', 'maxLength': 100000}, 'audience': {'type': 'string'}, 'sources': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'kind', 'body_md']),
        ('note_get', '读最近的同类笔记，可用 audience 选择受众。', 't_note_get', {'session_id': {'type': 'string'}, 'kind': {'type': 'string'}, 'audience': {'type': 'string'}}, ['session_id', 'kind']),
        ('map_upsert', '写领域导图（节点 + 前置边），整体替换，版本号自增。', 't_map_upsert', {'session_id': {'type': 'string'}, 'nodes': {'type': 'array', 'items': {'type': 'object'}}, 'edges': {'type': 'array', 'items': {'type': 'array'}}}, ['session_id', 'nodes']),
        ('map_get', '读当前导图。', 't_map_get', {'session_id': {'type': 'string'}}, ['session_id']),
        ('gate_record', '记录方案闸门五维分数 measurable、feasible、evidence、prereq、risk，各 0–5。只记录，不判定。', 't_gate_record', {'session_id': {'type': 'string'}, 'stage': {'type': 'string', 'enum': ['B', 'C', 'E', 'F']}, 'dims': {'type': 'object'}, 'reasons': {'type': 'object'}, 'risks': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'stage', 'dims']),
        ('path_compile', '编译正式路径：校验 schema / 边闭合 / 每节点有门 / 已有 C 段闸门，通过后自动 C→D。', 't_path_compile', {'session_id': {'type': 'string'}, 'spec': {'type': 'object'}, 'skip_baseline': {'type': ['string', 'boolean']}, 'skip_research': {'type': 'string', 'minLength': 1}, 'force': {'type': 'boolean'}}, ['session_id', 'spec']),
        ('task_add', '出一道题（日常段的原料）。hints 给三级提示，只指方向不给答案。', 't_task_add', {'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'prompt': {'type': 'string'}, 'kind': {'type': 'string'}, 'task_kind': {'type': 'string', 'enum': list(TASK_KINDS)}, 'samples': {'type': 'integer', 'minimum': 1}, 'ref_answer': {'type': 'string'}, 'due_at': {'type': 'string'}, 'est_minutes': {'type': 'number', 'minimum': 0}, 'assessment': ASSESSMENT_TAGS, 'verification': ANSWER_VERIFICATION, 'practice_role': PRACTICE_ROLE, 'problem_family': PROBLEM_LABEL, 'transfer_context': PROBLEM_LABEL,
          'transfer_criterion': {'type': 'string', 'maxLength': 512}, 'terms': {'type': 'array', 'items': {'type': 'string'}}, 'hints': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'node_code', 'prompt']),
        ('task_next', '取今天的题（先到期复习，再新题），按分钟预算限题量。', 't_task_next', daily_params, ['session_id']),
        ('attempt_log', '记一次作答：提示级 / 用时 / 结果。教练判分须提供独立的 judge_reason。', 't_attempt_log', {'task_id': {'type': 'string'}, 'answer': {'type': 'string'}, 'judge_reason': {'type': 'string'}, 'hint_level': {'type': 'integer', 'minimum': 0, 'maximum': 3}, 'elapsed_s': {'type': 'integer', 'minimum': 0}, 'result': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'note': {'type': 'string'}, 'judged_by': {'type': 'string'}}, ['task_id', 'result']),
        ('evidence_read', '读证据：按 if 分支，有就读、没有就标记不可用（不影响路径成立）。', 't_evidence_read', {'session_id': {'type': 'string'},
         'judgment_history': {'type': 'object', 'additionalProperties': False, 'properties': {
             'task_id': {'type': 'string', 'minLength': 1}, 'since': {'type': 'string', 'maxLength': 10},
             'until': {'type': 'string', 'maxLength': 10}, 'before': {'type': 'integer', 'minimum': 1,
                                                              'maximum': 9223372036854775807},
             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}},
          'kinds': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id']),
        ('template_io', '隔离区模板：save / review / list / load。template_review 是审核快捷入口。', 't_template_io', {'action': {'type': 'string', 'enum': ['save', 'review', 'list', 'load']}, 'key': {'type': 'string'}, 'body': {'type': 'object'}, 'notes': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['approved', 'rejected']}, 'reason': {'type': 'string'}}, ['action']),
        ('backup_io', '建立或列出快照。恢复由用户在本机终端通过 --restore 确认。', 't_backup_io', {'action': {'type': 'string', 'enum': ['snapshot', 'list', 'restore']}, 'scope': {'type': 'string', 'enum': ['main', 'tpl']}, 'snapshot': {'type': 'string'}, 'confirm': {'type': 'boolean'}}, ['action']),
        ('day_start', '安排一次学习。minutes 是本次基础分钟；extension_minutes 是当日额外分钟，将与本次基础分钟相加，可用 0 撤回；lesson_only 可先只读讲解。', 't_day_start', daily_params, ['session_id']),
        ('lesson_get', '读取讲解。学习者确认读完传 completed=true；确认回看后，用 review_terms 提交本课到期术语。', 't_lesson_get',
         {'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'completed': {'type': 'boolean'},
          'content_digest': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
          'review_terms': {'type': 'array', 'minItems': 1, 'maxItems': 4,
                           'items': {'type': 'string', 'minLength': 1}},
          'elapsed_s': {'type': 'integer', 'minimum': 0}}, ['session_id', 'node_code']),
        ('lesson_upsert', '在当前路径补充或修正一个能力点的讲解、独立例题和资源引用。', 't_lesson_upsert',
         {'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'base_version': {'type': 'integer', 'minimum': 1},
          'teaching': LESSON}, ['session_id', 'node_code', 'base_version', 'teaching']),
        ('hint_next', '要下一级提示：一次只给一级（H1→H2→H3），用完就说到头了。', 't_hint_next', {'task_id': {'type': 'string'}}, ['task_id']),
        ('explain', '给完整解析。给完必须换一道同考点新题，否则不算会。', 't_explain', {'task_id': {'type': 'string'}}, ['task_id']),
        ('finish', '提交原答案。带预设答案键时自动判分；开放题可由教练提交 result 和 judge_reason，或留待复核。', 't_finish', {'task_id': {'type': 'string'}, 'result': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'elapsed_s': {'type': 'integer', 'minimum': 0}, 'note': {'type': 'string'}, 'answer': {'type': 'string'}, 'judge_reason': {'type': 'string'}, 'judged_by': {'type': 'string'}, 'wrap_up': {'type': 'boolean'}}, ['task_id']),
        ('week_report', '出周报卡：本周做题数、独立完成数、提示分布、最薄弱两处、下周建议。', 't_week_report', {'session_id': {'type': 'string'}}, ['session_id']),
        ('band_gate', '出过关卡：当前没过的阶段带、要过的项目、规则。', 't_band_gate', {'session_id': {'type': 'string'}}, ['session_id']),
        ('checkpoint_record', '记录当前阶段检查的学习者产物和逐项判定。每项给证据；缺证据用 undecidable。所有必填项有据通过才解锁下一阶段。', 't_checkpoint_record',
         {'session_id': {'type': 'string'}, 'band_code': {'type': 'string'},
          'submission': {'type': 'string'}, 'submission_artifact_id': {'type': 'string', 'minLength': 1},
          'results': CHECKPOINT_RESULTS, 'measurement_data': MEASUREMENT_DATA,
          'measurement_artifact_id': {'type': 'string', 'minLength': 1}},
         ['session_id', 'band_code']),
        ('graduation', 'F 段完成后生成并记录结课卡；preview=true 可查看当前总结。', 't_graduation', {'session_id': {'type': 'string'}, 'preview': {'type': 'boolean'}}, ['session_id']),
        ('verify_artifacts', '核对会话登记的文件或指定阶段关联的文件是否仍存在、哈希是否一致。', 't_verify_artifacts', {'session_id': {'type': 'string'}, 'band_code': {'type': 'string'}}, ['session_id']),
        ('attach_artifact', '登记一份产物（作业文件/代码/文书）：算 sha256 入库，改过就对不上。', 't_attach_artifact', {'session_id': {'type': 'string'}, 'name': {'type': 'string'}, 'path': {'type': 'string'}, 'task_id': {'type': 'string'}}, ['session_id', 'name', 'path']),
        ('list_artifacts', '列这个会话登记过的全部产物（名称/哈希前缀/大小）。', 't_list_artifacts', {'session_id': {'type': 'string'}}, ['session_id']),
        ('judge_answer', '对最近一次作答做判定：必须先交过答案，判定和理由一起落库。', 't_judge_answer', {'session_id': {'type': 'string', 'minLength': 1}, 'task_id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'reason': {'type': 'string'}, 'checks': {'type': 'array'}}, ['session_id', 'task_id', 'verdict', 'reason']),
        ('task_drop', '删一道还没作答的题（换题、清理占位题）。有作答的会被拒绝。', 't_task_drop', {'session_id': {'type': 'string', 'minLength': 1}, 'task_id': {'type': 'string'}}, ['session_id', 'task_id']),
        ('goal_feasibility', '期限内的目标现不现实：输入当前/目标成绩与周数，按文献速率给出判定与合理期限。', 't_goal_feasibility', {'current': {'type': 'string'}, 'target': {'type': 'string'}, 'weeks': {'type': 'number'}, 'age': {'type': 'number'}, 'sex': {'type': 'string'}, 'training_years': {'type': 'number'}}, ['current', 'target', 'weeks']),
        ('brief_check', '检查简报合规：受众 / 术语 / 判据 / 周期 / 投入 / 冲突，六类缺一不可（每类可有多种写法）。', 't_brief_check', {'session_id': {'type': 'string'}, 'audience': {'type': 'string'}}, ['session_id']),
        ('source_dig', '扫本地语料，列出与关键词相关的材料（只回路径/大小/命中词，不回原文）。', 't_source_dig', {'session_id': {'type': 'string'}, 'root': {'type': 'string'}, 'keywords': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': {'type': 'string', 'maxLength': 128, 'pattern': r'\S'}}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}, 'max_files': {'type': 'integer', 'minimum': 1, 'maximum': 5000}, 'exts': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'root', 'keywords']),
        ('research_log', '记一条调研：问了什么、查到什么、来源在哪、哪些结论互相打架。出新路径前必须至少一条。', 't_research_log', {'session_id': {'type': 'string'}, 'question': {'type': 'string'}, 'findings': {'type': 'array'}, 'sources': {'type': 'array'}, 'conflicts': {'type': 'array'}, 'decision': {'type': 'string'}, 'dig_id': {'type': 'string'}}, ['session_id', 'question']),
        ('research_list', '读这个会话的全部调研记录。', 't_research_list', {'session_id': {'type': 'string'}}, ['session_id']),
        ('pause_session', '让路：到某天之前不出日常任务（考试周 / 比赛周）。', 't_pause_session', {'session_id': {'type': 'string'}, 'until': {'type': 'string', 'pattern': r'^\d{4}-\d{2}-\d{2}$'}}, ['session_id', 'until']),
        ('resume_session', '取消让路，立刻恢复出题。', 't_resume_session', {'session_id': {'type': 'string'}}, ['session_id']),
        ('pass_band_manual', '用户确认外部测评后的例外放行。需 confirm_external=true 和证据说明。', 't_pass_band_manual', {'session_id': {'type': 'string'}, 'band_code': {'type': 'string'}, 'note': {'type': 'string'}, 'confirm_external': {'type': 'boolean'}}, ['session_id', 'band_code']),
        ('template_review', '模板人工审核：approved / rejected，落 tpl_review。', 't_template_review', {'key': {'type': 'string'}, 'verdict': {'type': 'string'}, 'reason': {'type': 'string'}}, ['key']),
    ]
