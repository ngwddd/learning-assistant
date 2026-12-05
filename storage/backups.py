"""Snapshots and independent restoration of the two databases."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing
from tempfile import TemporaryDirectory
from storage.archive_validation import EVIDENCE_EVENTS, check_exam_records, check_learning_event, check_model_ledger, check_review_quizzes, check_task_objectives
from learning_contracts.library import EXTRACTION_WARNINGS
from storage.common import content_digest
from storage.schema import MAIN_DDL, TPL_DDL, WEB_MIGRATION, migrate_main, migrate_tpl
from pathlib import Path
import learning_clock


class BackupRecords:
    def snapshot(self, scope: str = "main") -> dict:
        if scope not in ("main", "tpl"):
            raise ValueError("scope 只能是 main 或 tpl")
        src = self.main if scope == "main" else self.tpl
        stamp = learning_clock.current().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        name = "%s-%s-%s.db" % (scope, stamp, uuid.uuid4().hex[:8])
        path = self.backup_dir / name
        dst = sqlite3.connect(str(path))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
        return {"snapshot": name, "path": str(path), "bytes": path.stat().st_size}

    def backups(self):
        rows = []
        for p in sorted(self.backup_dir.glob("*.db")):
            if p.name.startswith(("main-", "tpl-")):
                scope = p.name.split("-", 1)[0]
            else:
                scope = "legacy"
            rows.append({"snapshot": p.name, "scope": scope, "bytes": p.stat().st_size,
                         "restorable": scope != "legacy"})
        return {"backups": rows}

    def restore(self, snapshot: str, *, repair_legacy_maps=False) -> dict:
        name = Path(snapshot).name
        src = self.backup_dir / name
        if name != snapshot or src.suffix != ".db" or not name.startswith(("main-", "tpl-")):
            raise ValueError("请传 backup_io list 返回的快照名")
        if not src.is_file() or src.is_symlink() or src.resolve().parent != self.backup_dir.resolve():
            raise LookupError("快照不存在：%s" % name)
        scope = "main" if name.startswith("main-") else "tpl"
        required = (
            {"meta", "session", "goal", "term", "note", "node", "edge", "path",
             "gate", "task", "attempt", "review", "eval"}
            if scope == "main" else {"template", "tpl_review"}
        )
        target = self.main if scope == "main" else self.tpl
        migrate = migrate_main if scope == "main" else migrate_tpl
        try:
            with TemporaryDirectory(prefix="restore-", dir=self.backup_dir) as stage:
                with closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as source, \
                     closing(sqlite3.connect(str(Path(stage) / "candidate.sqlite"))) as candidate:
                    _check_database(source, required)
                    source.backup(candidate)
                    migrate(candidate)
                    if scope == "main" and (self.data_dir / "web" / "ledger.db").is_file():
                        # A deliberate restore must not replay a detached newer ledger.
                        with candidate:
                            candidate.execute("INSERT OR IGNORE INTO meta VALUES (?, '1')", (WEB_MIGRATION,))
                    repaired = _repair_legacy_maps(candidate) if scope == "main" and repair_legacy_maps else {}
                    validate_workspace_snapshot(candidate, scope)
                    if scope == "main":
                        self._preserve_model_usage(candidate)
                    recovery = self.snapshot(scope)["snapshot"]
                    was_prepared = self.prepared()
                    # SQLite commits the destination only when the backup completes.
                    candidate.backup(target)
                    # The restored database was migrated and validated above. Keep the other,
                    # previously prepared database usable after SQLite changes the schema cookie.
                    if was_prepared:
                        self._stamp_runtime_schema()
        except sqlite3.DatabaseError as exc:
            raise ValueError("无法读取、迁移或还原快照：%s" % name) from exc
        result = {"restored": name, "scope": scope, "recovery_snapshot": recovery}
        if repaired:
            result["legacy_orphans_removed"] = repaired
        return result

    def _preserve_model_usage(self, candidate):
        # The provider has already accepted these requests, independent of course history.
        rows = self.main.execute("SELECT * FROM web_model_run").fetchall()
        fields = ("id", "task", "provider", "model", "prompt_version", "schema_version", "status",
                  "reserved_tokens", "request_id", "elapsed_ms", "input_tokens", "output_tokens", "requests",
                  "cost_usd_estimate", "policy_meta", "model_reported")
        columns = ",".join(fields)
        placeholders = ",".join("?" for _ in fields)
        with candidate:
            candidate.executemany(
                f"INSERT OR REPLACE INTO web_model_run ({columns}) VALUES ({placeholders})",
                (tuple(row[field] for field in fields) for row in rows))

    def table_names(self, scope: str = "main"):
        conn = self.main if scope == "main" else self.tpl
        return sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall())


def _tables(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not row[0].startswith("sqlite_")}


def _check_database(conn, required, reference=None):
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not required <= _tables(conn):
        raise ValueError("快照损坏或与目标库类型不符")
    if reference is None:
        return
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("快照含无效的数据引用")
    for name in required:
        expected = {row[1]: (row[2], row[5]) for row in reference.execute("PRAGMA table_info(" + name + ")")}
        actual = {row[1]: (row[2], row[5]) for row in conn.execute("PRAGMA table_info(" + name + ")")}
        if name == "recall_event" and "answer_shown_at" not in actual:
            expected.pop("answer_shown_at", None)  # Reconstructed during the historical workspace migration.
        if name == "web_quiz_retest":
            for optional in {"created_at", "kind"} - actual.keys():
                expected.pop(optional)  # Older retests have neither a timestamp nor a variant marker.
        if name == "tpl_review" and "template_version" not in actual:
            expected.pop("template_version", None)  # Do not fabricate version provenance for legacy reviews.
        if any(actual.get(column) != definition for column, definition in expected.items()):
            raise ValueError("快照表结构不兼容：" + name)
        expected_refs = {tuple(row[2:8]) for row in reference.execute("PRAGMA foreign_key_list(" + name + ")")}
        actual_refs = {tuple(row[2:8]) for row in conn.execute("PRAGMA foreign_key_list(" + name + ")")}
        if not expected_refs <= actual_refs:
            raise ValueError("快照数据关系不兼容：" + name)
    if "path" in required:
        _check_main_references(conn)
        _check_phase4_references(conn)
        _check_knowledge_references(conn)
        check_model_ledger(conn)
        if 'web_quiz' in required:
            check_review_quizzes(conn)
        if 'exam_paper' in required:
            check_exam_records(conn)
    elif any(row[1] == "template_version" for row in conn.execute("PRAGMA table_info(tpl_review)")):
        if conn.execute("SELECT 1 FROM tpl_review r LEFT JOIN template t "
                        "ON r.key=t.key AND r.template_version=t.version "
                        "WHERE r.template_version IS NOT NULL AND t.id IS NULL LIMIT 1").fetchone():
            raise ValueError("快照包含无法对应模板版本的审核")
    queries = ("SELECT spec FROM path", "SELECT constraints FROM goal") if "path" in required else (
        "SELECT body FROM template",)
    for query in queries:
        for (value,) in conn.execute(query):
            try:
                if value is not None and not isinstance(json.loads(value), dict):
                    raise ValueError()
            except (ValueError, TypeError, RecursionError) as exc:
                raise ValueError("快照路径、目标或模板含不可读数据") from exc


def validate_workspace_snapshot(conn, scope):
    """Check a current-format archive against the same schema and references as a restore."""
    ddl, migrate = (MAIN_DDL, migrate_main) if scope == "main" else (TPL_DDL, migrate_tpl)
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(ddl)
        migrate(reference)
        required = _tables(reference)
        if scope == "main" and "exam_paper" not in _tables(conn):
            required.discard("exam_paper")  # Portable archives predating 0.2.7.
        if scope == "main":
            required -= {"web_hidden_course", "web_quiz", "web_quiz_retest", "quiz_erratum",
                         "quiz_erratum_history", "web_inquiry_languages", "learner_material_scope",
                         "quiz_prompt_fingerprint", "learner_material_warning"} - _tables(conn)
        _check_database(conn, required, reference)

def _has_material_revision(conn, ident, revision, digest):
    return conn.execute("SELECT 1 FROM learner_material_content WHERE material_id=? AND revision=? AND digest=?",
                        (ident, revision, digest)).fetchone() is not None


def _check_knowledge_references(conn):
    from .knowledge import material_scope
    if "learner_material_warning" in _tables(conn):
        for (warning,) in conn.execute("SELECT DISTINCT warning FROM learner_material_warning"):
            if warning not in EXTRACTION_WARNINGS:
                raise ValueError("快照中的资料包含无法识别的提取提示")
    for ident, revision, content, digest in conn.execute(
            "SELECT material_id,revision,content,digest FROM learner_material_content"):
        if digest != content_digest(content):
            raise ValueError("快照中的资料内容与版本摘要不一致")
    if conn.execute("SELECT 1 FROM learner_material m LEFT JOIN learner_material_content c ON "
                    "m.id=c.material_id AND m.revision=c.revision WHERE c.material_id IS NULL").fetchone():
        raise ValueError("快照中缺少当前资料版本")
    for sid, raw in conn.execute("SELECT session_id,body FROM eval WHERE kind='planning_materials'"):
        entry = _reference_object(raw, "课程引用资料")
        if not conn.execute("SELECT 1 FROM path WHERE id=? AND session_id=?", (entry.get("path_id"), sid)).fetchone():
            raise ValueError("快照中的资料记录不属于此课程路径")
        for ref in entry.get("materials", []):
            if not _has_material_revision(conn, ref.get("id"), ref.get("revision"), ref.get("digest")):
                raise ValueError("快照中的课程引用了不存在的资料修订")
    for task_sid, target_sid, source_sid, source_spec, source_node in conn.execute(
            "SELECT t.session_id,p.session_id,s.session_id,s.spec,d.source_node FROM course_diagnostic d "
            "JOIN task t ON t.id=d.task_id JOIN path p ON p.id=d.target_path JOIN path s ON s.id=d.source_path"):
        if task_sid != target_sid or target_sid == source_sid or not any(
                node["code"] == source_node for node in _reference_object(source_spec, "诊断源路径").get("nodes", [])):
            raise ValueError("快照中的跨课程诊断引用不一致")
    for note_id, answer, memory_id, basis, metadata, parent in conn.execute(
            "SELECT id,answer,memory_id,memory_basis,generation,parent_id FROM knowledge_note "
            "WHERE memory_basis IS NOT NULL OR generation IS NOT NULL"):
        if basis is not None:
            snapshot = _reference_object(basis, "知识记忆版本")
            digest = snapshot.pop("source_digest", None)
            revision = snapshot.get("revision")
            record = conn.execute(
                "SELECT c.front,c.back,c.kind,c.tag,i.source FROM memory_content c "
                "JOIN memory_item i ON i.id=c.item_id WHERE c.item_id=? AND c.revision=?",
                (memory_id, revision if type(revision) is int else None)).fetchone()
            if (not record or digest != content_digest(snapshot) or
                    snapshot != dict(zip(("front", "back", "kind", "tag", "source"),
                                         (*record[:4], _reference_object(record[4], "记忆来源"))),
                                     memory_id=memory_id, revision=revision)):
                raise ValueError("快照中的知识解释引用了不一致的记忆内容版本")
        if metadata is not None:
            provenance = _reference_object(metadata, "知识生成记录")
            if provenance.get("quiz_only") is True:
                # Direct quizzes intentionally store no answer and never run knowledge_answer.
                # Accept only that saved shape; ordinary model notes still need their ledger records.
                hashes = provenance.get("material_digests")
                if (set(provenance) - {"material_versions"} != {"mode", "quiz_only", "used_materials", "material_digests"}
                        or provenance["mode"] != "memory" or answer != "" or parent is not None
                        or memory_id is not None or basis is not None
                        or not isinstance(hashes, list) or len(hashes) > 4
                        or not all(isinstance(item, str) and re.fullmatch(r"[a-f0-9]{64}", item) for item in hashes)
                        or len(hashes) != len(set(hashes)) or provenance["used_materials"] is not bool(hashes)
                        or not conn.execute("SELECT 1 FROM web_quiz WHERE note_id=? AND session_id IS NULL "
                                            "AND node_code IS NULL AND lesson_digest IS NULL", (note_id,)).fetchone()):
                    raise ValueError("快照中的原题自测来源无效")
                refs = provenance.get("material_versions", [])
                if not isinstance(refs, list) or len(refs) > 3:
                    raise ValueError("快照自测资料版本无效")
                for ref in refs:
                    if not isinstance(ref, dict) or not isinstance(ref.get("id"), str) or type(ref.get("revision")) is not int:
                        raise ValueError("快照自测资料版本无效")
                    saved = conn.execute("SELECT digest,content FROM learner_material_content WHERE material_id=? AND revision=?",
                                         (ref["id"], ref["revision"])).fetchone()
                    if not saved or saved[0] != ref.get("digest") or not material_scope([saved[1]]) <= set(hashes):
                        raise ValueError("快照自测资料摘要不匹配")
                continue
            run_id = provenance.get("run_id")
            run = conn.execute("SELECT provider,model,prompt_version FROM web_model_run WHERE id=? "
                               "AND task='knowledge_answer' AND status='ok'",
                               (run_id if isinstance(run_id, str) else None,)).fetchone()
            original = conn.execute("SELECT question,answer FROM knowledge_note WHERE id=?", (parent,)).fetchone()
            if (not run or tuple(run) != tuple(provenance.get(key) for key in ("provider", "model", "prompt_version"))
                    or provenance.get("parent_digest") != (content_digest(list(original)) if original else None)):
                raise ValueError("快照中的知识生成记录或父条目版本不一致")


def _check_phase4_references(conn):
    for table in ("memory_item", "practice_plan"):
        for (raw,) in conn.execute("SELECT source FROM " + table):
            link = _reference_object(raw, table)
            if link.get("knowledge_id") and not conn.execute("SELECT 1 FROM knowledge_note WHERE id=?",
                                                              (link["knowledge_id"],)).fetchone():
                raise ValueError("快照中的知识来源不存在")
            if link.get("material_id") and not _has_material_revision(
                    conn, link["material_id"], link.get("material_revision"), link.get("material_digest")):
                raise ValueError("快照中的记忆资料版本不存在")
            if not link.get("session_id"):
                continue
            path = conn.execute("SELECT spec FROM path WHERE id=? AND session_id=?",
                                (link.get("path_id"), link["session_id"])).fetchone()
            if not path or link.get("node_code") not in {
                    node["code"] for node in _reference_object(path[0], "路径").get("nodes", [])}:
                raise ValueError("快照中的记忆或实践来源无法对应原能力点")
    checks = (
        "SELECT 1 FROM memory_item i LEFT JOIN memory_content c ON i.id=c.item_id AND i.revision=c.revision WHERE c.item_id IS NULL",
        "SELECT 1 FROM memory_item i LEFT JOIN memory_item m ON i.merged_into=m.id WHERE i.merged_into IS NOT NULL AND m.id IS NULL",
        "WITH RECURSIVE links(src,dst) AS (SELECT id,merged_into FROM memory_item WHERE merged_into IS NOT NULL "
        "UNION SELECT l.src,m.merged_into FROM links l JOIN memory_item m ON m.id=l.dst WHERE m.merged_into IS NOT NULL) "
        "SELECT 1 FROM memory_schedule s JOIN recall_event e ON s.last_event=e.id "
        "WHERE s.direction<>e.direction OR e.status<>'finished' OR "
        "(s.item_id=e.item_id AND s.revision<>e.revision) OR (s.item_id<>e.item_id AND NOT EXISTS "
        "(SELECT 1 FROM links l WHERE l.src=e.item_id AND l.dst=s.item_id))",
    )
    for cycle, replaced, added in conn.execute("SELECT cycle_id,replaced,added FROM practice_cycle_change"):
        known = {row[0] for row in conn.execute("SELECT id FROM practice_slot WHERE cycle_id=?", (cycle,))}
        for value in (replaced, added):
            ids = json.loads(value)
            if not isinstance(ids, list) or any(not isinstance(ident, str) or ident not in known for ident in ids):
                raise ValueError("快照周期调整引用不属于原周期")
    if any(conn.execute(query).fetchone() for query in checks):
        raise ValueError("快照含不一致的记忆版本或调度证据")


def _repair_legacy_maps(conn):
    """Remove unreachable draft metadata only in the operator-approved staging copy."""
    repaired = {}
    with conn:
        for table in ("goal", "node", "edge"):
            count = conn.execute(
                f"DELETE FROM {table} WHERE NOT EXISTS "
                f"(SELECT 1 FROM session WHERE session.id={table}.session_id)"
            ).rowcount
            if count:
                repaired[table] = count
    return repaired


def _check_main_references(conn):
    tables = ("goal", "term", "note", "node", "edge", "path", "gate", "task", "attempt",
              "review", "eval", "dig", "artifact", "research", "manual_pass")
    for table in tables:
        if conn.execute(
            f"SELECT 1 FROM {table} AS entry LEFT JOIN session s ON s.id=entry.session_id "
            "WHERE s.id IS NULL LIMIT 1"
        ).fetchone():
            raise ValueError("快照含无效会话引用：" + table)
    for table, condition in (
        ("attempt", "t.id IS NULL OR t.session_id<>entry.session_id"),
        ("artifact", "COALESCE(entry.task_id,'')<>'' AND (t.id IS NULL OR t.session_id<>entry.session_id)"),
    ):
        if conn.execute(f"SELECT 1 FROM {table} AS entry LEFT JOIN task t ON t.id=entry.task_id "
                        f"WHERE {condition} LIMIT 1").fetchone():
            raise ValueError("快照含无效或跨会话的题目引用：" + table)
    if conn.execute(
        "SELECT 1 FROM edge e LEFT JOIN node src ON src.session_id=e.session_id AND src.code=e.src "
        "LEFT JOIN node dst ON dst.session_id=e.session_id AND dst.code=e.dst "
        "WHERE src.code IS NULL OR dst.code IS NULL LIMIT 1"
    ).fetchone():
        raise ValueError("快照含无效或跨会话的导图边引用")
    if conn.execute(
        "SELECT 1 FROM research r LEFT JOIN dig d ON d.id=r.dig_id "
        "WHERE COALESCE(r.dig_id,'')<>'' AND (d.id IS NULL OR d.session_id<>r.session_id) LIMIT 1"
    ).fetchone():
        raise ValueError("快照含无效或跨会话引用：调研的扫描记录")
    _check_event_references(conn)
    for plan, goal in conn.execute("SELECT plan,goal FROM web_draft"):
        sid = _reference_object(plan, "Web 草案").get("session_id")
        owner = _reference_object(goal, "Web 草案目标").get("session_id")
        if not sid or owner != sid or not conn.execute("SELECT 1 FROM session WHERE id=?", (sid,)).fetchone():
            raise ValueError("快照含无效 Web 草案会话引用")
    for (response,) in conn.execute("SELECT response FROM web_receipt WHERE response IS NOT NULL"):
        value = json.loads(response)
        if not (isinstance(value, list) and len(value) == 2 and type(value[0]) is int and isinstance(value[1], dict)):
            raise ValueError("快照含无效 Web 回执")


def _check_event_references(conn):
    paths, node_paths, historical_nodes, research_bindings, path_versions = {}, {}, {}, [], {}
    for path_id, sid, encoded, version in conn.execute("SELECT id, session_id, spec, version FROM path"):
        spec = _reference_object(encoded, "学习路径")
        path_versions[path_id] = version
        paths[path_id] = (sid, {band["code"] for band in spec.get("bands", [])
                                if isinstance(band, dict) and isinstance(band.get("code"), str)})
        if basis := spec.get("launch", {}).get("domain_research_basis"):
            research_bindings.append((sid, basis))
        node_paths[path_id] = {node["code"]: [node["code"], node["name"], node.get("desc", ""),
                                             sorted(node.get("requires", []))]
                               for node in spec.get("nodes", []) if isinstance(node, dict) and "code" in node}
        historical_nodes.setdefault(sid, []).append(node_paths[path_id])
    attempts = {attempt_id: (sid, task_id, node) for attempt_id, sid, task_id, node in conn.execute(
        "SELECT a.id, a.session_id, a.task_id, t.node_code FROM attempt a JOIN task t ON a.task_id=t.id"
    )}
    check_task_objectives(conn, paths, node_paths)
    for path_id, sid in conn.execute("SELECT path_id, session_id FROM manual_pass WHERE path_id<>''"):
        _require_owned(paths, path_id, sid, "人工放行的学习路径")
    artifacts = {aid: (sid, sha) for aid, sid, sha in conn.execute(
        "SELECT id, session_id, sha256 FROM artifact"
    )}
    events = {eid: (sid, kind, _reference_object(body, kind)) for eid, sid, kind, body in conn.execute(
        "SELECT id, session_id, kind, body FROM eval WHERE kind IN "
        "('checkpoint','checkpoint_review','judgment_revision','graduation','lesson','lesson_completed','term_review',"
        "'node_method','method_step','method_review','domain_profile','domain_lab','domain_research','historical_recheck',"
        "'node_activity','video_activity','video_check','course_recall_alignment')"
    )}
    for sid, basis in research_bindings:
        _check_research_binding(events, sid, basis)
    for sid, kind, body in events.values():
        if kind == "judgment_revision":
            owner = _require_owned(attempts, body.get("attempt_id"), sid, "改判历史的作答")
            if owner[1:] != (body.get("task_id"), body.get("node_code")):
                raise ValueError("快照改判历史与作答的题目或能力点不一致")
        elif kind in ("node_method", "method_step", "method_review", "domain_profile",
                      "domain_research", "domain_lab", "historical_recheck"):
            path_id = body.get("path_id")
            if path_id is not None:
                _require_owned(paths, path_id, sid, "领域事件的路径")
            if kind == "domain_research" and path_id is None and not isinstance(body.get("goal"), str):
                raise ValueError("发布前调研缺少目标引用")
            if kind in ("method_step", "method_review", "domain_lab", "historical_recheck") and path_id is None:
                raise ValueError("领域记录缺少路径引用")
            if kind in ("node_method", "method_step", "method_review") or (kind == "domain_profile" and body.get("node_code")):
                code, identity = body.get("node_code"), body.get("identity")
                choices = [node_paths[path_id]] if path_id is not None else historical_nodes.get(sid, [])
                if not isinstance(code, str) or not any(identity == nodes.get(code) and code in nodes for nodes in choices):
                    raise ValueError("快照领域方法缺少匹配的能力点")
                revision = body.get("revision_id")
                if kind in ("method_step", "method_review") and revision:
                    _, event, method = _require_owned(events, revision, sid, "学习步骤的方法版本")
                    if event != "node_method" or any(method.get(key) != body.get(key)
                                                      for key in ("node_code", "identity", "method")):
                        raise ValueError("学习步骤与方法版本不一致")
            if kind == "method_review":
                for step, event_id in body.get("steps", {}).items():
                    _check_method_event(events, sid, event_id, "method_step", body.get("node_code"), body, step=step)
            if kind == "domain_profile" and body.get("research_id"):
                _check_research_binding(events, sid, body)
            if kind == "historical_recheck":
                _, source_kind, source = _require_owned(events, body.get("checkpoint_id"), sid, "历史复核的原检查")
                if source_kind != "checkpoint" or source.get("band_code") != body.get("code"):
                    raise ValueError("历史复核与原阶段检查不一致")
                for attempt in body.get("attempt_ids", []):
                    _require_owned(attempts, attempt, sid, "历史复核的作答")
        elif kind in EVIDENCE_EVENTS:
            check_learning_event(conn, sid, kind, body, paths, node_paths, path_versions, attempts)
        elif kind == "graduation":
            if body.get("basis") is not None:
                _check_graduation_basis(body["basis"], sid, paths, attempts, events)
        else:
            path_id = body.get("path_id")
            _, bands = _require_owned(paths, path_id, sid, "学习事件的路径")
            band = body.get("band_code")
            if kind in ("checkpoint", "checkpoint_review") and (not isinstance(band, str) or band not in bands):
                raise ValueError("快照含未知阶段的检查记录")
            if kind == "checkpoint":
                _check_practice_evidence(body, sid, attempts)
                _check_checkpoint_artifacts(body, sid, artifacts)
                for code, receipt in body.get("method_evidence", {}).items():
                    if code not in node_paths[path_id]:
                        raise ValueError("阶段方法证据缺少节点")
                    for event_id in receipt.get("events", []):
                        _check_method_event(events, sid, event_id, "method_step", code, receipt)
                    if receipt.get("review_id"):
                        _check_method_event(events, sid, receipt["review_id"], "method_review", code, receipt)
                if body.get("inherited_from"):
                    _, kind, origin = _require_owned(events, body["inherited_from"], sid, "继承的阶段检查")
                    if (kind != "checkpoint" or origin.get("path_id") == path_id
                            or origin.get("band_code") != band or origin.get("status") != "pass"
                            or origin.get("practice_evidence") != body.get("practice_evidence")
                            or origin.get("method_evidence") != body.get("method_evidence")):
                        raise ValueError("快照含不一致的阶段继承依据")
            elif kind == "checkpoint_review":
                _require_checkpoint(events, body.get("checkpoint_id"), sid, path_id, band)
                attempt_id = body.get("attempt_id")
                owner = _require_owned(attempts, attempt_id, sid, "阶段复核的作答")
                revision = _require_owned(events, body.get("judgment_revision_id"), sid, "阶段复核的改判记录")
                if (owner[2] != body.get("node_code") or revision[1] != "judgment_revision"
                        or revision[2].get("attempt_id") != attempt_id):
                    raise ValueError("快照阶段复核的作答与改判记录不匹配")



def _check_research_binding(events, sid, binding):
    _, kind, research = _require_owned(events, binding.get("research_id"), sid, "调研依据")
    actual = {item.get("id") for track in research.get("tracks", {}).values() for item in track.get("sources", [])}
    if kind != "domain_research" or not set(binding.get("source_ids", [])) <= actual:
        raise ValueError("计划或节点引用了不存在的调研来源")


def _check_method_event(events, sid, event_id, expected, code, reference, *, step=None):
    _, kind, original = _require_owned(events, event_id, sid, "领域方法证据")
    if (kind != expected or original.get("node_code") != code or original.get("method") != reference.get("method")
            or original.get("revision_id") != reference.get("revision_id")
            or (step is not None and original.get("step") != step)):
        raise ValueError("领域方法证据与步骤、节点或方法版本不一致")

def _reference_object(encoded, label):
    try:
        value = json.loads(encoded)
        if isinstance(value, dict):
            return value
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("快照业务记录不可读取：" + label) from exc
    raise ValueError("快照业务记录须为对象：" + label)


def _require_owned(records, id_, sid, label):
    record = records.get(id_) if isinstance(id_, str) else None
    if record is None or record[0] != sid:
        raise ValueError("快照含无效或跨会话引用：" + label)
    return record


def _require_checkpoint(events, id_, sid, path_id, band):
    _, kind, record = _require_owned(events, id_, sid, "阶段检查")
    if (kind != "checkpoint" or record.get("path_id") != path_id or record.get("band_code") != band
            or record.get("status") != "pass"):
        raise ValueError("快照阶段检查与引用的路径、阶段或结果不匹配")


def _check_practice_evidence(body, sid, attempts):
    evidence = body.get("practice_evidence", {})
    if not isinstance(evidence, dict):
        raise ValueError("快照阶段证据结构无效")
    for node, ids in evidence.items():
        if not isinstance(ids, list):
            raise ValueError("快照阶段证据的作答列表无效")
        for attempt_id in ids:
            owner = _require_owned(attempts, attempt_id, sid, "阶段证据的作答")
            if owner[2] != node:
                raise ValueError("快照阶段证据的能力点与作答不匹配")


def _check_checkpoint_artifacts(body, sid, artifacts):
    results = body.get("results") or {}
    measurement = body.get("measurement") or {}
    if not isinstance(results, dict) or not isinstance(measurement, dict):
        raise ValueError("快照阶段附件的证据结构无效")
    references = [item.get("artifact_id") for item in results.values() if isinstance(item, dict)]
    references.extend((body.get("submission_artifact_id"), measurement.get("artifact_id")))
    for artifact_id in references:
        if artifact_id:
            _require_owned(artifacts, artifact_id, sid, "阶段检查的附件")
    if measurement.get("artifact_id") and measurement.get("sha256"):
        _, digest = _require_owned(artifacts, measurement["artifact_id"], sid, "阶段量化附件")
        if digest != measurement["sha256"]:
            raise ValueError("快照阶段量化附件的哈希不一致")


def _check_graduation_basis(basis, sid, paths, attempts, events):
    if not isinstance(basis, dict):
        raise ValueError("快照结课依据结构无效")
    path_id = basis.get("path_id")
    _require_owned(paths, path_id, sid, "结课依据的学习路径")
    checkpoints = basis.get("checkpoints", {})
    if not isinstance(checkpoints, dict):
        raise ValueError("快照结课依据的阶段列表无效")
    for band, checkpoint_id in checkpoints.items():
        _require_checkpoint(events, checkpoint_id, sid, path_id, band)
    if "latest_attempt_id" in basis:
        _require_owned(attempts, basis["latest_attempt_id"], sid, "结课依据的作答")
    for key in ("latest_score_revision", "latest_assurance_revision"):
        if key in basis:
            _, kind, _ = _require_owned(events, basis[key], sid, "结课依据的改判")
            if kind != "judgment_revision":
                raise ValueError("快照结课依据的改判记录类型不匹配")
