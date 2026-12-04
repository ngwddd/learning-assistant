"""Validate, reserve and settle a single logical model task."""

from time import monotonic

from errors import ToolError
from storage import model_records as records
from storage.common import transaction
from validate import validate
from . import prompts, policy


def generate(store_scope, provider, task, instructions, context, schema, output_tokens, *, call_limit, token_limit, prices):
    if provider is None or "structured_output" not in provider.capabilities:
        raise ToolError("E_MODEL_CONFIG", "当前工作区未配置支持结构化输出的模型")
    context = policy.outbound_context(task, context)
    instructions, provenance = policy.compile_task(
        task, instructions, schema, context, compact="compact_task_policy" in provider.capabilities)
    estimated_input = len(records.encoded([instructions, context, schema]).encode()) + 512
    if estimated_input > 192 * 1024:
        raise ToolError("E_MODEL_OUTPUT", "学习资料超出单次模型请求的大小限制，请减少摘录")
    tokens = estimated_input + output_tokens
    with store_scope() as store, transaction(store.main, immediate=True):
        run = records.start_model(store.main, task, provider, prompts.VERSION, tokens, provenance)

    def reserve():
        with store_scope() as store, transaction(store.main, immediate=True):
            records.reserve_request(store.main, run, tokens,
                                    call_limit=call_limit, token_limit=token_limit)

    start = monotonic()
    result = None
    status = "E_MODEL_UPSTREAM"
    try:
        result = provider.generate(task, instructions, context, schema,
                                   max_output_tokens=output_tokens, on_request=reserve)
        if (validate(result.value, schema) or not policy.allowed_output(result.value, schema)
                or not policy.semantic_output(task, result.value)):
            raise ToolError("E_MODEL_OUTPUT", "模型输出不符合生成契约")
        status = "ok"
    except ToolError as error:
        status = error.code
        raise
    finally:
        with store_scope() as store, transaction(store.main, immediate=True):
            requests = records.request_count(store.main, run)
            usage = records.measure_usage(run, result, requests, tokens, prices)
            records.settle_model(store.main, run, status, int((monotonic() - start) * 1000),
                                 result, usage["cost_usd_estimate"])
    return result.value, usage
