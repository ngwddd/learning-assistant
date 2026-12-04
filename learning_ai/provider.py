"""Responses adapters with distinct vendor wire settings and bounded retries."""

from dataclasses import dataclass
import json
import math
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock, Thread
import socket
import time
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from errors import ToolError
from validate import validate


@dataclass(frozen=True)
class Generation:
    value: dict
    request_id: str
    input_tokens: int | None
    output_tokens: int | None
    model_reported: str | None = None


class ModelProvider(Protocol):
    name: str
    model: str
    capabilities: frozenset[str]

    def generate(self, task, instructions, context, schema, *, max_output_tokens, on_request=None) -> Generation: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NETWORK_LIMIT = 8
_NETWORK_SLOTS = BoundedSemaphore(_NETWORK_LIMIT)
_NETWORK_LOCK = Lock()
_NETWORK_STATE = {"active": 0, "past_deadline": 0}
VENDOR_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/responses",
    "deepseek": "https://api.deepseek.com/responses",
}


def network_status():
    with _NETWORK_LOCK:
        return {"active": _NETWORK_STATE["active"], "past_deadline": _NETWORK_STATE["past_deadline"],
                "capacity": _NETWORK_LIMIT}


class _HTTPFailure(Exception):
    def __init__(self, code, body):
        self.code = code
        self.body = body


class OpenAIResponses:
    name = "openai"
    capabilities = frozenset({"structured_output"})
    url = "https://api.openai.com/v1/responses"

    def __init__(self, api_key, model, *, timeout=None, plan_timeout=90, review_timeout=45):
        self._api_key = api_key
        self.model = model
        self.plan_timeout = timeout or plan_timeout
        self.review_timeout = timeout or review_timeout

    def options(self, format):
        format["strict"] = True
        return {"store": False}

    def generate(self, task, instructions, context, schema, *, max_output_tokens, on_request=None):
        return self._generate(task, instructions, context, schema, max_output_tokens, on_request,
                              deadline=self._deadline(task))

    def _deadline(self, task):
        budget = self.review_timeout if task == "answer_review" else self.plan_timeout
        # Round the absolute deadline inward so subtraction cannot exceed the configured budget.
        return math.nextafter(time.monotonic() + budget, -math.inf)

    def _generate(self, task, instructions, context, schema, max_output_tokens, on_request, *, deadline,
                  json_mode=False, rate_retry=True):
        format = {"type": "json_object"} if json_mode else {"type": "json_schema", "name": task, "schema": schema}
        data = {"model": self.model, "instructions": instructions, "input": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                "text": {"format": format}, "max_output_tokens": max_output_tokens, **self.options(format)}
        endpoint = VENDOR_ENDPOINTS.get(self.name)
        if not endpoint or self.url != endpoint:
            raise ToolError("E_MODEL_CONFIG", "未批准的模型服务端点")
        request = Request(endpoint, method="POST", data=json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(),
                          headers={"Authorization": "Bearer " + self._api_key, "Content-Type": "application/json"})
        reply, request_id = self._request(request, deadline, on_request, rate_retry=rate_retry)
        if not isinstance(reply, dict) or reply.get("status") != "completed":
            raise ToolError("E_MODEL_OUTPUT", "模型未完成结构化输出")
        try:
            parts = [part["text"] for item in reply.get("output", []) if item.get("type") == "message"
                     for part in item.get("content", []) if part.get("type") == "output_text"]
            value = json.loads("".join(parts))
            usage = reply.get("usage") or {}
            token_counts = tuple(usage.get(key) for key in ("input_tokens", "output_tokens"))
        except (ValueError, AttributeError, KeyError, TypeError):
            raise ToolError("E_MODEL_OUTPUT", "模型未返回可校验的 JSON") from None
        tokens = [count if type(count) is int and count >= 0 else None for count in token_counts]
        return Generation(value, request_id or reply.get("id", ""), *tokens, model_reported=reply.get("model"))

    def _request(self, request, deadline, on_request, *, rate_retry=True):
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        for attempt in range(2 if rate_retry else 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._timeout()
            try:
                return self._exchange(opener, request, deadline, on_request)
            except _HTTPFailure as error:
                usage_error = error.body
                if b'insufficient_quota' in usage_error or error.code == 402:
                    raise ToolError("E_MODEL_QUOTA", "模型项目余额或用量配额不足") from None
                if error.code in (401, 403):
                    raise ToolError("E_MODEL_AUTH", "模型项目凭据或权限不可用") from None
                if error.code == 429 and rate_retry and attempt == 0 and deadline - time.monotonic() > 0.5:
                    time.sleep(0.5)
                    continue
                code = "E_MODEL_RATE" if error.code == 429 else "E_MODEL_UPSTREAM"
                raise ToolError(code, "模型服务未能接受请求") from None
            except URLError as error:
                if isinstance(error.reason, (TimeoutError, socket.timeout)):
                    self._timeout()
                raise ToolError("E_MODEL_UPSTREAM", "无法连接模型服务") from None
            except TimeoutError:
                self._timeout()
            except OSError:
                raise ToolError("E_MODEL_UPSTREAM", "无法连接模型服务") from None
            except (ValueError, UnicodeError):
                raise ToolError("E_MODEL_OUTPUT", "模型响应格式无效") from None

    def _exchange(self, opener, request, deadline, on_request):
        # Enforce the caller's wall-clock deadline even during DNS, TLS and slow headers.
        # The in-flight provider request may still be billable after the caller stops waiting.
        result = Queue(maxsize=1)
        if not _NETWORK_SLOTS.acquire(blocking=False):
            raise ToolError("E_MODEL_BUSY", "模型连接容量已满，请稍后重试")
        try:
            if on_request:
                on_request()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._timeout()
        except BaseException:
            _NETWORK_SLOTS.release()
            raise
        state = {"done": False, "expired": False}
        with _NETWORK_LOCK:
            _NETWORK_STATE["active"] += 1

        def receive():
            try:
                with opener.open(request, timeout=remaining) as response:
                    if hasattr(response, "read1"):
                        content = bytearray()
                        while chunk := response.read1(16384):
                            content.extend(chunk)
                            if time.monotonic() >= deadline:
                                self._timeout()
                            if len(content) > 4_194_304:
                                raise ToolError("E_MODEL_OUTPUT", "模型响应超过可读取大小")
                        reply = json.loads(content)
                    else:
                        reply = json.load(response)
                    result.put((True, (reply, response.headers.get("x-request-id", ""))))
            except HTTPError as error:
                try:
                    with error:
                        body = error.read(16384) if error.code == 429 else b""
                    result.put((False, _HTTPFailure(error.code, body)))
                except Exception as read_error:
                    result.put((False, read_error))
            except Exception as error:
                result.put((False, error))
            finally:
                with _NETWORK_LOCK:
                    state["done"] = True
                    _NETWORK_STATE["active"] -= 1
                    if state["expired"]:
                        _NETWORK_STATE["past_deadline"] -= 1
                _NETWORK_SLOTS.release()

        try:
            Thread(target=receive, daemon=True).start()
        except BaseException:
            with _NETWORK_LOCK:
                _NETWORK_STATE["active"] -= 1
            _NETWORK_SLOTS.release()
            raise
        try:
            success, value = result.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            with _NETWORK_LOCK:
                if not state["done"]:
                    state["expired"] = True
                    _NETWORK_STATE["past_deadline"] += 1
            self._timeout()
        if time.monotonic() >= deadline:
            self._timeout()
        if not success:
            raise value
        return value

    @staticmethod
    def _timeout():
        raise ToolError("E_MODEL_TIMEOUT", "模型请求超时") from None


class DeepSeekResponses(OpenAIResponses):
    capabilities = OpenAIResponses.capabilities | {"compact_plan", "method_review_choices", "compact_task_policy"}
    name = "deepseek"
    url = "https://api.deepseek.com/responses"

    def __init__(self, api_key, model="deepseek-flash", **timeouts):
        super().__init__(api_key, model, **timeouts)

    def options(self, format):
        return {"reasoning": {"effort": "none"}}


    def generate(self, task, instructions, context, schema, *, max_output_tokens, on_request=None):
        deadline = self._deadline(task)
        try:
            result = self._generate(task, instructions, context, schema, max_output_tokens, on_request,
                                    deadline=deadline)
            if not validate(result.value, schema):
                return result
            raise ToolError("E_MODEL_OUTPUT", "DeepSeek 输出与请求结构不一致")
        except ToolError as error:
            if error.code != "E_MODEL_OUTPUT" or deadline - time.monotonic() <= 1:
                raise
        # DeepSeek can complete a structured response with invalid JSON. A single
        # fallback uses its JSON object mode and validates against the same schema.
        prompt = instructions + "\n只返回 JSON 对象。JSON Schema: " + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        answer = self._generate(task, prompt, context, schema, max_output_tokens, on_request,
                                deadline=deadline, json_mode=True, rate_retry=False)
        if validate(answer.value, schema):
            raise ToolError("E_MODEL_OUTPUT", "DeepSeek 的 JSON 输出未通过校验")
        return answer
