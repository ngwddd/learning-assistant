"""Loopback HTTP service. Use an authenticated HTTPS reverse proxy for a private PoC."""

import argparse
from decimal import Decimal, InvalidOperation
import logging
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path

from errors import ToolError
from validate import SchemaError
from .application import Application, error_response
from .provider import OpenAIResponses

_MAX_BODY = 65536
_LOG = logging.getLogger(__name__)


def make_server(address, root, credentials, *, provider=None, origins=(), call_limit=25, token_limit=250_000):
    if (not isinstance(credentials, dict) or not credentials or
            any(not isinstance(name, str) or not name.isascii() or not name.replace("-", "").isalnum()
                or not isinstance(token, str) or not token.isascii() or len(token) < 32
                or any(ch.isspace() for ch in token) for name, token in credentials.items()) or
            len(set(credentials.values())) != len(credentials)):
        raise ValueError("工作区需要独立的高熵 ASCII 访问令牌和字母数字名称")
    root = Path(root).resolve()
    workspaces = {name: (root / name).resolve() for name in credentials}
    if len(set(workspaces.values())) != len(workspaces) or any(path.parent != root for path in workspaces.values()):
        raise ValueError("工作区必须是根目录下互相独立的目录")
    applications = [(token, Application(workspaces[name], provider, call_limit=call_limit, token_limit=token_limit))
                    for name, token in credentials.items()]

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def log_message(self, *_args):
            pass

        def log_error(self, *_args):
            pass

        def _response(self, status, result=None):
            body = json.dumps(result, ensure_ascii=False).encode() if result is not None else b""
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Vary", "Origin")
            origin = self.headers.get("Origin")
            if origin and origin in origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Idempotency-Key")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_OPTIONS(self):
            allowed = self.headers.get("Origin") in origins
            self._response(204 if allowed else 403)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and origin not in origins:
                return self._response(403, {"code": "E_ORIGIN"})
            supplied = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if supplied == self.headers.get("Authorization", "") or not supplied.isascii():
                return self._response(401, {"code": "E_AUTH"})
            app = next((app for token, app in applications if compare_digest(supplied, token)), None)
            if app is None:
                return self._response(401, {"code": "E_AUTH"})
            if not self.path.startswith("/v1/"):
                return self._response(404, {"code": "E_NOTFOUND"})
            if self.headers.get_content_type() != "application/json":
                return self._response(415, {"code": "E_SCHEMA"})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 1 <= size <= _MAX_BODY or self.headers.get("Transfer-Encoding"):
                    return self._response(413, {"code": "E_SIZE"})
                raw = self.rfile.read(size)
                if len(raw) != size:
                    return self._response(400, {"code": "E_SCHEMA"})
                args = json.loads(raw.decode("utf-8"), parse_constant=_invalid_constant)
                status, data = app.execute(self.path[4:], args, self.headers.get("Idempotency-Key"))
            except (ValueError, UnicodeError, RecursionError, ToolError, SchemaError) as error:
                status, data = error_response(error)
            except (OSError, TimeoutError):
                status, data = 503, {"ok": False, "code": "E_IO"}
            except Exception as error:
                _LOG.error("HTTP operation failed (%s)", type(error).__name__)
                status, data = 500, {"ok": False, "code": "E_INTERNAL"}
            self._response(status, data)

    return ThreadingHTTPServer(address, Handler)


def _invalid_constant(_value):
    raise ValueError("JSON 必须使用有限数字")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="工作区父目录，每个用户独立保存")
    parser.add_argument("--port", default=8770, type=int)
    parser.add_argument("--origin", action="append", default=[])
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL"))
    parser.add_argument("--call-limit", type=int, default=25)
    parser.add_argument("--token-limit", type=int, default=250000)
    parser.add_argument("--budget-usd", help="可选累计费用上限，需配置输入及输出的每百万令牌费率")
    parser.add_argument("--input-usd-per-million")
    parser.add_argument("--output-usd-per-million")
    args = parser.parse_args(argv)
    cost_fields = (args.budget_usd, args.input_usd_per_million, args.output_usd_per_million)
    if any(value is not None for value in cost_fields):
        try:
            budget, input_rate, output_rate = (Decimal(value) for value in cost_fields)
            if not all(value.is_finite() and value > 0 for value in (budget, input_rate, output_rate)):
                raise ValueError()
            # Use the larger rate for all reserved tokens, including estimated input.
            args.token_limit = min(args.token_limit, int(budget * 1_000_000 / max(input_rate, output_rate)))
        except (InvalidOperation, TypeError, ValueError, ArithmeticError):
            parser.error("费用预算需要三个有效正数")
    if min(args.call_limit, args.token_limit) < 1:
        parser.error("预算必须为正数")
    key = os.environ.get("OPENAI_API_KEY")
    if bool(key) != bool(args.model):
        parser.error("使用模型时需配置 OPENAI_API_KEY 与 OPENAI_MODEL")
    try:
        clients = json.loads(os.environ.get("STUDY_WEB_CLIENTS", "{}"))
        provider = OpenAIResponses(key, args.model) if key else None
        http = make_server(("127.0.0.1", args.port), args.root, clients, provider=provider, origins=args.origin,
                           call_limit=args.call_limit, token_limit=args.token_limit)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    with http:
        print(f"Study Path HTTP on http://127.0.0.1:{http.server_port}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
