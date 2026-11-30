"""Application services for research."""

from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

from learning_core import domain
from learning_ai import prompts, research
import learning_clock

import adapters
import feasibility
from local_inputs import MAX_SCAN_ENTRIES, open_checked, scan_inputs
from errors import ToolError
from learning_core.requirements import need, need_session


def evidence_read(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    kinds = args.get("kinds") or ["brief", "backdrop", "performance"]
    items = []
    for kind in kinds:
        if kind in ("brief", "backdrop"):
            note = st.note_get(sid, kind)
            items.append({"source": kind, "available": bool(note),
                          "confidence": 0.6 if note else 0.0,
                          "payload": (note or {}).get("body_md", "")[:400]})
        elif kind == "judgment_history":
            options = dict(args.get("judgment_history") or {})
            try:
                start = date.fromisoformat(options.pop("since")) if "since" in options else None
                end = date.fromisoformat(options.pop("until")) if "until" in options else None
                if start and end and start > end:
                    raise ValueError()
                since = start.isoformat() if start else None
                until = (end + timedelta(days=1)).isoformat() if end else None
            except (ValueError, OverflowError) as exc:
                raise ToolError("E_SCHEMA", "审核历史须提供有效且顺序正确的日期") from exc
            page, before = st.judgment_history_page(sid, since=since, until=until, **options)
            history = [{key: value for key, value in row.items() if key not in ("previous_key", "corrected_key")}
                       for row in page]
            items.append({"source": kind, "available": bool(history), "payload": history, "next_before": before})
        elif kind == "performance":
            attempts = st.attempts(sid)
            ok = sum(1 for a in attempts if a["result"] == "ok")
            items.append({"source": "attempt", "available": bool(attempts),
                          "confidence": 0.8 if attempts else 0.0,
                          "payload": {"total": len(attempts), "ok": ok,
                                      "recent": attempts[-3:]}})
        else:
            for item in adapters.read_evidence(st, sid, [kind]):
                items.append(item)
    thin = len(items) == 0 or all(
        (not i.get("available")) or float(i.get("confidence") or 0) < 0.5 for i in items)
    return {"ok": True, "items": items, "thin": thin,
            "note": ("证据偏薄：查不到一手材料就先标出来，别拿二手转引当原始证据"
                     if thin else "证据可用")}


def source_dig(st, args):
    """扫本地语料：只回路径、大小与命中的词 —— 不回原文（隐私红线）。"""
    sid = need(args, "session_id")
    need_session(st, sid)
    try:
        root = st.local_input(need(args, "root"))
    except OSError as exc:
        raise ToolError("E_NOTFOUND", "无法读取所选资料目录") from exc
    if not root.is_dir():
        raise ToolError("E_NOTFOUND", "语料目录不存在：%s" % root)
    kws = [k.strip().casefold() for k in (args.get("keywords") or []) if k.strip()]
    if not kws:
        raise ToolError("E_SCHEMA", "source_dig 至少给一个 keywords")
    limit = min(args.get("limit", 15), 100)
    max_files = min(args.get("max_files", MAX_SCAN_ENTRIES), MAX_SCAN_ENTRIES)
    exts = {e.lower() for e in (args.get("exts") or [])}
    text_ext = {".md", ".txt", ".csv", ".json", ".py", ".html"}
    remaining_read = 4_000_000

    hits, seen = [], 0
    for entry in scan_inputs(root, st.input_exclusions, max_files):
        seen += 1
        if not entry:
            continue
        f, size = entry
        if exts and f.suffix.lower() not in exts:
            continue
        name_hit = [k for k in kws if k in f.name.casefold()]
        body_hit = []
        if f.suffix.lower() in text_ext and size < 4_000_000 and remaining_read:
            try:
                with open_checked(st.local_input(f)) as source:
                    chunk = source.read(min(200_000, remaining_read))
                remaining_read -= len(chunk)
                head = chunk.decode("utf-8", errors="ignore").casefold()
                body_hit = [k for k in kws if k in head]
            except (OSError, ToolError):
                pass
        if not (name_hit or body_hit):
            continue
        hits.append({"path": str(f.relative_to(root)).replace("\\", "/"),
                     "name": f.name, "kb": round(size / 1024, 1),
                     "matched_in": ("name" if name_hit else "") + ("+body" if body_hit else ""),
                     "keywords": sorted(set(name_hit + body_hit))[:4]})
    hits.sort(key=lambda h: (h["matched_in"] != "name+body", -h["kb"]))
    hits = hits[:limit]
    res = st.dig_save(sid, str(root), ",".join(kws), len(hits), [hit["path"] for hit in hits])
    return {"ok": True, "dig_id": res["dig_id"], "hits": len(hits), "scanned": seen,
            "items": hits, "scan_limit_reached": seen >= max_files, "body_limit_reached": not remaining_read,
            "note": "只列路径与命中词，不含原文；把 dig_id 传给 research_log"}


def research_log(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    dig_id = args.get("dig_id") or ""
    scan = next((row for row in st.digs(sid) if row["id"] == dig_id), None) if dig_id else None
    if dig_id and not scan:
        raise ToolError("E_NOTFOUND", "扫描记录不存在或属于其他会话。请用 source_dig 获取本会话的 dig_id；在线来源可省略它。")
    sources = [_source_provenance(st, source, scan) for source in args.get("sources", [])]
    res = st.research_add(sid, need(args, "question"),
                          args.get("findings") or [], sources,
                          args.get("conflicts") or [], args.get("decision") or "",
                          dig_id=dig_id)
    return {"ok": True, **res,
            "note": "调研留痕：出一版新路径之前，至少有这一条"}


def _source_provenance(st, source, scan):
    if not isinstance(source, dict):
        return source
    entry = {key: value for key, value in source.items() if key not in ("source_assurance", "source_sha256", "source_verified_at")}
    quote = entry.get("quote")
    if quote is None:
        return entry
    if not isinstance(quote, str) or not 8 <= len(quote.strip()) <= 1000:
        raise ToolError("E_SCHEMA", "调研引文需使用 8–1000 字符，并写明位置")
    position = entry.get("locator")
    if not isinstance(position, str) or not position.strip():
        raise ToolError("E_SCHEMA", "有引文时须填写出处定位")
    entry["source_assurance"] = "reported_quote"
    path = entry.get("path")
    if not scan or path not in scan["matched_paths"]:
        return entry
    try:
        file = st.local_input(Path(scan["root"]) / path)
        with open_checked(file) as stream:
            content = stream.read(1_000_001)
        if len(content) > 1_000_000:
            raise ToolError("E_SCHEMA", "本地引文核对支持 1 MiB 以内的 UTF-8 文本")
        text = content.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ToolError("E_SCHEMA", "无法读取引文所在的 UTF-8 文本") from exc
    if " ".join(quote.split()) not in " ".join(text.split()):
        raise ToolError("E_SCHEMA", "在已扫描原文中找不到这段引文，请核对出处")
    entry.update(source_assurance="matched_local_quote", source_sha256=sha256(content).hexdigest(),
                 source_verified_at=learning_clock.current().astimezone().isoformat(timespec="seconds"))
    return entry


def research_list(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    rows = st.research_list(sid)
    return {"ok": True, "count": len(rows), "items": rows}


def goal_feasibility(st, args):
    """期限内的目标现不现实（判定逻辑在 feasibility.py）。"""
    try:
        return feasibility.feasibility(
            need(args, "current"), need(args, "target"), need(args, "weeks"),
            age=args.get("age"), sex=args.get("sex"),
            training_years=args.get("training_years"))
    except feasibility.BadInput as exc:
        raise ToolError("E_SCHEMA", str(exc))


def prepare_domain(app, route, args):
    sid = args["session_id"]
    with app.store() as store:
        need_session(store, sid)
        goal = store.goal_get(sid)
        if not goal:
            raise ToolError("E_CONFLICT", "请先确认学习目标")
        active = store.path_active(sid)
        path_id = active["id"] if active else None
        profile = domain.confirmed_profile(store, sid, goal)
    if route == "domain/profile":
        with app.store() as store:
            saved = domain.latest_research(store, sid, path_id)
        result = {"profile": profile, "research": saved}
        if args.get("assist"):
            context = {"goal": goal["terminal"], "baseline": goal["constraints"].get("baseline"), "rules": profile}
            proposal, usage = app._model("domain_profile", prompts.DOMAIN_PROFILE, context, prompts.DOMAIN_PROFILE_SCHEMA, 550)
            result.update(suggestion=proposal, usage=usage)
        return lambda store: result

    result = research.research(args["topic"], profile["domain"], args["depth"])
    if args["depth"] == "R3":
        corpus = research.comparison_tracks(result)
        full_sources = {item["id"] for entries in corpus.values() for item in entries if item["status"] == "direct_read"}
        if len(full_sources) > 1 and app.provider:
            try:
                comparison, _ = app._model("research_compare", prompts.RESEARCH_COMPARE,
                                           {"topic": args["topic"], "sources": corpus},
                                           prompts.RESEARCH_COMPARE_SCHEMA, 1300)
                research.apply_comparison(result, comparison)
            except ToolError:
                result["comparison_unavailable"] = True

    def save(store):
        current = store.path_active(sid)
        if (current["id"] if current else None) != path_id or store.goal_get(sid) != goal:
            raise ToolError("E_CONFLICT", "课程目标或路径已变化，请重新调研")
        previous = domain.latest_research(store, sid, path_id)
        if previous and previous.get("goal") == goal["terminal"]:
            research.accumulate(previous, result)
        result.update(path_id=path_id, goal=goal["terminal"])
        store._insert_eval(sid, "domain_research", result)
        return result

    return save
