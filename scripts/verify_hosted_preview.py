"""Check a deployed private Learning Assistant over verified HTTPS."""
import argparse
from base64 import b64encode
from html.parser import HTMLParser
from pathlib import Path
from hashlib import sha256
import json
import os
from time import perf_counter
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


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
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    token = os.environ.get("STUDY_PREVIEW_TOKEN")
    if not token:
        parser.error("Load STUDY_PREVIEW_TOKEN from a private environment")
    try:
        verify(args.origin, args.version, args.workspace, token)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Preview check failed: {error}\n")


if __name__ == "__main__":
    main()
