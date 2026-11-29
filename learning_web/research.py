"""Three-track research from locally verified excerpts and explicitly requested public sources."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import build_opener, Request

from .provider import _NoRedirect

TRACKS = {
    "content": "核对定义、适用范围和针对目标的事实",
    "method": "比较练习方法、有效条件及适用人群",
    "assessment": "寻找独立验收、反例、边界测试或记录口径",
}
LIBRARY = {
    "mathematics": {
        "content": ("OpenStax", "https://openstax.org/books/calculus-volume-2/pages/5-1-sequences", "Sequences"),
        "assessment": ("OpenStax", "https://openstax.org/books/calculus-volume-2/pages/5-1-sequences", "Convergence"),
    },
    "programming": {
        "content": ("Python 官方文档", "https://docs.python.org/3/tutorial/datastructures.html", "Data Structures"),
        "assessment": ("Python 官方文档", "https://docs.python.org/3/library/unittest.html", "test case"),
    },
    "running": {
        "content": ("CDC", "https://www.cdc.gov/physical-activity-basics/guidelines/adults.html", "Recommendations for adults"),
        "assessment": ("CDC", "https://www.cdc.gov/physical-activity-basics/measuring/relative-intensity.html", "Intensity"),
    },
}
METHOD = ("Dunlosky 等", "https://journals.sagepub.com/doi/10.1177/1529100612453266", "practice testing")
DEPTH = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
SUFFIX = {"content": "", "method": " learning methods", "assessment": " assessment criteria"}


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript"}:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.text.append(data.strip())


def _get(url):
    with build_opener(_NoRedirect()).open(Request(url, headers={"User-Agent": "LearningAssistant/0.09"}), timeout=4) as response:
        data = response.read(600_001)
        if len(data) > 600_000:
            raise ValueError("response too large")
        return data


def read_reference(reference):
    title, url, locator = reference
    result = {"title": title, "url": url, "locator": locator, "status": "unavailable"}
    try:
        page = VisibleText()
        data = _get(url)
        page.feed(data.decode("utf-8", errors="replace"))
        visible = " ".join(page.text)
        at = visible.casefold().find(locator.casefold())
        if at >= 0:
            result.update(status="direct_read", checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          source_sha256=sha256(data).hexdigest(), excerpt=visible[at:at + 220])
    except (OSError, URLError, ValueError):
        pass
    return result


def search_metadata(topic, track, limit):
    query = urlencode({"query.bibliographic": topic + SUFFIX[track], "rows": limit, "select": "DOI,title,publisher,published"})
    try:
        items = json.loads(_get("https://api.crossref.org/works?" + query))["message"]["items"]
    except (OSError, URLError, ValueError, KeyError, TypeError):
        return []
    rows = []
    for entry in items:
        doi = entry.get("DOI", "")
        if not re.fullmatch(r"10\.\d{4,9}/[^\s]+", doi) or not entry.get("title"):
            continue
        rows.append({"title": str(entry["title"][0])[:240], "url": "https://doi.org/" + quote(doi, safe="/"),
                     "publisher": str(entry.get("publisher", ""))[:120], "status": "metadata_only",
                     "published": entry.get("published", {}).get("date-parts", [[]])[0]})
    return rows


def research(topic, domain, depth):
    """A fixed adapter receives only an explicitly entered public topic. Results are never model-attested."""
    if depth == "R0":
        return {"depth": depth, "state": "provisional", "tracks": {
            track: {"question": question, "sources": []} for track, question in TRACKS.items()}}
    catalog = {**LIBRARY.get(domain, {}), "method": METHOD}

    def check(track):
        rows = []
        reference = catalog.get(track)
        if reference:
            rows.append(read_reference(reference))
        if depth != "R1" or not reference or rows[0]["status"] != "direct_read":
            rows.extend(search_metadata(topic, track, DEPTH[depth]))
        return track, {"question": TRACKS[track], "sources": rows}

    with ThreadPoolExecutor(max_workers=3) as pool:
        tracks = dict(pool.map(check, TRACKS))
    return {"depth": depth, "state": "provisional", "tracks": tracks,
            "limitation": "直接读取仅确认出处可访问且找到定位。索引条目须阅读原文后才能用于结论。"}
