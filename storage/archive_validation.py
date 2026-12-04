"""Validate restored records against frozen course, assessment and ledger semantics."""

from learning_clock import parse_iso
from decimal import Decimal, InvalidOperation
import json

from answer_verification import validate_key
from errors import ToolError
from learning_contracts.review_quiz import ITEM, item_key, validate_quiz
from validate import validate
from problem_identity import fingerprint
from storage.common import content_digest


EVIDENCE_EVENTS = {"node_activity", "video_activity", "video_check", "course_recall_alignment", "lesson_view", "knowledge_contact"}


def _node(paths, node_paths, sid, path_id, code):
    owner = paths.get(path_id) if _string(path_id) else None
    if owner and owner[0] == sid and _string(code):
        return node_paths[path_id].get(code)
    return None


def _string(value):
    return isinstance(value, str) and bool(value.strip())


def _counter(value, minimum=0, maximum=None):
    return type(value) is int and value >= minimum and (maximum is None or value <= maximum)


def _timestamp(raw):
    try:
        return parse_iso(raw) if raw is not None else None
    except (TypeError, ValueError) as exc:
        raise ValueError("快照记录的时间无效") from exc


def _record_json(raw, expected, label):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("快照记录不可读取：" + label) from exc
    if not isinstance(value, expected):
        raise ValueError("快照记录的类型无效：" + label)
    return value


def check_review_quizzes(conn):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='quiz_erratum' AND type='table'").fetchone():
        for fingerprint, index, reason, replacement, created, original in conn.execute(
                "SELECT e.fingerprint,e.item_index,e.reason,e.replacement,e.created_at,q.items FROM quiz_erratum e "
                "LEFT JOIN web_quiz q ON q.note_id=e.note_id"):
            items = _record_json(original, list, "纠正原题")
            option = _record_json(replacement, dict, "纠正替换题")
            if (not _counter(index) or index >= len(items) or not _string(reason) or len(reason) > 400
                    or not _timestamp(created) or validate(option, ITEM)
                    or fingerprint not in (item_key(items[index]), item_key(items[index], legacy=True))
                    or item_key(option) == item_key(items[index])):
                raise ValueError("快照错题纠正引用不匹配")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='quiz_erratum_history' AND type='table'").fetchone():
        for fingerprint, reason, replacement, created in conn.execute(
                "SELECT e.fingerprint,h.reason,h.replacement,h.created_at FROM quiz_erratum_history h "
                "LEFT JOIN quiz_erratum e ON e.fingerprint=h.fingerprint"):
            if not fingerprint or not _string(reason) or len(reason) > 400 or not _timestamp(created):
                raise ValueError("快照错题历史缺少原题或理由")
            option = _record_json(replacement, dict, "历史替换题")
            if validate(option, ITEM) or item_key(option) == fingerprint:
                raise ValueError("快照错题历史内容无效")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='web_quiz_retest' AND type='table'").fetchone():
        for items, answers in conn.execute("SELECT items,answers FROM web_quiz_retest"):
            validate_quiz(_record_json(items, list, "复测题"), _record_json(answers, dict, "复测作答"))
    for items, answers, sid, code, digest in conn.execute(
            "SELECT items,answers,session_id,node_code,lesson_digest FROM web_quiz"):
        validate_quiz(_record_json(items, list, "复习题"), _record_json(answers, dict, "复习作答"))
        if sid is None and code is None and digest is None:
            continue
        if not all(_string(value) for value in (sid, code, digest)):
            raise ValueError("快照复习题缺少关联课程节点及讲义版本")
        versions = {}
        for path_id, raw in conn.execute("SELECT id,spec FROM path WHERE session_id=?", (sid,)):
            spec = _record_json(raw, dict, "学习路径")
            if any(node.get("code") == code for node in spec.get("nodes", [])):
                versions[path_id] = spec.get("lessons", {}).get(code)
        offerings = list(versions.values())
        for raw, in conn.execute("SELECT body FROM eval WHERE session_id=? AND kind='lesson'", (sid,)):
            body = _record_json(raw, dict, "讲义版本")
            if body.get("path_id") in versions and body.get("node_code") == code:
                offerings.append(body.get("lesson"))
        if not any(isinstance(lesson, dict) and content_digest(lesson) == digest for lesson in offerings):
            raise ValueError("快照复习题缺少匹配的历史讲义版本")


def _check_exam_items(items):
    if not 1 <= len(items) <= 6:
        raise ValueError("快照试卷题量无效")
    ids = set()
    fingerprints = set()
    options = set()
    for item in items:
        if not isinstance(item, dict) or not all(
                _string(item.get(field)) for field in ("id", "bank_id", "family", "prompt", "objective", "rubric")):
            raise ValueError("快照试题缺少冻结内容")
        identity = fingerprint(item["prompt"])
        if (item["id"] in ids or not _counter(item.get("revision"), 1)
                or item.get("fingerprint") != identity or identity in fingerprints):
            raise ValueError("快照试题编号、版本或内容指纹无效")
        ids.add(item["id"])
        fingerprints.add(identity)
        duration = item.get("duration_minutes", 0)
        bound = item.get("node_bound", False)
        if not _counter(duration, maximum=120) or type(bound) is not bool:
            raise ValueError("快照试题考试设置无效")
        options.add((duration, bound))
        key = item.get("key")
        if not (isinstance(key, dict) and key.get("type") in ("numeric", "exact") and _string(key.get("expected"))):
            raise ValueError("快照试卷缺少可验证的答案键")
        try:
            validate_key(key)
            if "tolerance" in key:
                tolerance = Decimal(str(key["tolerance"]))
                if not tolerance.is_finite() or tolerance < 0:
                    raise InvalidOperation
            if "case_sensitive" in key and type(key["case_sensitive"]) is not bool:
                raise InvalidOperation
        except (ToolError, InvalidOperation) as exc:
            raise ValueError("快照试卷的答案键无效") from exc
    if len(options) != 1:
        raise ValueError("快照试卷的考试设置不一致")
    return ids


def check_exam_records(conn):
    paths = {path: (sid, {n["code"] for n in _record_json(spec, dict, "试卷课程路径").get("nodes", [])})
             for path, sid, spec in conn.execute(
                 "SELECT id,session_id,spec FROM path WHERE id IN (SELECT path_id FROM exam_paper)")}
    open_count = 0
    for sid, path, node, track, status, revision, raw_created, raw_start, raw_end, raw_items, raw_answers, independent, raw_reviews in conn.execute(
            "SELECT session_id,path_id,node_code,track,status,revision,created_at,started_at,ended_at,"
            "items,answers,independent,reviews FROM exam_paper"):
        owner = paths.get(path)
        if not owner or owner[0] != sid or node not in owner[1] or track not in ("math", "science", "language") or not _counter(revision, 1):
            raise ValueError("快照试卷未绑定有效的能力点、科目或版本")
        created, started, ended = (_timestamp(value) for value in (raw_created, raw_start, raw_end))
        valid = {
            "prepared": not started and not ended,
            "active": bool(started) and not ended,
            "scored": bool(started and ended) and (independent is None or _counter(independent, maximum=1)),
            "aborted": bool(ended),
        }
        if not created or not valid.get(status) or (status != "scored" and independent is not None):
            raise ValueError("快照试卷状态与作答时间不一致")
        # Legacy local wall-clock times lack offsets and can cross daylight-saving transitions.
        timeline = [time for time in (created, started, ended) if time is not None and time.tzinfo is not None]
        if timeline != sorted(timeline):
            raise ValueError("快照试卷的时间顺序无效")
        open_count += status in ("prepared", "active")
        ids = _check_exam_items(_record_json(raw_items, list, "冻结试题"))
        answers = _record_json(raw_answers, dict, "考试作答")
        if ((not started and answers) or not answers.keys() <= ids
                or any(not isinstance(value, str) or len(value) > 500 for value in answers.values())):
            raise ValueError("快照答案与冻结试题不一致")
        for review in _record_json(raw_reviews, list, "试题复核"):
            if (not isinstance(review, dict) or not _string(review.get("item_id")) or review["item_id"] not in ids
                    or review.get("action") not in ("appeal", "void", "uphold") or not _string(review.get("reason"))
                    or not _timestamp(review.get("at"))):
                raise ValueError("快照复核与冻结试题不一致")
    if open_count > 1:
        raise ValueError("快照同时存在多份进行中的试卷")


def _check_activity(body, sid, nodes, attempts):
    code, kind = body.get("node_code"), body.get("kind")
    if (not _string(code) or code not in nodes or kind not in (
            "diagnostic", "text_lesson", "guided_question", "worked_example", "independent_test", "remediation",
            "review_pending")
            or not _counter(body.get("schema_version"), 1, 1) or not _counter(body.get("path_version"), 1)
            or not _counter(body.get("assistance"), maximum=4) or not _counter(body.get("failures"))
            or any(not _string(body.get(field)) for field in ("activity_id", "revision", "content_digest"))):
        raise ValueError("快照节点活动的标记、状态或版本无效")
    if kind in ("independent_test", "review_pending") and not _counter(body.get("watermark")):
        raise ValueError("快照节点活动缺少作答起始标记")
    if (attempt_id := body.get("attempt_id")) is not None:
        attempt = attempts.get(attempt_id) if isinstance(attempt_id, str) else None
        if not attempt or (attempt[0], attempt[2]) != (sid, code):
            raise ValueError("快照节点活动的作答不属于该能力点")
    elif kind == "review_pending":
        raise ValueError("快照节点活动缺少待复习的作答")


def check_model_ledger(conn):
    for status, reserved, requests, elapsed, incoming, outgoing, cost, meta in conn.execute(
            "SELECT status,reserved_tokens,requests,elapsed_ms,input_tokens,output_tokens,cost_usd_estimate,policy_meta "
            "FROM web_model_run"):
        if (not isinstance(status, str) or not (status in ("reserved", "ok") or status.startswith("E_"))
                or not _counter(reserved) or not _counter(requests)
                or any(value is not None and not _counter(value) for value in (elapsed, incoming, outgoing))):
            raise ValueError("快照含无效模型账本状态或计数")
        if cost is not None:
            try:
                amount = Decimal(cost)
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation
            except (InvalidOperation, TypeError) as exc:
                raise ValueError("快照含无效模型账本费用") from exc
        if meta is not None:
            _record_json(meta, dict, "模型策略元数据")


def check_task_objectives(conn, paths, node_paths):
    for sid, code, raw in conn.execute(
            "SELECT session_id,node_code,problem_context FROM task "
            "WHERE problem_context IS NOT NULL AND json_valid(problem_context) AND "
            "json_type(problem_context,'$.objective_digest') IS NOT NULL"):
        basis = _record_json(raw, dict, "题目能力点")
        identity = _node(paths, node_paths, sid, basis.get("path_id"), code)
        if identity is None or basis["objective_digest"] != content_digest(identity):
            raise ValueError("快照的题目能力点版本不一致")


def check_learning_event(conn, sid, kind, body, paths, node_paths, path_versions, attempts):
    if kind == "video_check":
        check = body.get("check")
        if (not _string(body.get("resource_id")) or not isinstance(check, dict)
                or check.get("level") not in ("link_verified", "unavailable") or _timestamp(check.get("verified_at")) is None):
            raise ValueError("快照影音检查的来源或时间无效")
        return
    path_id, code = body.get("path_id"), body.get("node_code")
    identity = _node(paths, node_paths, sid, path_id, code)
    if identity is None:
        raise ValueError("快照活动或证据缺少有效能力点和课程路径")
    if kind in ("lesson_view", "knowledge_contact"):
        if kind == "knowledge_contact" and not conn.execute(
                "SELECT 1 FROM memory_content WHERE item_id=? AND revision=?",
                (body.get("card_id"), body.get("card_revision"))).fetchone():
            raise ValueError("快照的知识接触缺少有效记忆卡修订")
        return
    if kind == "node_activity":
        _check_activity(body, sid, node_paths[path_id], attempts)
        if body["path_version"] != path_versions[path_id]:
            raise ValueError("快照节点活动与课程版本不一致")
    elif kind == "course_recall_alignment":
        _check_recall_alignment(conn, body, identity)
    elif (not _string(body.get("resource_id")) or body.get("action") not in ("skip", "watched", "recall", "opened")
          or (body["action"] == "recall" and not _string(body.get("answer"))) or _timestamp(body.get("at")) is None):
        raise ValueError("快照影音活动的时间或证据无效")


def _check_recall_alignment(conn, body, identity):
    item, revision = body.get("item_id"), body.get("revision")
    if not _string(item) or not _counter(revision, 1):
        raise ValueError("快照课程回忆证据缺少卡片版本")
    row = conn.execute("SELECT front,back,kind FROM memory_content WHERE item_id=? AND revision=?",
                       (item, revision)).fetchone()
    if (not row or body.get("objective_digest") != content_digest(identity)
            or body.get("content_digest") != content_digest([row[0].strip(), row[1].strip(), row[2]])
            or not _string(body.get("concept")) or not _string(body.get("lesson_digest"))
            or body.get("verification") != "canonical_lesson_card_v1"
            or body.get("eligible_assurance") != "exact"):
        raise ValueError("快照课程回忆证据的内容或卡片版本无效")
