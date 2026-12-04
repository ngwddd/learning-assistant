"""HTTP service for local workspaces and standalone HTTPS hosting."""

import argparse
from contextlib import contextmanager
from uuid import uuid4
from project_version import SERVER_VERSION
from learning_web.backup import ISOLATED_MARKER
from base64 import b64decode
from binascii import Error as Base64Error
from decimal import Decimal, InvalidOperation
import logging
from hashlib import pbkdf2_hmac
from hmac import compare_digest, digest as hmac_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import ssl
from pathlib import Path
from time import monotonic
from threading import BoundedSemaphore, Lock, Thread
import sqlite3
from urllib.parse import urlsplit
import signal

from errors import ToolError
from validate import SchemaError
from learning_services.application import Application, error_response
from learning_services.intake import ENCODED_LIMIT
from learning_ai.provider import DeepSeekResponses, OpenAIResponses
from .auth_admin import open_deployed_auth, prepare_runtime_workspaces
from .auth_http import AUTH_FIELDS, PUBLIC_ASSETS, PUBLIC_PAGES, AccountHTTP
from .auth_service import AuthError, AuthService, password_minimum
from . import account_profile
from .auth_store import AuthStore, auth_path
from .workspace_layout import ready, workspace_paths
from .workspace_registry import WorkspaceRegistry

_MAX_BODY = 65536
_PASSWORD_ROUNDS = 600_000
_LOG = logging.getLogger(__name__)


class LearningHTTPServer(ThreadingHTTPServer):
    # Close waits for in-flight request handlers before a workspace is removed.
    daemon_threads = False
    block_on_close = True
    # Queue short connection bursts separately from the active-handler limit.
    request_queue_size = 128

    def process_request(self, request, address):
        if self.slots is not None and not self.slots.acquire(blocking=False):
            if not self.busy_slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                Thread(target=self.reply_busy, args=(request,), daemon=True).start()
            except BaseException:
                self.busy_slots.release()
                self.shutdown_request(request)
                raise
            return
        try:
            super().process_request(request, address)
        except BaseException:
            if self.slots is not None:
                self.slots.release()
            raise

    def reply_busy(self, request):
        try:
            # Read enough of the request to avoid discarding the response when TCP closes.
            # Slow clients get a small, separate pool and cannot block new connections.
            until = monotonic() + 0.25
            received = bytearray()
            while len(received) < 8192 and b"\r\n\r\n" not in received:
                remaining = until - monotonic()
                if remaining <= 0:
                    break
                request.settimeout(remaining)
                try:
                    chunk = request.recv(8192 - len(received))
                except TimeoutError:
                    break
                if not chunk:
                    break
                received.extend(chunk)
            first = received.partition(b"\r\n")[0]
            health = first in (b"GET /healthz HTTP/1.0", b"GET /healthz HTTP/1.1")
            body = b'{"ok":true}' if health else b'{"code":"E_BUSY"}'
            status = b"200 OK\r\n" if health else b"503 Service Unavailable\r\nRetry-After: 1\r\n"
            response = (b"HTTP/1.1 " + status + b"Connection: close\r\nContent-Type: application/json\r\n"
                        b"Cache-Control: no-store\r\n" + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            request.settimeout(0.25)
            request.sendall(response)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)
            self.busy_slots.release()

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            if self.slots is not None:
                self.slots.release()

    slots = None

_ASSETS = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
           "/login.css": ("login.css", "text/css"), "/login.js": ("login.js", "text/javascript"),
           "/account-ui.js": ("account-ui.js", "text/javascript"),
           "/intake.js": ("intake.js", "text/javascript"),
           "/course-flow.js": ("course-flow.js", "text/javascript"),
           "/course-tools.js": ("course-tools.js", "text/javascript"),
           "/studio.js": ("studio.js", "text/javascript"), "/study-ui.js": ("study-ui.js", "text/javascript"), "/app.js": ("app.js", "text/javascript"), "/requests.js": ("requests.js", "text/javascript"),
           "/draft-cache.js": ("draft-cache.js", "text/javascript"),
           "/phase4.js": ("phase4.js", "text/javascript"), "/phase5.js": ("phase5.js", "text/javascript")}


def make_server(address, root, credentials, *, provider=None, origins=(), call_limit=25, token_limit=250_000,
                prices=None, tls_context=None, requests_per_minute=0,
                preauth_per_minute=0, max_connections=0, check_storage=False, private_ui=False,
                password_hashes=None, unlimited_workspaces=(), auth=None, development_auth=False):
    if auth and (credentials or password_hashes or unlimited_workspaces):
        raise ValueError("Account mode cannot authorize legacy credentials")
    if development_auth and (not auth or address[0] not in {"127.0.0.1", "::1", "localhost"}):
        raise ValueError("Development cookies require a loopback HTTP listener")
    if auth and not development_auth and (not origins or any(not origin.startswith("https://") for origin in origins)):
        raise ValueError("Account mode requires an explicit HTTPS origin")
    registry = WorkspaceRegistry(root, provider, call_limit=call_limit, token_limit=token_limit, prices=prices) if auth else None
    account = AccountHTTP(auth, origins, development=development_auth, registry=registry) if auth else None
    password_hashes = {} if password_hashes is None else password_hashes
    if (not isinstance(credentials, dict) or not isinstance(password_hashes, dict) or
            not (credentials or password_hashes or auth) or credentials.keys() & password_hashes.keys() or
            any(not isinstance(name, str) or not name.isascii() or not name.replace("-", "").isalnum()
                for name in (*credentials, *password_hashes)) or
            any(not isinstance(token, str) or not token.isascii() or len(token) < 32
                or any(ch.isspace() for ch in token) for token in credentials.values()) or
            len(set(credentials.values())) != len(credentials)):
        raise ValueError("工作区需要独立的高熵 ASCII 访问令牌和字母数字名称")
    if password_hashes and not private_ui:
        raise ValueError("工作区密码登录需要启用私有页面")
    passwords = {}
    for name, encoded in password_hashes.items():
        try:
            salt_hex, digest_hex = encoded.split("$")
            salt, digest = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
            if len(salt) != 16 or len(digest) != 32:
                raise ValueError
        except (AttributeError, ValueError):
            raise ValueError("工作区密码需要 16 字节盐和 32 字节 PBKDF2 哈希") from None
        passwords[name] = salt, digest
    if min(requests_per_minute, preauth_per_minute, max_connections) < 0:
        raise ValueError("请求频率限制不能为负数")
    limit_lock = Lock()
    request_budget = {}
    verified_logins = {}
    cache_key = os.urandom(32)
    storage_probe = {"expires": 0.0, "ok": False, "after": ""}
    storage_probe_lock = Lock()

    def deployment_ready():
        if not auth:
            return ready(workspaces.values())
        with storage_probe_lock:
            if monotonic() >= storage_probe["expires"]:
                if not auth.store.ready():
                    return False
                users = auth.readiness_batch(storage_probe["after"])
                storage_probe["ok"] = registry.ready(users)
                storage_probe["after"] = users[-1] if len(users) == 16 else ""
                storage_probe["expires"] = monotonic() + 10
            return storage_probe["ok"]

    def take_request(app, rate):
        if not rate:
            return True
        with limit_lock:
            now = monotonic()
            previous, tokens = request_budget.get(app, (now, rate))
            available = min(rate, tokens + (now - previous) * rate / 60)
            allowed = available >= 1
            request_budget[app] = (now, available - int(allowed))
            return allowed

    unlimited = frozenset(unlimited_workspaces)
    if unlimited - (credentials.keys() | passwords.keys()):
        raise ValueError("不限模型额度的工作区必须已配置登录")
    workspaces = workspace_paths(root, (*credentials, *passwords))
    isolated = {name for name, path in workspaces.items() if (path / ISOLATED_MARKER).exists()}
    if not auth and provider and len(isolated) == len(workspaces):
        raise ValueError("Archive recovery workspaces must run without a model provider")
    applications = {
        name: Application(path, None if name in isolated else provider,
                          call_limit=None if name in unlimited else call_limit,
                          token_limit=None if name in unlimited else token_limit, prices=prices)
        for name, path in workspaces.items()
    }

    if check_storage:
        for app in applications.values():
            with app.store():
                pass

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def handle_one_request(self):
            self.request_id = uuid4().hex
            self.started_at = monotonic()
            super().handle_one_request()

        def send_response(self, code, message=None):
            super().send_response(code, message)
            self.send_header("X-Request-ID", self.request_id)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            if account and not development_auth:
                self.send_header("Strict-Transport-Security", "max-age=31536000")

        def log_request(self, code="-", size="-"):
            if not os.environ.get("STUDY_WEB_REQUEST_LOG"):
                return
            path = getattr(self, "path", "").partition("?")[0]
            route = path if path in _ASSETS or path in ("/healthz", "/readyz", "/versionz") else (
                "/v1/*" if path.startswith("/v1/") else "other")
            print(json.dumps({"event": "http_response", "request_id": self.request_id, "route": route,
                              "status": code, "elapsed_ms": round((monotonic() - self.started_at) * 1000),
                              "version": SERVER_VERSION}), flush=True)

        def log_message(self, *_args):
            pass

        def log_error(self, *_args):
            pass

        def _origin_allowed(self, origin):
            scheme = "https" if tls_context else "http"
            port = self.server.server_port
            return origin in origins or origin in (f"{scheme}://127.0.0.1:{port}", f"{scheme}://localhost:{port}")

        def _response(self, status, result=None, *, cookie=None, location=None):
            body = json.dumps(result, ensure_ascii=False).encode() if result is not None else b""
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Vary", "Origin")
            if result and "retry_after_s" in result:
                self.send_header("Retry-After", str(result["retry_after_s"]))
            if cookie:
                self.send_header("Set-Cookie", cookie)
            if location:
                self.send_header("Location", location)
            origin = self.headers.get("Origin")
            if not account and origin and self._origin_allowed(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Idempotency-Key")
            self.end_headers()
            if body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

        def _basic_workspace(self):
            scheme, _, value = self.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "basic" or not 1 <= len(value) <= 1024:
                return None
            try:
                name_bytes, _, secret = b64decode(value, validate=True).partition(b":")
                name = name_bytes.decode("ascii")
            except (Base64Error, ValueError, UnicodeError):
                return None
            if not secret:
                return None
            if name in passwords:
                fingerprint = hmac_digest(cache_key, name_bytes + b":" + secret, "sha256")
                with limit_lock:
                    cached, expiry = verified_logins.get(name, (b"", 0))
                    if monotonic() < expiry and compare_digest(cached, fingerprint):
                        return name
                if not take_request(("password", name), 40):
                    return None
                salt, digest = passwords[name]
                if compare_digest(pbkdf2_hmac("sha256", secret, salt, _PASSWORD_ROUNDS), digest):
                    with limit_lock:
                        verified_logins[name] = fingerprint, monotonic() + 120
                    return name
            if name in credentials and compare_digest(secret, credentials[name].encode("ascii")):
                return name
            return None

        def do_GET(self):
            if not self._valid_headers():
                return self._response(400, {"code": "E_SCHEMA"})
            path = self.path.partition("?")[0]
            if path == "/healthz":
                return self._response(200, {"ok": True})
            if path == "/readyz":
                try:
                    ok = deployment_ready()
                except (sqlite3.Error, OSError):
                    ok = False
                return self._response(200 if ok else 503, {"ok": ok})
            if account:
                return self._get_account(path)
            if path == "/v1/auth/workspace":
                if not passwords:
                    return self._response(204)
                origin = self.headers.get("Origin")
                if self.headers.get("X-Study-Bootstrap") != "1" or (origin and not self._origin_allowed(origin)):
                    return self._response(403, {"code": "E_ORIGIN"})
                if not take_request(None, preauth_per_minute):
                    return self._response(429, {"code": "E_RATE_LIMIT"})
                name = self._basic_workspace()
                if name is None:
                    return self._response(401, {"code": "E_AUTH"})
                return self._response(200, {"workspace": name}) if name in passwords else self._response(204)
            asset = _ASSETS.get(path)
            if not asset and path != "/versionz":
                return self._response(404, {"code": "E_NOTFOUND"})
            if private_ui or path == "/versionz":
                if not take_request(None, preauth_per_minute):
                    return self._response(429, {"code": "E_RATE_LIMIT"})
                if not self._basic_workspace():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="Learning Assistant", charset="UTF-8"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            if path == "/versionz":
                return self._response(200, {"version": SERVER_VERSION})
            self._asset(asset)

        def _get_account(self, path):
            if path == "/v1/auth/policy":
                return self._response(200, {"minimum_length": password_minimum()})
            if path in PUBLIC_ASSETS:
                return self._asset(_ASSETS[path])
            if (path not in PUBLIC_PAGES and path not in _ASSETS and path not in account_profile.READ_ROUTES
                    and path not in {"/app", "/versionz", "/v1/auth/session"}):
                return self._response(404, {"code": "E_NOTFOUND"})
            if not take_request(("public-account-get",), preauth_per_minute):
                return self._response(429, {"code": "E_RATE_LIMIT", "retry_after_s": 1})
            try:
                session = None if account.mixed_identity(self) else account.session(self, touch=False)
            except (sqlite3.Error, OSError):
                if path in PUBLIC_PAGES:
                    return self._asset(("login.html", "text/html"))
                return self._response(503, {"code": "E_BUSY", "retry_after_s": 2})
            if path in PUBLIC_PAGES:
                if session and not session.user["must_change_password"]:
                    return self._response(303, location="/app")
                return self._asset(("login.html", "text/html"))
            if path == "/v1/auth/session":
                return self._response(200, session.public()) if session else self._response(401, {"code": "E_AUTH"})
            if not session or session.user["must_change_password"]:
                if path == "/app":
                    return self._response(303, location="/login")
                return self._response(401, {"code": "E_AUTH"})
            if path == "/versionz":
                return self._response(200, {"version": SERVER_VERSION})
            if path in account_profile.READ_ROUTES:
                try:
                    return self._response(200, account_profile.read(auth, session, path))
                except ToolError:
                    return self._response(401, {"code": "E_AUTH"})
                except (sqlite3.Error, OSError):
                    return self._response(503, {"code": "E_BUSY", "retry_after_s": 2})
            return self._asset(_ASSETS["/" if path == "/app" else path])

        def _asset(self, asset):
            name, mime = asset
            body = (Path(__file__).resolve().parent / "static" / name).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Permissions-Policy", "microphone=(self)")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                             "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            allowed = not account and self._origin_allowed(self.headers.get("Origin"))
            self._response(204 if allowed else 403)

        def _reject_post(self, status, code, **details):
            # Windows can reset a closing connection if sent request bytes remain unread.
            # Ignore only a bounded body and never decode it or run unauthorized operations.
            try:
                size = int(self.headers.get("Content-Length", 0))
            except ValueError:
                size = 0
            if 0 < size <= _MAX_BODY and not self.headers.get("Transfer-Encoding"):
                deadline = monotonic() + 0.25
                try:
                    while size > 0:
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            break
                        self.request.settimeout(remaining)
                        chunk = self.rfile.read1(size)
                        if not chunk:
                            break
                        size -= len(chunk)
                except OSError:
                    pass
                finally:
                    self.request.settimeout(15)
            return self._response(status, {"code": code, **details})

        def _valid_headers(self):
            single = ("Host", "Content-Length", "Content-Type", "Authorization", "Cookie", "Origin",
                      "Idempotency-Key", "X-CSRF-Token", "X-Study-Auth", "X-Study-Workspace")
            lengths = self.headers.get_all("Content-Length") or []
            valid_length = not lengths or bool(re.fullmatch(r"[0-9]{1,9}", lengths[0]))
            return (not self.headers.get_all("Transfer-Encoding") and valid_length
                    and all(len(self.headers.get_all(name) or ()) <= 1 for name in single))

        def do_POST(self):
            if not self._valid_headers():
                self.close_connection = True
                return self._response(400, {"code": "E_SCHEMA"})
            path = self.path.partition("?")[0]
            origin = self.headers.get("Origin")
            if origin and not self._origin_allowed(origin):
                return self._reject_post(403, "E_ORIGIN")
            login_path = account and path in ("/v1/auth/login", "/v1/auth/activate")
            budget = ("public-auth", path) if login_path else None
            limit = min(preauth_per_minute, 120 if path.endswith("/login") else 45) if login_path else preauth_per_minute
            if not take_request(budget, limit):
                return self._reject_post(429, "E_RATE_LIMIT", retry_after_s=max(1, (60 + preauth_per_minute - 1) // preauth_per_minute))
            if account:
                if path in AUTH_FIELDS or path in account_profile.WRITE_FIELDS:
                    return account.post(self, path)
                try:
                    session = None if account.mixed_identity(self) else account.session(self, touch=False)
                    if not session:
                        return self._reject_post(401, "E_AUTH")
                    if not account.csrf(self, session):
                        return self._reject_post(403, "E_CSRF")
                    if session.user["must_change_password"]:
                        return self._reject_post(403, "E_PASSWORD_CHANGE_REQUIRED")
                    session = account.session(self)
                    if not session:
                        return self._reject_post(401, "E_AUTH")
                    app = registry.application(session.user["workspace_key"], session.user["quota_policy"])
                except (OSError, ValueError, sqlite3.Error):
                    return self._reject_post(503, "E_BUSY", retry_after_s=2)
                @contextmanager
                def authorize(*, write=False):
                    with auth.store.connect(write=write) as db:
                        account_profile.require_active(db, session, auth.clock)
                        yield
                return self._business_post(path, session.user["workspace_key"], app, authorize)
            scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
            name = None
            if scheme == "Bearer" and supplied.isascii():
                name = next((name for name, token in credentials.items() if compare_digest(supplied, token)), None)
            elif scheme.lower() == "basic" and origin and self.headers.get("X-Study-Workspace") in passwords:
                authenticated = self._basic_workspace()
                if authenticated == self.headers.get("X-Study-Workspace"):
                    name = authenticated
            app = applications.get(name)
            if app is None:
                return self._reject_post(401, "E_AUTH")
            return self._business_post(path, name, app)

        def _business_post(self, path, name, app, authorize=None):
            if not take_request(name, requests_per_minute):
                return self._reject_post(429, "E_RATE_LIMIT", retry_after_s=max(1, (60 + requests_per_minute - 1) // requests_per_minute))
            if not path.startswith("/v1/"):
                return self._reject_post(404, "E_NOTFOUND")
            if self.headers.get_content_type() != "application/json":
                return self._reject_post(415, "E_SCHEMA")
            try:
                size = int(self.headers.get("Content-Length", 0))
                limit = ENCODED_LIMIT + 4096 if path == "/v1/library/extract" else _MAX_BODY
                if not 1 <= size <= limit or self.headers.get("Transfer-Encoding"):
                    return self._response(413, {"code": "E_SIZE"})
                raw = self.rfile.read(size)
                if len(raw) != size:
                    return self._response(400, {"code": "E_SCHEMA"})
                args = json.loads(raw.decode("utf-8"), parse_constant=_invalid_constant)
                status, data = app.execute(path[4:], args, self.headers.get("Idempotency-Key"), authorize=authorize)
            except AuthError:
                status, data = 401, {"ok": False, "code": "E_AUTH"}
            except (ValueError, UnicodeError, RecursionError, ToolError, SchemaError) as error:
                status, data = error_response(error)
            except (OSError, TimeoutError):
                status, data = 503, {"ok": False, "code": "E_IO"}
            except Exception as error:
                _LOG.error("HTTP operation failed (%s)", type(error).__name__)
                status, data = 500, {"ok": False, "code": "E_INTERNAL"}
            self._response(status, data)

    server = LearningHTTPServer(address, Handler)
    server.slots = BoundedSemaphore(max_connections) if max_connections else None
    server.busy_slots = BoundedSemaphore(8)
    if tls_context is not None:
        try:
            server.socket = tls_context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        except BaseException:
            server.server_close()
            raise
    return server


def _invalid_constant(_value):
    raise ValueError("JSON 必须使用有限数字")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.environ.get("STUDY_WEB_ROOT"), help="工作区父目录，每个用户独立保存")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", default=os.environ.get("PORT", "8770"), type=int)
    parser.add_argument("--origin", action="append", default=None)
    parser.add_argument("--requests-per-minute", type=int, default=os.environ.get("STUDY_WEB_REQUESTS_PER_MINUTE"))
    parser.add_argument("--provider", choices=("deepseek", "openai", "none"),
                        default=os.environ.get("STUDY_MODEL_PROVIDER", "deepseek"))
    parser.add_argument("--model", help="覆盖所选供应商的模型 ID")
    parser.add_argument("--plan-timeout", type=int, default=90)
    parser.add_argument("--review-timeout", type=int, default=45)
    parser.add_argument("--tls-cert", help="本机或私有部署的 PEM 证书及证书链")
    parser.add_argument("--tls-key", help="PEM 私钥路径")
    parser.add_argument("--call-limit", type=int, default=os.environ.get("STUDY_CALL_LIMIT", "25"))
    parser.add_argument("--token-limit", type=int, default=os.environ.get("STUDY_TOKEN_LIMIT", "250000"))
    parser.add_argument("--budget-usd", default=os.environ.get("STUDY_BUDGET_USD"), help="可选累计费用上限，需配置输入及输出的每百万令牌费率")
    parser.add_argument("--input-usd-per-million", default=os.environ.get("STUDY_INPUT_USD_PER_MILLION"))
    parser.add_argument("--output-usd-per-million", default=os.environ.get("STUDY_OUTPUT_USD_PER_MILLION"))
    args = parser.parse_args(argv)
    if not args.root:
        parser.error("需要 --root 或 STUDY_WEB_ROOT")
    hosted = args.host not in {"127.0.0.1", "::1", "localhost"}
    if args.requests_per_minute is None:
        args.requests_per_minute = 120 if hosted else 0
    if not 0 <= args.port <= 65535 or args.requests_per_minute < 0:
        parser.error("端口或请求频率无效")
    origins = args.origin if args.origin is not None else os.environ.get("STUDY_WEB_ORIGINS", "").split()
    try:
        for origin in origins:
            parsed = urlsplit(origin)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or origin != f"{parsed.scheme}://{parsed.netloc}"):
                raise ValueError()
            _ = parsed.port
    except ValueError:
        parser.error("来源必须是完整的 HTTP(S) origin，不含路径")
    cost_fields = (args.budget_usd, args.input_usd_per_million, args.output_usd_per_million)
    prices = None
    if any(value is not None for value in cost_fields):
        try:
            budget, input_rate, output_rate = (Decimal(value) for value in cost_fields)
            if not all(value.is_finite() and value > 0 for value in (budget, input_rate, output_rate)):
                raise ValueError()
            # Use the larger rate for all reserved tokens, including estimated input.
            args.token_limit = min(args.token_limit, int(budget * 1_000_000 / max(input_rate, output_rate)))
            prices = (input_rate, output_rate)
        except (InvalidOperation, TypeError, ValueError, ArithmeticError):
            parser.error("费用预算需要三个有效正数")
    if min(args.call_limit, args.token_limit) < 1:
        parser.error("预算必须为正数")
    if args.provider not in ("deepseek", "openai", "none"):
        parser.error("STUDY_MODEL_PROVIDER 必须是 deepseek、openai 或 none")
    if (not 1 <= args.review_timeout <= 600 or not 1 <= args.plan_timeout <= 600
            or bool(args.tls_cert) != bool(args.tls_key)):
        parser.error("模型超时为 1–600 秒，启用 TLS 时需同时提供证书和私钥")
    selected = args.provider.upper()
    key = os.environ.get(f"{selected}_API_KEY") if args.provider != "none" else None
    default_model = "deepseek-flash" if args.provider == "deepseek" else None
    model = args.model or os.environ.get(f"{selected}_MODEL") or default_model
    if key and not model:
        parser.error(f"使用 {args.provider} 时需配置 {selected}_MODEL")
    try:
        auth_mode = os.environ.get("STUDY_AUTH_MODE", "legacy")
        if auth_mode not in {"legacy", "accounts"}:
            raise ValueError("STUDY_AUTH_MODE must be accounts or legacy")
        auth, development = None, False
        if auth_mode == "accounts":
            development = os.environ.get("STUDY_AUTH_LOCAL_HTTP") == "1"
            if development and (hosted or args.tls_cert):
                raise ValueError("Development cookies are only allowed for loopback HTTP")
            database = AuthStore(auth_path(args.root, os.environ.get("STUDY_AUTH_DB")))
            registry = WorkspaceRegistry(args.root)
            open_deployed_auth(database, registry, migrate=os.environ.get("STUDY_AUTH_IMPORT_LEGACY") == "1")
            auth = AuthService(database, idle=int(os.environ.get("STUDY_AUTH_IDLE_SECONDS", 7200)),
                               lifetime=int(os.environ.get("STUDY_AUTH_MAX_AGE_SECONDS", 43200)))
            prepare_runtime_workspaces(database, registry, auth.workspaces())
        clients = {} if auth else json.loads(os.environ.get("STUDY_WEB_CLIENTS", "{}"))
        password_hashes = {} if auth else json.loads(os.environ.get("STUDY_WEB_PASSWORDS", "{}"))
        adapter = DeepSeekResponses if args.provider == "deepseek" else OpenAIResponses
        provider = adapter(key, model, plan_timeout=args.plan_timeout, review_timeout=args.review_timeout) if key else None
        tls = None
        if args.tls_cert:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(args.tls_cert, args.tls_key)
        preauth_per_minute = int(os.environ.get("STUDY_WEB_PREAUTH_PER_MINUTE", 600 if hosted else 0))
        max_connections = int(os.environ.get("STUDY_WEB_MAX_CONNECTIONS", 96 if hosted else 0))
        http = make_server((args.host, args.port), args.root, clients, provider=provider, origins=origins,
                           call_limit=args.call_limit, token_limit=args.token_limit, prices=prices, tls_context=tls,
                           requests_per_minute=args.requests_per_minute,
                           preauth_per_minute=preauth_per_minute, max_connections=max_connections,
                           check_storage=os.environ.get("STUDY_WEB_CHECK_STORAGE") == "1",
                           private_ui=os.environ.get("STUDY_WEB_PRIVATE_UI") == "1",
                           password_hashes=password_hashes,
                           unlimited_workspaces=() if auth else os.environ.get("STUDY_WEB_UNLIMITED_WORKSPACES", "").split(),
                           auth=auth, development_auth=development)
    except (ValueError, OSError, sqlite3.Error, ToolError) as error:
        parser.error(str(error))
    def stop(_signum, _frame):
        raise KeyboardInterrupt

    if os.name != "nt":
        signal.signal(signal.SIGTERM, stop)
    with http:
        scheme = "https" if args.tls_cert else "http"
        print(f"Study Path HTTP on {scheme}://{args.host}:{http.server_port}", flush=True)
        print(f"version={SERVER_VERSION} storage_check={'passed' if os.environ.get('STUDY_WEB_CHECK_STORAGE') == '1' else 'disabled'}",
              flush=True)
        print(f"max_connections={max_connections} requests_per_workspace_per_minute={args.requests_per_minute} "
              f"preauth_requests_per_minute={preauth_per_minute}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
