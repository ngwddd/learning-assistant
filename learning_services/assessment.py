"""MCP adapters for assessment and artifact handling."""

from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from artifact_files import media_kind
from learning_core.coach import Coach
from errors import ToolError
from learning_core.requirements import need, need_session, require_current_plan
from learning_policy import checkpoint_requires_record, has_observation
from learning_core.assessment import band_gate, graduation, record_checkpoint


def upload_checkpoint_image(st, args):
    sid = args["session_id"]
    need_session(st, sid)
    active = st.path_active(sid)
    if not active:
        raise ToolError("E_CONFLICT", "先开始课程再提交原始证据。")
    require_current_plan(st, sid, active["spec"])
    scope = Coach(st).practice_scope(sid, active["spec"])
    code = args["band_code"]
    if not scope or scope["band_code"] != code or not scope["checkpoint_ready"]:
        raise ToolError("E_CONFLICT", "请先完成当前阶段练习。")
    band = next(item for item in active["spec"]["bands"] if item["code"] == code)
    if "image" not in band["gate"].get("sensory_evidence", {}).values():
        raise ToolError("E_CONFLICT", "本阶段不要求附上原始图片。")
    try:
        image = b64decode(args["data"], validate=True)
    except (Base64Error, ValueError) as error:
        raise ToolError("E_SCHEMA", "无法读取原始图片。") from error
    if not 0 < len(image) <= 1048576 or media_kind(image[:32]) != "image":
        raise ToolError("E_SCHEMA", "请选择不超过 1 MB 的 PNG、JPEG、GIF 或 WebP 原图。")
    name = "阶段原图 " + code
    digest = sha256(image).hexdigest()
    registered = [item for item in st.list_artifacts(sid) if item["name"] == name
                  and Path(item["path"]).name.startswith("stage-evidence-")]
    for item in registered:
        if item["sha256"] == digest:
            try:
                if st.local_input(item["path"]).is_file():
                    return {"artifact_id": item["id"], "confirmed": False}
            except FileNotFoundError:
                continue
    if len(registered) >= 8:
        raise ToolError("E_CONFLICT", "此阶段已登记 8 份原图，请使用现有产物编号，或通过维护流程处理。")
    temporary = None
    try:
        with NamedTemporaryFile(dir=st.root, prefix="stage-evidence-", suffix=".bin", delete=False) as output:
            temporary = Path(output.name)
            output.write(image)
        artifact = st.attach_artifact(sid, name, str(temporary))
    except (OSError, ToolError):
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise
    return {"artifact_id": artifact["artifact_id"], "confirmed": False}


def verify_artifacts(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    res = Coach(st).verify_artifacts(sid, args.get("band_code", ""))
    if res["items"]:
        st.eval_save(sid, "artifact_check", res)
    return {"ok": True, **res}


def attach_artifact(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    task_id = args.get("task_id", "")
    if task_id:
        task = st.get_task(task_id)
        if not task or task["session_id"] != sid:
            raise ToolError("E_NOTFOUND", "产物关联题目不存在，或属于其他学习会话")
    try:
        res = st.attach_artifact(sid, need(args, "name"), need(args, "path"), task_id)
    except FileNotFoundError as exc:
        raise ToolError("E_NOTFOUND", "产物文件不存在") from exc
    except OSError as exc:
        raise ToolError("E_SCHEMA", "无法读取此产物，或文件超过 64 MiB") from exc
    return {"ok": True, **res,
            "note": "产物已登记：哈希入库存档，改一个字节就对不上"}


def list_artifacts(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    rows = st.list_artifacts(sid)
    return {"ok": True, "count": len(rows),
            "items": [{"artifact_id": r["id"], "name": r["name"], "sha256": r["sha256"][:12] + "…",
                       "size": r["size"], "task_id": r["task_id"]} for r in rows]}


def pass_band_manual(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    band_code = need(args, "band_code")
    path = st.path_active(sid)
    if not path or band_code not in {band["code"] for band in path["spec"]["bands"]}:
        raise ToolError("E_NOTFOUND", "当前路径没有阶段带 %s" % band_code)
    require_current_plan(st, sid, path["spec"])
    if not args.get("confirm_external") or not has_observation(args.get("note")):
        raise ToolError("E_CONFLICT", "人工放行需要明确确认外部测评，并写下证据和放行原因")
    if path["spec"].get("launch"):
        band = next(item for item in path["spec"]["bands"] if item["code"] == band_code)
        if checkpoint_requires_record(band["gate"]):
            raise ToolError("E_CONFLICT", "已配置必查项、感官证据或机器复算的阶段须提交 checkpoint_record")
        scope = Coach(st).practice_scope(sid, path["spec"])
        if scope["band_code"] != band_code:
            raise ToolError("E_CONFLICT", "人工确认只能作用于当前阶段带")
    if st.checkpoint_results(sid, path["id"]).get(band_code, {}).get("status") == "needs_review":
        raise ToolError("E_CONFLICT", "此阶段的学习证据有判分修正，请用 checkpoint_record 重新复核")
    res = st.manual_pass(sid, band_code, args.get("note", ""), path_id=path["id"])
    return {"ok": True, **res,
            "note": "人工放行已留痕：band_gate 会跳过这一段，但节点本身仍记为没稳"}
