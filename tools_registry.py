"""MCP presentation metadata and dynamic handler bindings."""

from learning_contracts.operations import operation_inputs

_TOOLS = (
    ('session_open', '开一个学习项目（七段的 A 段）。存用户原话，不做任何解释。', 't_session_open'),
    ('goal_confirm', '确认目标：终点 / 期限 / 每周小时 / 硬约束 / 备选判据。确认后自动 A→B。起点和时间可稍后补充。', 't_goal_confirm'),
    ('learning_state', '找回学习会话。无 session_id 时可按标题或目标搜索。有 session_id 时可用 summary_only=true，只取当前进度和下一步。', 't_learning_state'),
    ('plan_launch', '发布模型生成的教学草案，一次保存路径、讲解和练习；preview=true 可先检查。先确认目标，小目标可只填一个阶段。指定考试须有范围和题型来源；普通课程可直接发布。更新时传 base_version。', 't_plan_launch'),
    ('plan_upgrade_preview', '只读转换旧路径为新版草案，返回待核对的旧判据和当前版本。审阅并补首练后，用 plan_launch 发布。', 't_plan_upgrade_preview'),
    ('term_upsert', '写一张术语消歧卡：这个词可能几个意思，这次选哪个，依据是什么。', 't_term_upsert'),
    ('note_upsert', '写笔记：brief（领域简报）/ backdrop（领域底色）/ weekly（周报）/ report（结课）。写 brief 后自动 B→C。', 't_note_upsert'),
    ('note_get', '读最近的同类笔记，可用 audience 选择受众。', 't_note_get'),
    ('map_upsert', '写领域导图（节点 + 前置边），整体替换，版本号自增。', 't_map_upsert'),
    ('map_get', '读当前导图。', 't_map_get'),
    ('gate_record', '记录方案闸门五维分数 measurable、feasible、evidence、prereq、risk，各 0–5。只记录，不判定。', 't_gate_record'),
    ('path_compile', '编译正式路径：校验 schema / 边闭合 / 每节点有门 / 已有 C 段闸门，通过后自动 C→D。', 't_path_compile'),
    ('task_add', '出一道题（日常段的原料）。hints 给三级提示，只指方向不给答案。', 't_task_add'),
    ('task_next', '取今天的题（先到期复习，再新题），按分钟预算限题量。', 't_task_next'),
    ('attempt_log', '记一次作答：提示级 / 用时 / 结果。教练判分须提供独立的 judge_reason。', 't_attempt_log'),
    ('evidence_read', '读证据：按 if 分支，有就读、没有就标记不可用（不影响路径成立）。', 't_evidence_read'),
    ('template_io', '隔离区模板：save / review / list / load。加载和审核可指定 version；多版本模板审核必须指定已核对的版号。', 't_template_io'),
    ('backup_io', '建立或列出快照。恢复由用户在本机终端通过 --restore 确认。', 't_backup_io'),
    ('day_start', '安排一次学习。minutes 是本次基础分钟；extension_minutes 是当日额外分钟，将与本次基础分钟相加，可用 0 撤回；lesson_only 可先只读讲解。', 't_day_start'),
    ('lesson_get', '读取讲解。学习者确认读完传 completed=true；确认回看后，用 review_terms 提交本课到期术语。', 't_lesson_get'),
    ('lesson_upsert', '在当前路径补充或修正一个能力点的讲解、独立例题和资源引用。', 't_lesson_upsert'),
    ('hint_next', '要下一级提示：一次只给一级（H1→H2→H3），用完就说到头了。', 't_hint_next'),
    ('explain', '给完整解析。给完必须换一道同考点新题，否则不算会。', 't_explain'),
    ('finish', '提交原答案。带预设答案键时自动判分；开放题可由教练提交 result 和 judge_reason，或留待复核。', 't_finish'),
    ('week_report', '出周报卡：本周做题数、独立完成数、提示分布、最薄弱两处、下周建议。', 't_week_report'),
    ('band_gate', '出过关卡：当前没过的阶段带、要过的项目、规则。', 't_band_gate'),
    ('checkpoint_record', '记录当前阶段检查的学习者产物和逐项判定。每项给证据；缺证据用 undecidable。所有必填项有据通过才解锁下一阶段。', 't_checkpoint_record'),
    ('graduation', 'F 段完成后生成并记录结课卡；preview=true 可查看当前总结。', 't_graduation'),
    ('verify_artifacts', '核对会话登记的文件或指定阶段关联的文件是否仍存在、哈希是否一致。', 't_verify_artifacts'),
    ('attach_artifact', '登记一份产物（作业文件/代码/文书）：算 sha256 入库，改过就对不上。', 't_attach_artifact'),
    ('list_artifacts', '列这个会话登记过的全部产物（名称/哈希前缀/大小）。', 't_list_artifacts'),
    ('judge_answer', '对最近一次作答做判定：必须先交过答案，判定和理由一起落库。', 't_judge_answer'),
    ('task_drop', '删一道还没作答的题（换题、清理占位题）。有作答的会被拒绝。', 't_task_drop'),
    ('goal_feasibility', '期限内的目标现不现实：输入当前/目标成绩与周数，按文献速率给出判定与合理期限。', 't_goal_feasibility'),
    ('brief_check', '检查简报合规：受众 / 术语 / 判据 / 周期 / 投入 / 冲突，六类缺一不可（每类可有多种写法）。', 't_brief_check'),
    ('source_dig', '扫本地语料，列出与关键词相关的材料（只回路径/大小/命中词，不回原文）。', 't_source_dig'),
    ('research_log', '记一条调研：问了什么、查到什么、来源在哪、哪些结论互相打架。出新路径前必须至少一条。', 't_research_log'),
    ('research_list', '读这个会话的全部调研记录。', 't_research_list'),
    ('pause_session', '让路：到某天之前不出日常任务（考试周 / 比赛周）。', 't_pause_session'),
    ('resume_session', '取消让路，立刻恢复出题。', 't_resume_session'),
    ('pass_band_manual', '用户确认外部测评后的例外放行。需 confirm_external=true 和证据说明。', 't_pass_band_manual'),
    ('template_review', '模板人工审核：approved / rejected。按 version 记录审核；有多个版本时必须明确指定。', 't_template_review'),
)


def specs(env):
    inputs = operation_inputs(env.get("TASK_KINDS"))
    return [(name, description, handler, *inputs[name]) for name, description, handler in _TOOLS]
