"""Web records share the learning database transaction and its snapshots."""

from hashlib import sha256
import json
from uuid import uuid4

from errors import ToolError


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def request_digest(route, args):
    return sha256(encoded([route, args]).encode()).hexdigest()


def receipt(db, key, digest):
    row = db.execute("SELECT digest,response FROM web_receipt WHERE id=?", (key,)).fetchone()
    if not row:
        return None
    previous, response = row
    if previous != digest:
        raise ToolError("E_CONFLICT", "幂等键已用于其他请求")
    if response is None:
        raise ToolError("E_LEGACY_RECEIPT", "旧版中断的请求无法自动确认，请核对已有课程与作答后再操作")
    return json.loads(response)


def save_receipt(db, key, digest, response):
    db.execute("INSERT INTO web_receipt VALUES (?,?,?)", (key, digest, encoded(response)))


def save_draft(db, plan, goal):
    draft_id = uuid4().hex
    db.execute("INSERT INTO web_draft VALUES (?,?,?)", (draft_id, encoded(plan), encoded(goal)))
    return draft_id


def read_draft(db, draft_id):
    row = db.execute("SELECT plan,goal FROM web_draft WHERE id=?", (draft_id,)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "草案不存在")
    return tuple(json.loads(value) for value in row)


def start_model(db, task, provider, version, tokens, provenance=None):
    run_id = uuid4().hex
    db.execute("INSERT INTO web_model_run (id,task,provider,model,prompt_version,schema_version,status,reserved_tokens) "
               "VALUES (?,?,?,?,?,?,'reserved',?)", (run_id, task, provider.name, provider.model, version, "1", tokens))
    db.execute("UPDATE web_model_run SET policy_meta=? WHERE id=?", (encoded(provenance or {}), run_id))
    return run_id


def reserve_request(db, run, tokens, *, call_limit, token_limit):
    if call_limit is not None or token_limit is not None:
        count, total = db.execute(
            "SELECT COALESCE(SUM(requests),0), COALESCE(SUM("
            "CASE WHEN input_tokens IS NOT NULL AND output_tokens IS NOT NULL "
            "THEN (requests-1)*reserved_tokens+input_tokens+output_tokens "
            "ELSE requests*reserved_tokens END),0) FROM web_model_run"
        ).fetchone()
        if (call_limit is not None and count >= call_limit
                or token_limit is not None and total + tokens > token_limit):
            raise ToolError("E_MODEL_BUDGET", "工作区达到模型请求次数或令牌预算")
    db.execute("UPDATE web_model_run SET requests=requests+1 WHERE id=?", (run,))


def settle_model(db, run_id, status, elapsed, result, cost):
    db.execute("UPDATE web_model_run SET status=?,elapsed_ms=?,request_id=?,input_tokens=?,output_tokens=?,"
               " cost_usd_estimate=?,model_reported=? WHERE id=?",
               (status, elapsed, result.request_id if result else None,
                result.input_tokens if result else None, result.output_tokens if result else None, cost, getattr(result, "model_reported", None), run_id))


def measure_usage(run, result, requests, reserved_tokens, prices):
    incoming = result.input_tokens if result else None
    outgoing = result.output_tokens if result else None
    known = incoming is not None and outgoing is not None
    unobserved = max(0, requests - int(known)) * reserved_tokens
    final = total = None
    if prices:
        if known:
            final = (prices[0] * incoming + prices[1] * outgoing) / 1_000_000
        if known or unobserved:
            total = (final or 0) + max(prices) * unobserved / 1_000_000
    return {"run_id": run, "input_tokens": incoming, "output_tokens": outgoing, "requests": requests,
            "estimated_unobserved_tokens": unobserved, "cost_usd_estimate": str(total) if total is not None else None,
            "final_response_cost_usd_estimate": str(final) if final is not None else None}


def request_count(db, run):
    return db.execute("SELECT requests FROM web_model_run WHERE id=?", (run,)).fetchone()[0]
