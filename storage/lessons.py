"""Lesson overrides and completion events, scoped to an active path version."""

from errors import ToolError
from teaching_policy import TERM_PACING_FIELDS, validate_lesson_text, validate_term_pacing
from storage.common import _json, _load, content_digest, transaction
from storage.history import node_identity


class LessonRecords:
    def lesson_snapshot(self, sid, path_id):
        drafts, completed, revised = {}, set(), set()
        for row in self.main.execute(
            "SELECT kind, body FROM eval WHERE session_id=? AND kind IN ('lesson', 'lesson_completed')"
            " ORDER BY rowid DESC", (sid,)
        ):
            value = _load(row["body"], {})
            if value.get("path_id") != path_id:
                continue
            code = value["node_code"]
            if row["kind"] == "lesson":
                drafts.setdefault(code, value["lesson"])
                if value.get("supersedes_read"):
                    revised.add(code)
            elif code not in revised:
                completed.add(code)
        return drafts, completed

    def lesson_events(self, sid, path_id, *, include_edits=False):
        kinds = ("lesson_completed", "term_review", "lesson") if include_edits else ("lesson_completed", "term_review")
        placeholders = ",".join("?" for _ in kinds)
        for row in self.main.execute(
            f"SELECT kind, body, created_at FROM eval WHERE session_id=? AND kind IN ({placeholders}) ORDER BY rowid",
            (sid, *kinds),
        ):
            body = _load(row["body"], {})
            if body.get("path_id") == path_id:
                yield row["kind"], body, row["created_at"]

    def _carry_lesson_progress(self, sid, active, new_path_id, new_spec, *, seen=None):
        overrides, completed = self.lesson_snapshot(sid, active["id"])
        prior = {**active["spec"].get("lessons", {}), **overrides}
        previous = {node["code"]: node_identity(node) for node in active["spec"]["nodes"]}
        current = {node["code"]: node_identity(node) for node in new_spec["nodes"]}
        unchanged = {code for code, lesson in new_spec.get("lessons", {}).items()
                     if lesson == prior.get(code) and current[code] == previous.get(code)}
        if not unchanged & completed:
            return
        seen = set() if seen is None else seen
        for kind, body, recorded_at in list(self.lesson_events(sid, active["id"])):
            if body["node_code"] not in unchanged:
                continue
            updated = {**body, "path_id": new_path_id}
            if kind == "lesson_completed":
                updated["budget_charge_s"] = 0
                identity = (kind, body["node_code"])
            else:
                identity = (kind, body["node_code"], body.get("date"), _json(body.get("terms", [])))
            if identity not in seen:
                seen.add(identity)
                self._insert_eval(sid, kind, updated, recorded_at=recorded_at)

    def record_term_reviews(self, sid, path_id, code, terms, date, *, definitions):
        return self._insert_eval(sid, "term_review", {
            "path_id": path_id, "node_code": code, "terms": terms, "date": date, "definitions": definitions,
        })

    def lesson_save(self, sid, path_id, code, lesson, *, expected=None, editing=False):
        return self._write_lesson(sid, path_id, code, "lesson", {"lesson": lesson}, expected=expected, editing=editing)

    def lesson_complete(self, sid, path_id, code, seconds, estimated):
        return self._write_lesson(sid, path_id, code, "lesson_completed",
                                  {"budget_charge_s": seconds, "time_is_estimated": estimated})

    def _write_lesson(self, sid, path_id, code, kind, data, *, expected=None, editing=False):
        with transaction(self.main, immediate=True):
            active = self.path_active(sid)
            if not active or active["id"] != path_id:
                raise ToolError("E_CONFLICT", "路径已变，请重新读当前学习状态")
            overrides, completed = self.lesson_snapshot(sid, path_id)
            if kind == "lesson_completed" and code in completed:
                return {"reused": True, "budget_charge_s": 0}
            if kind == "lesson":
                spec = active["spec"]
                lessons = {**spec.get("lessons", {}), **overrides}
                previous = lessons.get(code, {})
                lesson = data["lesson"]
                if previous.keys() & TERM_PACING_FIELDS and not lesson.keys() & TERM_PACING_FIELDS:
                    pacing = {key: previous[key] for key in TERM_PACING_FIELDS | {"terms"} if key in previous}
                    lesson = {**pacing, **lesson}
                    validate_lesson_text(lesson)
                    data = {"lesson": lesson}
                if overrides.get(code) == lesson:
                    return {"reused": True, "lesson": lesson}
                if editing and (expected is not None and expected != content_digest(previous)
                                or expected is None and code in overrides):
                    raise ToolError("E_CONFLICT", "讲解内容已改变，请重新读回，并以 content_digest 作为 base_content_digest 提交")
                if previous and any(previous.get(k) != lesson.get(k) for k in ("explanation", "example")):
                    data = {**data, "supersedes_read": True}
                validate_term_pacing(spec["nodes"], {**lessons, code: lesson})
            return {**self._insert_eval(sid, kind, {"path_id": path_id, "node_code": code, **data}), **data}

    def first_lesson_day(self, sid):
        row = self.main.execute(
            "SELECT MIN(created_at) FROM eval WHERE session_id=? AND kind='lesson_completed'",
            (sid,)).fetchone()
        return row[0][:10] if row[0] else None

    def lesson_elapsed_between(self, sid, start, end):
        return sum(_load(row[0], {}).get("budget_charge_s", 0) for row in self.main.execute(
            "SELECT body FROM eval WHERE session_id=? AND kind='lesson_completed'"
            " AND created_at>=? AND created_at<?", (sid, start, end)
        ))
