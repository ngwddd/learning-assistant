"""OpenAI Responses adapter. Request data and credentials stay out of telemetry."""

from dataclasses import dataclass
import json
import socket
import time
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from errors import ToolError


@dataclass(frozen=True)
class Generation:
    value: dict
    request_id: str
    input_tokens: int | None
    output_tokens: int | None


class ModelProvider(Protocol):
    name: str
    model: str
    capabilities: frozenset[str]

    def generate(self, task, instructions, context, schema, *, max_output_tokens) -> Generation: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenAIResponses:
    name = "openai"
    capabilities = frozenset({"structured_output"})
    url = "https://api.openai.com/v1/responses"

    def __init__(self, api_key, model, *, timeout=35):
        self._api_key = api_key
        self.model = model
        self.timeout = timeout

    def generate(self, task, instructions, context, schema, *, max_output_tokens):
        data = {"model": self.model, "instructions": instructions, "input": json.dumps(context, ensure_ascii=False),
                "text": {"format": {"type": "json_schema", "name": task, "strict": True, "schema": schema}},
                "store": False, "max_output_tokens": max_output_tokens}
        request = Request(self.url, method="POST", data=json.dumps(data).encode(),
                          headers={"Authorization": "Bearer " + self._api_key, "Content-Type": "application/json"})
        opener = build_opener(_NoRedirect())
        for attempt in range(2):
            try:
                with opener.open(request, timeout=self.timeout) as response:
                    reply = json.load(response)
                    request_id = response.headers.get("x-request-id", "")
                break
            except HTTPError as error:
                with error:
                    usage_error = error.read(16384) if error.code == 429 else b""
                if b'insufficient_quota' in usage_error or error.code == 402:
                    raise ToolError("E_MODEL_QUOTA", "模型项目余额或用量配额不足") from None
                if error.code in (401, 403):
                    raise ToolError("E_MODEL_AUTH", "模型项目凭据或权限不可用") from None
                if error.code == 429 and attempt == 0:
                    time.sleep(0.5)
                    continue
                code = "E_MODEL_RATE" if error.code == 429 else "E_MODEL_UPSTREAM"
                raise ToolError(code, "模型服务未能接受请求") from None
            except (TimeoutError, socket.timeout):
                raise ToolError("E_MODEL_TIMEOUT", "模型请求超时") from None
            except (URLError, OSError):
                raise ToolError("E_MODEL_UPSTREAM", "无法连接模型服务") from None
            except (ValueError, UnicodeError):
                raise ToolError("E_MODEL_OUTPUT", "模型响应格式无效") from None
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
        return Generation(value, request_id or reply.get("id", ""), *tokens)
