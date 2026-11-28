"""Domain brief requirements and content checks."""

import re
from unicodedata import normalize


BRIEF_SECTIONS = (
    ("受众", ("受众", "写给谁", "适合谁")),
    ("术语", ("术语", "名词", "缩写")),
    ("判据", ("判据", "证据", "标准", "算学会")),
    ("周期", ("周期", "阶段", "时间表", "节奏", "安排")),
    ("投入", ("投入", "强度", "跑量", "预算", "剂量", "时长")),
    ("冲突", ("冲突", "裁决", "取舍")),
)


def unresolved_research_conflicts(rows):
    pending = {}
    for row in rows:
        question = row["question"].strip()
        if (row.get("decision") or "").strip():
            pending.pop(question, None)
        elif row.get("conflicts"):
            pending[question] = None
    return list(pending)


def _audience_key(value):
    return re.sub(r"[\s*_#`]", "", normalize("NFKC", value).casefold())


def brief_status(st, sid, audience=None):
    """Read the same stored brief for inspection and compilation."""
    note = st.note_get(sid, "brief", audience)
    if not note and audience:
        match = next((name for name in st.note_audiences(sid, "brief")
                      if _audience_key(name) == _audience_key(audience)), None)
        note = st.note_get(sid, "brief", match)
    body = (note or {}).get("body_md") or ""
    issues = [name for name, words in BRIEF_SECTIONS if not any(word in body for word in words)
              and not (name == "周期" and re.search(r"\d+\s*(?:周|个月|天)", body))]
    return note, issues


def brief_quality(body):
    """文字里查得出来的两条：占比表能不能合计 100、术语表是不是真的有词。"""
    warns = []
    rows, bad = 0, 0
    term_block = []
    in_terms = False
    for line in body.splitlines():
        heading = re.match(r"^\s*(?:#{1,6}\s*|\*\*)(.*?)(?:\*\*|[：:]|$)", line)
        if heading:
            in_terms = bool(re.search(r"术语|名词|缩写", heading.group(1)))
        elif in_terms and line.strip():
            term_block.append(line)
        nums = [float(number) for number in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[%％]", line)]
        if len(nums) >= 3 and ("|" in line or re.search(r"占比|分配|权重|比例", line)):
            rows += 1
            if abs(sum(nums) - 100) > 0.6:
                bad += 1
    if bad:
        warns.append("占比表有 %d/%d 行的百分比未合计 100。" % (bad, rows))
    if term_block:
        bullets = [line for line in term_block if re.match(r"^\s*(?:[-·*]|\d+[.、]|\|)", line)]
        if len(bullets) < 2:
            warns.append("术语段只有 %d 条：可补充另一个容易混淆的术语。" % len(bullets))
    return warns
