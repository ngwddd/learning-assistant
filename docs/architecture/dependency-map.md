# v0.1.7 production imports

`python scripts/baseline_imports.py v0.1.7 --check-core` · modules 89 · edges 327 · cycles 0

```text
adapters -> 
answer_verification -> errors
artifact_files -> local_inputs
assessment_policy -> errors, learning_clock, learning_policy
briefing -> 
cards -> validate
checks -> domain_constants, errors
coach -> coaching.assessment, coaching.feedback, coaching.practice, coaching.progress, coaching.reports
coaching -> 
coaching.assessment -> artifact_files, cards, errors, local_inputs
coaching.budget -> learning_clock, learning_policy, study_schedule
coaching.feedback -> learning_policy
coaching.practice -> cards, coaching.budget, learning_clock, learning_policy, lessons, term_reviews
coaching.progress -> answer_verification, assessment_policy, learning_clock, learning_core.disposition, learning_core.method_execution, learning_policy, measurement, plan_upgrade, problem_identity
coaching.reports -> answer_verification, cards, errors, learning_clock, learning_policy
course_content -> answer_verification, assessment_policy, domain_graph, errors, learning_policy, measurement, problem_identity, teaching_policy, validate
domain_constants -> 
domain_graph -> 
errors -> 
feasibility -> 
learning_clock -> 
learning_core -> 
learning_core.agenda -> coach, errors, learning_core, learning_core.cycles, learning_core.retention
learning_core.assessment -> artifact_files, assessment_policy, coach, errors, learning_core.method_execution, learning_core.requirements, learning_policy, local_inputs, measurement, plan_upgrade
learning_core.cycles -> errors, learning_core.disposition, learning_core.retention
learning_core.disposition -> 
learning_core.domain -> errors, storage.common, storage.history
learning_core.domain_checks -> 
learning_core.goals -> errors, learning_core.requirements, learning_policy, plan_contracts, validate
learning_core.knowledge -> coach, errors, learning_core, learning_core.domain, learning_core.goals, learning_core.requirements, learning_core.retention, storage.common
learning_core.method_execution -> errors, learning_clock, learning_core, learning_core.domain, learning_core.domain_checks, learning_policy, storage.common
learning_core.plans -> errors, learning_core.requirements, lessons, plan_upgrade, planning_workflow
learning_core.practice -> assessment_policy, coach, domain_constants, errors, learning_core.requirements, lessons, teaching_policy
learning_core.replanning -> coach, errors, learning_core.domain, learning_core.knowledge, learning_core.method_execution, learning_core.requirements, path_compiler, planner, planning_workflow, storage.common, storage.history, study_schedule
learning_core.requirements -> assessment_policy, errors
learning_core.retention -> errors, learning_clock, learning_core.disposition, lessons, storage.common
learning_core.teaching -> errors, learning_core.requirements, learning_core.retention, lessons, storage.common, term_reviews
learning_policy -> 
learning_web -> 
learning_web.application -> domain_constants, errors, learning_core, learning_core.domain, learning_core.goals, learning_core.knowledge, learning_core.plans, learning_core.practice, learning_core.requirements, learning_core.teaching, learning_policy, learning_web, learning_web.phase2, learning_web.phase4, learning_web.phase5, learning_web.prompts, learning_web.records, learning_web.views, storage.common, storage.workspace_lock, store, tools_registry, validate
learning_web.http -> errors, learning_web.application, learning_web.provider, validate
learning_web.phase2 -> coach, errors, learning_core, learning_core.assessment, learning_core.domain, learning_core.domain_checks, learning_core.knowledge, learning_core.method_execution, learning_core.practice, learning_core.replanning, learning_core.requirements, learning_core.retention, learning_policy, learning_web, learning_web.prompts, learning_web.provider, learning_web.records, learning_web.research, planning_workflow, teaching_policy
learning_web.phase4 -> errors, learning_core, learning_core.agenda, learning_core.cycles, learning_core.domain, learning_core.knowledge, learning_core.retention
learning_web.phase5 -> learning_core, learning_core.knowledge
learning_web.prompts -> 
learning_web.provider -> errors, validate
learning_web.records -> errors
learning_web.research -> learning_web.provider
learning_web.views -> 
lessons -> storage.common, teaching_policy
local_inputs -> errors
mcp_tools -> mcp_tools.assessment, mcp_tools.maintenance, mcp_tools.planning, mcp_tools.practice, mcp_tools.research, mcp_tools.sessions, mcp_tools.teaching
mcp_tools.assessment -> coach, errors, learning_core.assessment, learning_policy, mcp_tools.common
mcp_tools.common -> learning_core.requirements
mcp_tools.maintenance -> errors, mcp_tools.common
mcp_tools.planning -> errors, learning_core.plans, mcp_tools.common, path_compiler, schema_catalog, validate
mcp_tools.practice -> assessment_policy, coach, coaching.practice, errors, learning_core.practice, learning_policy, mcp_tools.common
mcp_tools.research -> adapters, errors, feasibility, learning_clock, local_inputs, mcp_tools.common
mcp_tools.sessions -> briefing, errors, learning_core.goals, mcp_tools.common, schema_catalog, validate
mcp_tools.teaching -> errors, learning_core.teaching, lessons, mcp_tools.common, teaching_policy
measurement -> errors, plan_contracts, validate
path_compiler -> briefing, checks, domain_graph, errors, schema_catalog, validate
plan_contracts -> domain_constants, schema_catalog
plan_upgrade -> measurement, plan_contracts
planner -> assessment_policy, briefing, course_content, errors, plan_contracts, study_schedule, teaching_policy
planning_workflow -> assessment_policy, cards, coach, errors, learning_policy, local_inputs, path_compiler, plan_upgrade, planner
problem_identity -> errors, learning_policy
schema_catalog -> 
server -> checks, domain_constants, errors, mcp_tools, plan_contracts, schema_catalog, store, tools_registry, validate
storage -> 
storage.assessments -> errors, storage.common
storage.backups -> learning_clock, storage.common, storage.schema
storage.common -> learning_clock
storage.evidence -> artifact_files, storage.common
storage.history -> learning_policy, storage.common
storage.lessons -> errors, storage.common, storage.history, teaching_policy
storage.phase4_schema -> 
storage.plans -> domain_graph, errors, storage.common, storage.history
storage.practice -> answer_verification, domain_constants, errors, learning_policy, problem_identity, storage.common
storage.schema -> storage.common, storage.phase4_schema
storage.sessions -> learning_clock, storage.common
storage.templates -> storage.common
storage.workspace_lock -> errors
store -> local_inputs, storage.assessments, storage.backups, storage.evidence, storage.lessons, storage.plans, storage.practice, storage.schema, storage.sessions, storage.templates, storage.workspace_lock
study_schedule -> learning_clock, learning_policy
teaching_policy -> errors, learning_policy, plan_contracts
term_reviews -> errors, learning_clock, lessons, storage.common
tools_registry -> plan_contracts
validate -> 
```
