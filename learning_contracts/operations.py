"""Version 1 operation inputs, shared across MCP and HTTP."""

from plan_contracts import ANSWER_VERIFICATION, PRACTICE_ROLE, PROBLEM_LABEL
from plan_contracts import ASSESSMENT_PROFILE, ASSESSMENT_TAGS, CHECKPOINT_RESULTS, PLAN_PROPERTIES, PLAN_REQUIRED
from plan_contracts import LESSON, MEASUREMENT_DATA, REQUIRED_CRITERIA


ACTIVITY = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "action": {"enum": ["view", "teach", "try", "recall", "hint", "explain", "skip", "check"]},
        "revision": {"type": "string", "minLength": 1, "maxLength": 128},
        "answer": {"type": "string", "maxLength": 3000},
        "difficulty": {"enum": ["concept", "method", "calculation", "condition", "expression",
                                "prerequisite", "insufficient_evidence", "item_defect"]},
    }, "required": ["action"],
}


def operation_inputs(task_kinds):
    daily_params = {'session_id': {'type': 'string'}, 'minutes': {'type': 'integer', 'minimum': 1},
                    'extension_minutes': {'type': 'integer', 'minimum': 0}, 'lesson_only': {'type': 'boolean'}}
    return {
        'session_open': ({'title': {'type': 'string', 'pattern': r'\S'}, 'raw_goal': {'type': 'string', 'pattern': r'\S'}}, ['raw_goal']),
        'goal_confirm': ({'session_id': {'type': 'string'}, 'terminal': {'type': 'string'}, 'baseline': {'type': 'string'}, 'deadline': {'type': 'string'}, 'hours_week': {'type': 'number', 'minimum': 0, 'maximum': 60}, 'constraints': {'type': 'object', 'properties': {'assessment_profile': {'anyOf': [ASSESSMENT_PROFILE, {'type': 'null'}]},
          'required_mastery': {'enum': ['independent', 'delayed', 'transfer', None]},
          'daily_minutes': {'type': ['integer', 'null'], 'minimum': 1}, 'required_criteria': {'anyOf': [REQUIRED_CRITERIA, {'type': 'null'}]}, 'standard_based': {'type': ['boolean', 'null']}}}, 'success_backup': {'type': 'string'}}, ['session_id', 'terminal']),
        'learning_state': ({'session_id': {'type': 'string', 'minLength': 1}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50},
          'query': {'type': 'string'}, 'summary_only': {'type': 'boolean'}}, []),
        'plan_launch': (PLAN_PROPERTIES, PLAN_REQUIRED),
        'plan_upgrade_preview': ({'session_id': {'type': 'string', 'minLength': 1}}, ['session_id']),
        'term_upsert': ({'session_id': {'type': 'string'}, 'term': {'type': 'string'}, 'senses': {'type': 'array', 'minItems': 1, 'items': {'type': 'object',
            'description': '每个义项填写 label 与 def'}}, 'chosen': {'type': 'string'}, 'basis': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'term', 'senses', 'chosen']),
        'note_upsert': ({'session_id': {'type': 'string'}, 'kind': {'type': 'string', 'enum': ['brief', 'backdrop', 'weekly', 'report']}, 'body_md': {'type': 'string', 'maxLength': 100000}, 'audience': {'type': 'string'}, 'sources': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'kind', 'body_md']),
        'note_get': ({'session_id': {'type': 'string'}, 'kind': {'type': 'string'}, 'audience': {'type': 'string'}}, ['session_id', 'kind']),
        'map_upsert': ({'session_id': {'type': 'string'}, 'nodes': {'type': 'array', 'items': {'type': 'object'}}, 'edges': {'type': 'array', 'items': {'type': 'array'}}}, ['session_id', 'nodes']),
        'map_get': ({'session_id': {'type': 'string'}}, ['session_id']),
        'gate_record': ({'session_id': {'type': 'string'}, 'stage': {'type': 'string', 'enum': ['B', 'C', 'E', 'F']}, 'dims': {'type': 'object'}, 'reasons': {'type': 'object'}, 'risks': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'stage', 'dims']),
        'path_compile': ({'session_id': {'type': 'string'}, 'spec': {'type': 'object'}, 'skip_baseline': {'type': ['string', 'boolean']}, 'skip_research': {'type': 'string', 'minLength': 1}, 'force': {'type': 'boolean'}}, ['session_id', 'spec']),
        'task_add': ({'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'prompt': {'type': 'string'}, 'kind': {'type': 'string'}, 'task_kind': {'type': 'string', 'enum': list(task_kinds)}, 'samples': {'type': 'integer', 'minimum': 1}, 'ref_answer': {'type': 'string'}, 'due_at': {'type': 'string'}, 'est_minutes': {'type': 'number', 'minimum': 0}, 'assessment': ASSESSMENT_TAGS, 'verification': ANSWER_VERIFICATION, 'practice_role': PRACTICE_ROLE, 'problem_family': PROBLEM_LABEL, 'transfer_context': PROBLEM_LABEL,
          'transfer_criterion': {'type': 'string', 'maxLength': 512}, 'terms': {'type': 'array', 'items': {'type': 'string'}}, 'hints': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'node_code', 'prompt']),
        'task_next': (daily_params, ['session_id']),
        'attempt_log': ({'task_id': {'type': 'string'}, 'answer': {'type': 'string'}, 'judge_reason': {'type': 'string'}, 'hint_level': {'type': 'integer', 'minimum': 0, 'maximum': 3}, 'elapsed_s': {'type': 'integer', 'minimum': 0}, 'result': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'note': {'type': 'string'}, 'judged_by': {'type': 'string'}}, ['task_id', 'result']),
        'evidence_read': ({'session_id': {'type': 'string'},
         'judgment_history': {'type': 'object', 'additionalProperties': False, 'properties': {
             'task_id': {'type': 'string', 'minLength': 1}, 'since': {'type': 'string', 'maxLength': 10},
             'until': {'type': 'string', 'maxLength': 10}, 'before': {'type': 'integer', 'minimum': 1,
                                                              'maximum': 9223372036854775807},
             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}},
          'kinds': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id']),
        'template_io': ({'action': {'type': 'string', 'enum': ['save', 'review', 'list', 'load']}, 'key': {'type': 'string'}, 'version': {'type': 'integer', 'minimum': 1}, 'body': {'type': 'object'}, 'notes': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['approved', 'rejected']}, 'reason': {'type': 'string'}}, ['action']),
        'backup_io': ({'action': {'type': 'string', 'enum': ['snapshot', 'list', 'restore']}, 'scope': {'type': 'string', 'enum': ['main', 'tpl']}, 'snapshot': {'type': 'string'}, 'confirm': {'type': 'boolean'}}, ['action']),
        'day_start': (daily_params, ['session_id']),
        'lesson_get': ({'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'completed': {'type': 'boolean'}, 'activity': ACTIVITY,
          'content_digest': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
          'review_terms': {'type': 'array', 'minItems': 1, 'maxItems': 4,
                           'items': {'type': 'string', 'minLength': 1}},
          'elapsed_s': {'type': 'integer', 'minimum': 0}}, ['session_id', 'node_code']),
        'lesson_upsert': ({'session_id': {'type': 'string'}, 'node_code': {'type': 'string'}, 'base_version': {'type': 'integer', 'minimum': 1},
          'base_content_digest': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}, 'teaching': LESSON}, ['session_id', 'node_code', 'base_version', 'teaching']),
        'hint_next': ({'task_id': {'type': 'string'}}, ['task_id']),
        'explain': ({'task_id': {'type': 'string'}}, ['task_id']),
        'finish': ({'task_id': {'type': 'string'}, 'result': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'elapsed_s': {'type': 'integer', 'minimum': 0}, 'note': {'type': 'string'}, 'answer': {'type': 'string'}, 'judge_reason': {'type': 'string'}, 'judged_by': {'type': 'string'}, 'wrap_up': {'type': 'boolean'}}, ['task_id']),
        'week_report': ({'session_id': {'type': 'string'}}, ['session_id']),
        'band_gate': ({'session_id': {'type': 'string'}}, ['session_id']),
        'checkpoint_record': ({'session_id': {'type': 'string'}, 'band_code': {'type': 'string'},
          'submission': {'type': 'string'}, 'submission_artifact_id': {'type': 'string', 'minLength': 1},
          'results': CHECKPOINT_RESULTS, 'measurement_data': MEASUREMENT_DATA,
          'measurement_artifact_id': {'type': 'string', 'minLength': 1}}, ['session_id', 'band_code']),
        'graduation': ({'session_id': {'type': 'string'}, 'preview': {'type': 'boolean'}}, ['session_id']),
        'verify_artifacts': ({'session_id': {'type': 'string'}, 'band_code': {'type': 'string'}}, ['session_id']),
        'attach_artifact': ({'session_id': {'type': 'string'}, 'name': {'type': 'string'}, 'path': {'type': 'string'}, 'task_id': {'type': 'string'}}, ['session_id', 'name', 'path']),
        'list_artifacts': ({'session_id': {'type': 'string'}}, ['session_id']),
        'judge_answer': ({'session_id': {'type': 'string', 'minLength': 1}, 'task_id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['ok', 'partial', 'fail', 'undecidable']}, 'reason': {'type': 'string'}, 'checks': {'type': 'array'}}, ['session_id', 'task_id', 'verdict', 'reason']),
        'task_drop': ({'session_id': {'type': 'string', 'minLength': 1}, 'task_id': {'type': 'string'}}, ['session_id', 'task_id']),
        'goal_feasibility': ({'current': {'type': 'string'}, 'target': {'type': 'string'}, 'weeks': {'type': 'number'}, 'age': {'type': 'number'}, 'sex': {'type': 'string'}, 'training_years': {'type': 'number'}}, ['current', 'target', 'weeks']),
        'brief_check': ({'session_id': {'type': 'string'}, 'audience': {'type': 'string'}}, ['session_id']),
        'source_dig': ({'session_id': {'type': 'string'}, 'root': {'type': 'string'}, 'keywords': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': {'type': 'string', 'maxLength': 128, 'pattern': r'\S'}}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}, 'max_files': {'type': 'integer', 'minimum': 1, 'maximum': 5000}, 'exts': {'type': 'array', 'items': {'type': 'string'}}}, ['session_id', 'root', 'keywords']),
        'research_log': ({'session_id': {'type': 'string'}, 'question': {'type': 'string'}, 'findings': {'type': 'array'}, 'sources': {'type': 'array'}, 'conflicts': {'type': 'array'}, 'decision': {'type': 'string'}, 'dig_id': {'type': 'string'}}, ['session_id', 'question']),
        'research_list': ({'session_id': {'type': 'string'}}, ['session_id']),
        'pause_session': ({'session_id': {'type': 'string'}, 'until': {'type': 'string', 'pattern': r'^\d{4}-\d{2}-\d{2}$'}}, ['session_id', 'until']),
        'resume_session': ({'session_id': {'type': 'string'}}, ['session_id']),
        'pass_band_manual': ({'session_id': {'type': 'string'}, 'band_code': {'type': 'string'}, 'note': {'type': 'string'}, 'confirm_external': {'type': 'boolean'}}, ['session_id', 'band_code']),
        'template_review': ({'key': {'type': 'string'}, 'version': {'type': 'integer', 'minimum': 1}, 'verdict': {'type': 'string'}, 'reason': {'type': 'string'}}, ['key']),
    }
