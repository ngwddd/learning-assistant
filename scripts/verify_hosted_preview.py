"""Check a deployed private Learning Assistant over verified HTTPS."""
import argparse
from base64 import b64encode
from getpass import getpass
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from hashlib import sha256
import json
import os
from time import perf_counter
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


def verify_accounts(origin, version, username=None, password=None):
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or origin != f"https://{parsed.netloc}":
        raise ValueError("Pass the exact HTTPS origin without credentials or a trailing slash")
    opener = build_opener(NoRedirect(), HTTPCookieProcessor(CookieJar()))

    def call(path, expected, data=None, csrf=""):
        headers = {"Origin": origin, "Content-Type": "application/json", "X-Study-Auth": "1", "X-CSRF-Token": csrf}
        began = perf_counter()
        try:
            reply = opener.open(Request(origin + path, json.dumps(data).encode() if data is not None else None, headers), timeout=30)
        except HTTPError as error:
            reply = error
        with reply:
            raw = reply.read(2 * 1024 * 1024 + 1)
            print(json.dumps({"path": path, "status": reply.code, "ms": round((perf_counter() - began) * 1000)}), flush=True)
            if reply.code != expected or len(raw) > 2 * 1024 * 1024:
                raise ValueError(f"{path}: unexpected status or response size")
            return raw, reply.headers

    for path in ("/healthz", "/readyz"):
        if json.loads(call(path, 200)[0]) != {"ok": True}:
            raise ValueError(f"{path}: unhealthy")
    page, headers = call("/", 200)
    if b'id="login-form"' not in page or "WWW-Authenticate" in headers:
        raise ValueError("The public entry is not the account login page")
    if call("/app", 303)[1].get("Location") != "/login":
        raise ValueError("Anonymous app access did not redirect to sign in")
    call("/v1/auth/session", 401)
    call("/v1/workspace/recent", 401, {})
    if username is None:
        print("PASS: public sign-in, protected workspace, and readiness")
        return
    raw, headers = call("/v1/auth/login", 200, {"username": username, "password": password})
    cookie = headers.get("Set-Cookie", "")
    if not cookie.startswith("__Host-study_session=") or not all(
            attribute in cookie for attribute in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/")):
        raise ValueError("Expected a secure, host-only session cookie")
    state = json.loads(raw)
    if state["must_change_password"]:
        call("/v1/auth/logout", 204, {}, state["csrf_token"])
        raise ValueError("The validation account must complete its password change first")
    try:
        if json.loads(call("/versionz", 200)[0]) != {"version": version}:
            raise ValueError("Deployed version does not match")
        app = call("/app", 200)[0]
        manifest = PageAssets()
        manifest.feed(app.decode("utf8"))
        if "/app.js" not in manifest.paths:
            raise ValueError("Application shell does not include its entry script")
        for asset in manifest.paths:
            body, headers = call(asset, 200)
            expected = {"text/css"} if asset.endswith(".css") else {"text/javascript", "application/javascript"}
            mime = headers.get("Content-Type", "").split(";", 1)[0].lower().strip()
            if not body.strip() or mime not in expected or body.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise ValueError(f"Unexpected application asset at {asset}")
        call("/v1/workspace/recent", 403, {})
        call("/v1/workspace/recent", 200, {}, state["csrf_token"])
    finally:
        call("/v1/auth/logout", 204, {}, state["csrf_token"])
    call("/v1/auth/session", 401)
    print("PASS: secure login, installed version, authenticated assets, CSRF and logout")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PageAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        attr = "src" if tag == "script" else "href" if tag == "link" and values.get("rel") == "stylesheet" else None
        if attr and values.get(attr):
            path = values[attr]
            if not path.startswith("/") or path.startswith("//") or not path.endswith((".css", ".js")):
                raise ValueError("Unexpected external or non-static asset")
            self.paths.append(path)


def verify(origin, version, workspace, token):
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or origin != f"https://{parsed.netloc}":
        raise ValueError("Pass the exact HTTPS origin without credentials or a trailing slash")
    opener = build_opener(NoRedirect())

    def get(path, want, auth=None):
        headers = {"Authorization": auth} if auth else {}
        started = perf_counter()
        try:
            response = opener.open(Request(origin + path, headers=headers), timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = response.read(2 * 1024 * 1024 + 1)
            ident = response.headers.get("X-Request-ID", "")
            print(json.dumps({"path": path, "status": response.status,
                              "ms": round((perf_counter() - started) * 1000),
                              "request_id": ident if ident.isascii() and ident.isalnum() else None,
                              "body_sha256": sha256(body).hexdigest()}), flush=True)
            if response.status != want or len(body) > 2 * 1024 * 1024:
                raise ValueError(f"{path}: expected HTTP {want} and bounded content")
            return body, response.headers

    for path in ("/healthz", "/readyz"):
        body, _ = get(path, 200)
        if json.loads(body) != {"ok": True}:
            raise ValueError(f"Unexpected health response at {path}")
    manifest = PageAssets()
    manifest.feed((Path(__file__).resolve().parents[1] / "learning_web/static/index.html").read_text(encoding="utf8"))
    assets = set(manifest.paths)
    for path in ("/", "/versionz", *assets):
        _, headers = get(path, 401)
        if not headers.get("WWW-Authenticate", "").startswith("Basic "):
            raise ValueError(f"Missing authentication challenge at {path}")

    basic = "Basic " + b64encode(f"{workspace}:{token}".encode()).decode()
    body, _ = get("/versionz", 200, basic)
    if json.loads(body) != {"version": version}:
        raise ValueError("Deployed version does not match the expected version")
    body, headers = get("/", 200, basic)
    published = PageAssets()
    published.feed(body.decode("utf8"))
    if headers.get_content_type() != "text/html" or set(published.paths) != assets:
        raise ValueError("Unexpected application HTML")
    for path in assets:
        body, headers = get(path, 200, basic)
        expected = ("text/css",) if path.endswith(".css") else ("text/javascript", "application/javascript")
        if not body or headers.get_content_type() not in expected:
            raise ValueError(f"Unexpected asset at {path}")
    print("PASS: HTTPS, private page, exact application version and all assets")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--version", required=True)
    parser.add_argument("--workspace")
    parser.add_argument("--username")
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--anonymous-only", action="store_true")
    args = parser.parse_args()
    token = os.environ.get("STUDY_PREVIEW_TOKEN")
    if args.legacy and (not token or not args.workspace):
        parser.error("Load STUDY_PREVIEW_TOKEN and pass --workspace for legacy mode")
    if not args.legacy and not args.anonymous_only and not args.username:
        parser.error("Pass --username or --anonymous-only")
    try:
        if args.legacy:
            verify(args.origin, args.version, args.workspace, token)
        else:
            password = None if args.anonymous_only else os.environ.get("STUDY_PREVIEW_PASSWORD") or getpass("Preview account password: ")
            verify_accounts(args.origin, args.version, None if args.anonymous_only else args.username, password)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Preview check failed: {error}\n")


if __name__ == "__main__":
    main()
