"""Same-origin cookie and request handling for the account endpoints."""

from hmac import compare_digest
from http.cookies import CookieError, SimpleCookie
import json
import sqlite3

from errors import ToolError
from .auth_service import AuthError, password_minimum
from . import account_profile


AUTH_FIELDS = {
    "/v1/auth/login": {"username", "password"},
    "/v1/auth/activate": {"username", "activation_code", "new_password"},
    "/v1/auth/logout": set(),
    "/v1/auth/logout-all": {"current_password"},
    "/v1/auth/password/change": {"current_password", "new_password"},
}
PUBLIC_ASSETS = {"/login.css", "/login.js", "/app.css", "/account-ui.js", "/browser-storage.js"}
PUBLIC_PAGES = {"/", "/login"}


class AccountHTTP:
    def __init__(self, service, origins, *, development=False, registry=None):
        self.service, self.origins, self.development = service, frozenset(origins), development
        self.cookie_name = "study_dev_session" if development else "__Host-study_session"
        self.registry = registry

    def origin(self, handler):
        origin = handler.headers.get("Origin")
        return origin in self.origins or self.development and origin in {
            f"http://127.0.0.1:{handler.server.server_port}", f"http://localhost:{handler.server.server_port}"}

    def mixed_identity(self, handler):
        # A browser may still send cached Basic credentials from the previous deployment.
        # They have no authority in account mode. Explicit Bearer is rejected.
        header = handler.headers.get("Authorization", "")
        return bool(header and header.partition(" ")[0].lower() != "basic")

    def cookie(self, value, revoke=False):
        secure = "" if self.development else "; Secure"
        expires = "; Max-Age=0" if revoke else ""
        return f"{self.cookie_name}={value}; Path=/; HttpOnly; SameSite=Lax{secure}{expires}"

    def session(self, handler, *, touch=True):
        cookies = SimpleCookie()
        try:
            cookies.load(handler.headers.get("Cookie", ""))
        except CookieError:
            return None
        item = cookies.get(self.cookie_name)
        return self.service.load(item.value if item else "", touch=touch)

    def csrf(self, handler, session):
        supplied = handler.headers.get("X-CSRF-Token", "")
        return self.origin(handler) and supplied.isascii() and compare_digest(session.csrf, supplied)

    def post(self, handler, path):
        if not self.origin(handler) or handler.headers.get("X-Study-Auth") != "1":
            return handler._reject_post(403, "E_CSRF")
        if self.mixed_identity(handler):
            return handler._reject_post(403, "E_AUTH_CONTEXT")
        if handler.headers.get_content_type() != "application/json":
            return handler._reject_post(415, "E_SCHEMA")
        try:
            size = int(handler.headers.get("Content-Length", 0))
            if not 2 <= size <= 4096 or handler.headers.get("Transfer-Encoding"):
                return handler._reject_post(413, "E_SIZE")
            args = json.loads(handler.rfile.read(size).decode("utf-8"))
            fields = AUTH_FIELDS.get(path) if path in AUTH_FIELDS else account_profile.WRITE_FIELDS[path]
            if (not isinstance(args, dict) or args.keys() != fields or
                    not all(isinstance(v, str) or path == "/v1/profile/update" and k == "revision"
                            for k, v in args.items())):
                return handler._response(400, {"code": "E_SCHEMA"})
            agent = handler.headers.get("User-Agent", "")[:512]
            device = next((label for token, label in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                          ("Windows", "Windows"), ("Macintosh", "macOS"), ("Linux", "Linux")) if token in agent), None)
            if path == "/v1/auth/login":
                token, session = self.service.login(args["username"], args["password"], device=device)
            elif path == "/v1/auth/activate":
                token, session = self.service.activate(args["username"], args["activation_code"], args["new_password"], device=device)
            else:
                session = self.session(handler, touch=False)
                if session is None:
                    if path == "/v1/auth/logout":
                        return handler._response(204, cookie=self.cookie("", revoke=True))
                    return handler._response(401, {"code": "E_AUTH"})
                if not self.csrf(handler, session):
                    return handler._response(403, {"code": "E_CSRF"})
                if path in account_profile.WRITE_FIELDS:
                    if session.user["must_change_password"]:
                        return handler._response(403, {"code": "E_PASSWORD_CHANGE_REQUIRED"})
                    value = account_profile.write(self.service, session, path, args, registry=self.registry)
                    cookie = self.cookie("", revoke=True) if value.get("revoked_current") else None
                    return handler._response(200, value, cookie=cookie)
                if path == "/v1/auth/logout":
                    self.service.logout(session)
                    return handler._response(204, cookie=self.cookie("", revoke=True))
                changed = self.service.change(session, args["current_password"], args.get("new_password"), device=device)
                if changed is None:
                    return handler._response(204, cookie=self.cookie("", revoke=True))
                token, session = changed
            return handler._response(200, session.public(), cookie=self.cookie(token))
        except AuthError as error:
            retry = {"retry_after_s": error.retry} if error.retry else {}
            return handler._response(error.status, {"code": error.code, **retry})
        except ToolError:
            return handler._response(503, {"code": "E_BUSY", "retry_after_s": 2})
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return handler._response(400, {"code": "E_SCHEMA"})
        except ValueError:
            if path in account_profile.WRITE_FIELDS:
                return handler._response(400, {"code": "E_SCHEMA"})
            return handler._response(400, {"code": "E_PASSWORD_POLICY", "minimum_length": password_minimum()})
        except (sqlite3.Error, OSError):
            return handler._response(503, {"code": "E_BUSY", "retry_after_s": 2})
