"""Three-track research from locally verified excerpts and explicitly requested public sources."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from xml.etree import ElementTree
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import build_opener, Request

from domain_constants import RESEARCH_DEPTH as DEPTH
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



_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"


def article_sources(topic, track, *, read_full):
    query = urlencode({"query": topic + SUFFIX[track] + " AND OPEN_ACCESS:Y",
                       "format": "json", "resultType": "core", "pageSize": 2})
    try:
        rows = json.loads(_get(_PMC + "search?" + query))["resultList"]["result"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    sources = []
    for row in rows:
        identifier = row.get("pmcid", "")
        if not re.fullmatch(r"PMC[0-9]+", identifier):
            continue
        page = VisibleText()
        page.feed(row.get("abstractText") or "")
        abstract = " ".join(page.text)[:550]
        item = {"title": str(row.get("title", identifier))[:240],
                "url": "https://europepmc.org/articles/" + identifier,
                "published": row.get("pubYear"), "status": "metadata_only"}
        if abstract:
            item.update(status="abstract_read", locator="Abstract", excerpt=abstract)
        if read_full:
            try:
                contents = _get(_PMC + identifier + "/fullTextXML")
                # No DTDs are needed to read the article's text and headings.
                if b"<!ENTITY" not in contents.upper():
                    root = ElementTree.fromstring(contents)
                    sections = []
                    for section in root.findall(".//body//sec"):
                        label = "".join(section.findtext("title") or "").strip()
                        paragraph = section.find("p")
                        if paragraph is not None and re.search(r"method|result|discussion|limitation|conclu", label, re.I):
                            sections.append(f"{label}: {' '.join(' '.join(paragraph.itertext()).split())[:245]}")
                    if sections:
                        item.update(status="direct_read", locator="Methods / Results / Discussion",
                                    excerpt=" ".join(sections[:3])[:750], source_sha256=sha256(contents).hexdigest())
            except (OSError, ValueError, ElementTree.ParseError):
                pass
        if item["status"] in {"abstract_read", "direct_read"}:
            item["checked_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sources.append(item)
    return sources


def comparison_tracks(result):
    return {track: [{key: row[key] for key in ("id", "title", "status", "locator", "excerpt") if key in row}
                    for row in entry["sources"] if row["status"] in ("direct_read", "abstract_read")]
            for track, entry in result["tracks"].items()}


def apply_comparison(result, comparison):
    allowed = {item["id"]: item for entry in result["tracks"].values() for item in entry["sources"]
               if item["status"] == "direct_read"}
    decisions = []
    for claim in comparison.get("findings", []):
        references = list(dict.fromkeys(claim["source_ids"]))
        if len(references) < 2 or not set(references) <= allowed.keys():
            continue
        if len({allowed[ident]["url"] for ident in references}) < 2:
            continue
        decisions.append({**claim, "source_ids": references, "assessment": "model_comparison"})
    result["comparison"] = decisions
    result["state"] = "conflict_review" if any(item["relation"] == "conflict" for item in decisions) else "provisional"

def accumulate(previous, current):
    """Merge current-path sources while keeping references stable for unchanged excerpts."""
    from hashlib import sha256
    if not previous or previous.get("historical") or current["depth"] == "R0":
        return current
    incoming = {}
    for track, values in current["tracks"].items():
        retained = {item.get("url", item["id"]): item for item in
                    previous.get("tracks", {}).get(track, {}).get("sources", [])}
        for item in values["sources"]:
            key = item.get("url", item["id"])
            old = retained.get(key)
            # A failed read of an earlier source supersedes its old excerpt.
            if old and all(old.get(name) == item.get(name) for name in ("locator", "excerpt", "status")):
                ident = old["id"]
            else:
                fingerprint = repr([key, item.get("status"), item.get("excerpt"), item.get("locator")])
                ident = track + "-" + sha256(fingerprint.encode()).hexdigest()[:12]
            incoming[item["id"]] = ident
            retained.pop(key, None)
            retained[key] = {**item, "id": ident}
        values["sources"] = list(retained.values())[-20:]
    sources = {item["id"] for track in current["tracks"].values() for item in track["sources"]
               if item["status"] == "direct_read"}
    comparisons = [*previous.get("comparison", []),
                   *({**entry, "source_ids": [incoming.get(key, key) for key in entry["source_ids"]]}
                     for entry in current.get("comparison", []))]
    current["comparison"] = [item for item in comparisons if set(item["source_ids"]) <= sources][-20:]
    if any(item["relation"] == "conflict" for item in current["comparison"]):
        current["state"] = "conflict_review"
    return current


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
        if depth in ("R2", "R3"):
            existing = {row["url"] for row in rows}
            rows.extend(row for row in article_sources(topic, track, read_full=depth == "R3")
                        if row["url"] not in existing)
        return track, {"question": TRACKS[track],
                       "sources": [{**item, "id": f"{track}-{index}"} for index, item in enumerate(rows, 1)]}

    with ThreadPoolExecutor(max_workers=3) as pool:
        tracks = dict(pool.map(check, TRACKS))
    return {"depth": depth, "state": "provisional", "tracks": tracks,
            "limitation": "直接读取仅确认出处可访问且找到定位。索引条目须阅读原文后才能用于结论。"}
