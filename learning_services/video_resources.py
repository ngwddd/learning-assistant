"""Curated external video lessons; only metadata pages are requested, never media."""
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
from importlib.resources import files
import json
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import URLError
from http.client import HTTPException

from errors import ToolError
from learning_clock import parse_iso
from project_version import SERVER_VERSION

HOSTS = {"ocw.mit.edu", "learningenglish.voanews.com"}


@lru_cache(maxsize=1)
def catalog():
    return {r["id"]: r for r in json.loads(files("learning_services").joinpath("video_catalog.json").read_text(encoding="utf8"))}


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = []
        self.in_title = False
        self.player = False

    def handle_starttag(self, tag, attrs):
        attrs = {key: value or '' for key, value in attrs}
        if tag == "title":
            self.in_title = True
        if tag == "video" or tag == "video-js" or (tag == "meta" and "video" in attrs.get("property", "")):
            self.player = True
        if tag == "iframe" and any(k in attrs.get("src", "") for k in ("youtube", "player", "video")):
            self.player = True
        if "video-js" in attrs.get("class", "").split() or "data-video-player" in attrs:
            self.player = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def inspect_resource(resource_id):
    entry = catalog().get(resource_id)
    if not entry:
        raise ToolError("E_NOTFOUND", "资源 ID 不存在")
    url = urlsplit(entry["url"])
    if url.scheme != "https" or url.netloc not in HOSTS:
        raise ValueError("Unapproved catalog origin")
    result = {"verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "level": "unavailable"}
    try:
        req = Request(entry["url"], headers={"User-Agent": f"LearningAssistant/{SERVER_VERSION} (educational link verification)"})
        with build_opener(NoRedirect()).open(req, timeout=6) as response:
            if response.headers.get_content_type() != "text/html":
                return result
            html = response.read(1024 * 1024 + 1)
        if len(html) > 1024 * 1024:
            return result
        parser = Metadata()
        parser.feed(html.decode("utf8", errors="replace"))
        title = " ".join("".join(parser.title).split())
        if entry["title_match"].casefold() in title.casefold() and parser.player:
            result.update(level="link_verified", title=title)
            segment = entry.get("segment")
            if segment:
                # Empty means this recheck did not verify the pinned source.
                result["content_verified_at"] = None
                source = urlsplit(segment["source"])
                if source.scheme == "https" and source.netloc in HOSTS and source.path.endswith(".vtt"):
                    with build_opener(NoRedirect()).open(segment["source"], timeout=6) as response:
                        payload = response.read(1024 * 1024 + 1)
                    if (len(payload) <= 1024 * 1024 and payload.startswith(b"WEBVTT") and
                            sha256(payload).hexdigest() == segment["sha256"]):
                        result["content_verified_at"] = result["verified_at"]
    except (OSError, URLError, HTTPException):
        pass
    return result


def current(record, field="verified_at", max_days=7):
    stamp = record.get(field)
    if not stamp:
        return False
    try:
        parsed = parse_iso(stamp)
    except ValueError:
        return False
    if parsed.utcoffset() is None:
        return False
    age = datetime.now(timezone.utc) - parsed
    return timedelta(0) <= age < timedelta(days=max_days)


def public_entry(entry, check):
    available = current(check) and check.get("level") == "link_verified"
    content = (available and entry.get("segment") and
               current(check if "content_verified_at" in check else entry["check"], "content_verified_at", 30))
    return {"content_level": "content_verified" if content else "link_only",
            "playback_status": "unverified", "id": entry["id"], "objective": entry["objective"], "subject": entry["subject"],
            "publisher": entry["publisher"], "language": entry["language"],
            "title": check.get("title", entry["title_match"]).split(" | ")[0],
            "verified_at": check.get("verified_at"), "level": check.get("level") if current(check) else "expired",
            "segment": entry.get("segment") if content else None,
            "recall_prompt": entry["recall_prompt"], "url": entry["url"] if available else None, "duration": None, "embeddable": False}


def matches(entry, node):
    text = " ".join(str(node.get(k, "")) for k in ("name", "desc")).casefold()
    labels = {"复合求导": ("链式法则", "复合函数的导数", "复合函数导数", "chain rule")}
    if any(label in text for label in (entry["objective"].casefold(), *labels.get(entry["objective"], ()))):
        return True
    return re.search(r"\b" + re.escape(entry["keywords"]) + r"s?\b", text) is not None
