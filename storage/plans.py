"""Domain maps, plan versions and planning scores."""

from __future__ import annotations

from errors import ToolError
from domain_graph import check_dependencies
from problem_identity import objective_digest
from storage.history import path_versions, reusable_checkpoints, reusable_manual_passes
from storage.common import now, nid, _json, _load, transaction


class PlanRecords:
    def path_objective_history(self, sid):
        history = {}
        for version in path_versions(self, sid):
            for node in version["spec"].get("nodes", []):
                history.setdefault(node["code"], set()).add(objective_digest(node))
        return history

    def path_history(self, sid):
        result = []
        for row in self.main.execute("SELECT id AS path_id,version,status,created_at,spec FROM path "
                                      "WHERE session_id=? ORDER BY version DESC", (sid,)):
            item = dict(row)
            item["change"] = _load(item.pop("spec"), {}).get("launch", {}).get("replan", {})
            result.append(item)
        return result

    def path_waterline_rows(self, sid):
        tables = ("task", "attempt", "eval", "manual_pass", "review", "research", "goal",
                  "note", "dig", "artifact", "term", "node", "edge")
        rows = [[tuple(row) for row in self.main.execute(
            f"SELECT * FROM {table} WHERE session_id=?" +
            (" AND kind!='lesson_view'" if table == "eval" else "") + " ORDER BY rowid", (sid,))] for table in tables]
        return rows

    def maximum_band_number(self, sid):
        versions = self.main.execute("SELECT spec FROM path WHERE session_id=?", (sid,))
        codes = (band.get("code") for (raw,) in versions for band in _load(raw, {}).get("bands", ()))
        return max((int(code[1:]) for code in codes if isinstance(code, str) and
                    code.startswith("B") and code[1:].isascii() and code[1:].isdigit()), default=0)

    def path_version(self, sid, version):
        return self.main.execute("SELECT id,spec,status FROM path WHERE session_id=? AND version=?",
                                 (sid, version)).fetchone()

    def path_methods(self, sid, path_id):
        return self.main.execute("SELECT body FROM eval WHERE session_id=? AND kind='node_method' "
                                 "AND json_extract(body,'$.path_id')=? ORDER BY rowid", (sid, path_id))

    def map_upsert(self, sid: str, nodes, edges) -> dict:
        codes = [n["code"] for n in nodes]
        if len(codes) != len(set(codes)):
            raise ValueError("节点 code 重复")
        edges = {tuple(edge) for edge in edges}
        edges.update((req, node["code"]) for node in nodes for req in node.get("requires", []))
        check_dependencies(nodes, edges)

        with transaction(self.main, immediate=True):
            version = self._replace_map(sid, nodes, edges)
        return {"map_version": version, "nodes": len(nodes), "edges": len(edges)}

    def _replace_map(self, sid, nodes, edges):
        version = self.main.execute(
            "SELECT COALESCE(MAX(map_version), 0) + 1 FROM node WHERE session_id=?", (sid,)
        ).fetchone()[0]
        self.main.execute("DELETE FROM node WHERE session_id=?", (sid,))
        self.main.execute("DELETE FROM edge WHERE session_id=?", (sid,))
        self.main.executemany(
            "INSERT INTO node(session_id, code, name, desc, weight, hours,"
            " evidence_type, band, map_version) VALUES(?,?,?,?,?,?,?,?,?)",
            [(sid, n["code"], n["name"], n.get("desc", ""), float(n.get("weight", 0)),
              float(n.get("hours", 0)), n.get("evidence_type", ""), n.get("band", ""), version)
             for n in nodes],
        )
        self.main.executemany(
            "INSERT OR IGNORE INTO edge(session_id, src, dst) VALUES(?,?,?)",
            [(sid, source, target) for source, target in edges],
        )
        return version

    def map_get(self, sid: str):
        nodes = [dict(r) for r in self.main.execute(
            "SELECT * FROM node WHERE session_id=? ORDER BY code", (sid,)
        ).fetchall()]
        edges = [[r["src"], r["dst"]] for r in self.main.execute(
            "SELECT * FROM edge WHERE session_id=? ORDER BY src, dst", (sid,)
        ).fetchall()]
        if not nodes:
            return None
        requires = {node["code"]: [] for node in nodes}
        for source, target in edges:
            if target in requires:
                requires[target].append(source)
        for node in nodes:
            node["requires"] = requires[node["code"]]
        return {"session_id": sid, "nodes": nodes, "edges": edges}

    def gate_record(self, sid: str, stage: str, dims: dict, reasons=None, risks=None) -> dict:
        if stage not in ("B", "C", "E", "F"):
            raise ValueError("闸门阶段只能是 B/C/E/F")
        need = ("measurable", "feasible", "evidence", "prereq", "risk")
        missing = [key for key in need if key not in dims]
        extra = sorted(set(dims) - set(need))
        if missing or extra:
            problems = (["缺少维度：" + "、".join(missing)] if missing else [])
            problems += ["未知维度：" + "、".join(extra)] if extra else []
            raise ValueError("；".join(problems))
        for k in need:
            v = dims[k]
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not (0 <= v <= 5):
                raise ValueError("维度 %s 必须在 0–5 之间" % k)
        low = [k for k in need if dims[k] < 3]
        given = set((reasons or {}).keys())
        if set(low) - given:
            raise ValueError("低于 3 分的维度必须写理由：%s" % sorted(set(low) - given))
        avg = round(sum(dims[k] for k in need) / 5.0, 2)
        gid = nid("g")
        with transaction(self.main):
            self.main.execute(
                "INSERT INTO gate(id, session_id, stage, dims, reasons, risks, avg, created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (gid, sid, stage, _json(dims), _json(reasons or {}),
                 _json(risks or []), avg, now()),
            )
        return {"gate_id": gid, "avg": avg, "verdict": "NOT_JUDGED", "low_dims": low}

    def gates(self, sid: str):
        rows = self.main.execute(
            "SELECT * FROM gate WHERE session_id=? ORDER BY created_at, rowid", (sid,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["dims"] = _load(d.get("dims"), {})
            d["reasons"] = _load(d.get("reasons"), {})
            d["risks"] = _load(d.get("risks"), [])
            out.append(d)
        return out

    def path_compile(self, sid: str, spec: dict, version_limit=None, *, starters=None,
                     base_version=0, expected_goal=None, keep_pending=None, inherit_bands=(), historical=False) -> dict:
        pid = nid("p")
        active = None
        with transaction(self.main, immediate=True):
            row = self.main.execute(
                "SELECT MAX(version) AS v FROM path WHERE session_id=?", (sid,)
            ).fetchone()
            previous = row["v"] or 0
            if starters is not None:
                if self.goal_get(sid) != expected_goal:
                    raise ToolError("E_CONFLICT", "目标约束已经更新，请先读 learning_state 再编译")
                active = self.path_active(sid)
                active_version = active["version"] if active else 0
                if active and active["spec"].get("launch", {}).get("digest") == spec["launch"]["digest"]:
                    current_spec = active["spec"]
                    current_launch = current_spec["launch"]
                    audit = spec["launch"].get("audit")
                    if audit is not None and current_launch.get("audit") != audit:
                        current_launch["audit"] = audit
                        self.main.execute("UPDATE path SET spec=? WHERE id=?",
                                          (_json(current_spec), active["id"]))
                    return {"path_id": active["id"], "version": active_version, "status": "active",
                            "stage": self.get_session(sid)["stage"], "reused": True}
                if active_version != base_version:
                    raise ToolError("E_CONFLICT", "当前路径是 v%d，请先用 learning_state 读回再重编译"
                                    % active_version)
                self._check_practiced_nodes(sid, spec["nodes"])
                self._replace_map(sid, spec["nodes"], spec["edges"])
                keep = sorted(keep_pending or ())
                sql = "UPDATE task SET state='archived' WHERE session_id=? AND state='pending'"
                if keep:
                    sql += " AND (node_code IS NULL OR node_code NOT IN (%s))" % ",".join("?" for _ in keep)
                self.main.execute(sql, (sid, *keep))
                nodes = {node["code"]: node for node in spec["nodes"]}
                for task in starters:
                    self._task_add(sid, objective=(pid, nodes[task["node_code"]]), **task)
            if version_limit is not None and previous >= version_limit:
                raise ValueError(
                    "这个会话已有 %d 版路径（上限 %d）。确实要再改就传 force=true"
                    % (previous, version_limit))
            version = previous + 1
            self.main.execute(
                "UPDATE path SET status='archived' WHERE session_id=? AND status='active'", (sid,)
            )
            self.main.execute(
                "INSERT INTO path(id, session_id, version, spec, status, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (pid, sid, version, _json(spec), "active", now()),
            )
            if active:
                sources = [active]
                if historical:
                    sources.extend(path for path in path_versions(self, sid) if path["id"] not in (active["id"], pid))
                seen = set()
                for source in sources:
                    self._carry_lesson_progress(sid, source, pid, spec, seen=seen)
                if inherit_bands:
                    evidence, review = reusable_checkpoints(self, sid, spec, sources, inherit_bands, historical=historical)
                    manual = reusable_manual_passes(self, sid, spec, sources, inherit_bands, review)
                    self.main.executemany(
                        "INSERT INTO manual_pass (session_id,band_code,note,created_at,path_id) VALUES (?,?,?,?,?)",
                        ((sid, code, item["note"], item["created_at"], pid) for code, item in manual.items()))
                    if historical:
                        for item in review.values():
                            self._insert_eval(sid, "historical_recheck", {**item, "path_id": pid})
                    for item in evidence.values():
                        body = {key: value for key, value in item.items() if key not in ("eval_id", "recorded_at")}
                        body.update(path_id=pid, inherited_from=item.get("inherited_from") or item["eval_id"])
                        self._insert_eval(sid, "checkpoint", body, recorded_at=item["recorded_at"])
            self.main.execute(
                "UPDATE session SET stage='D' WHERE id=? AND (stage IN ('C','F','G') OR (stage IN ('B','E') AND ?))",
                (sid, starters is not None),
            )
            stage = self.get_session(sid)["stage"]
        return {"path_id": pid, "version": version, "status": "active", "stage": stage}

    def _check_practiced_nodes(self, sid, nodes):
        practiced = {row[0] for row in self.main.execute(
            "SELECT DISTINCT t.node_code FROM attempt a JOIN task t ON t.id=a.task_id"
            " WHERE a.session_id=?", (sid,))}
        if not practiced:
            return
        new_nodes = {node["code"]: node for node in nodes if node["code"] in practiced}
        versions = self.main.execute(
            "SELECT spec FROM path WHERE session_id=? ORDER BY version DESC", (sid,))
        for row in versions:
            for node in _load(row["spec"], {}).get("nodes", []):
                updated = new_nodes.pop(node["code"], None)
                if updated is None:
                    continue
                if updated["name"] != node["name"]:
                    raise ToolError("E_CONFLICT", "已有作答的 %s 对应「%s」，新能力点请用新编号"
                                    % (node["code"], node["name"]))
                if (str(updated.get("desc", "")).strip() != str(node.get("desc", "")).strip()
                        or set(updated.get("requires", [])) != set(node.get("requires", []))):
                    raise ToolError("E_CONFLICT", "%s 已有作答，练习范围或前置发生改变时请用新能力点编号"
                                    % node["code"])
            if not new_nodes:
                break

    def path_active(self, sid: str):
        row = self.main.execute(
            "SELECT * FROM path WHERE session_id=? AND status='active'"
            " ORDER BY version DESC LIMIT 1", (sid,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["spec"] = _load(d.get("spec"), {})
        return d
