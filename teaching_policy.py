"""Teaching content and terminology rules shared across plans and lesson edits."""

import re
from unicodedata import normalize

from errors import ToolError
from learning_policy import has_evidence
from plan_contracts import MAX_NEW_TERMS


TERM_PACING_FIELDS = {"new_terms", "cards", "max_new_terms"}

FLAT_TURN_GUIDANCE = ("在水平路面转弯且无侧滑的简化模型中，法向支持力竖直，向心力由轮胎与路面的静摩擦提供。"
                      "车辆内倾用于平衡力矩。只有路面倾斜时，法向力才可以有水平分量。")


def flat_turn_topic(question):
    return bool(re.search(r"骑车转弯内倾与向心力|(?:骑车|自行车).{0,32}(?:平路|水平路面).{0,32}转弯", question))


def corrected_inquiry(question, original):
    if not flat_turn_topic(question) and not flat_turn_topic(original):
        return None
    # Only a direct affirmative legacy claim is eligible for this narrow erratum.
    claims = re.split(r"[。！？；\n]", original)
    wrong = r"(?:法向(?:力)?|支持力)\s*(?:可(?:以)?分解为|具?有|提供|产生)\s*(?:水平分量|向心力)"
    if not any(re.search(wrong, claim) and not re.search(r"倾斜|倾角|斜坡|斜面|误区|错误说法", claim)
               for claim in claims):
        return None
    return ("# 平路转弯 · 更正讲解\n" + FLAT_TURN_GUIDANCE + "\n\n"
            "原讲解保存在历史记录；这里显示修订后的说明。\n<<EN>>\n"
            "# Correction for turning on a level road\n"
            "On a level road without slipping, the normal force is vertical. Static friction supplies the lateral "
            "centripetal force, and the cyclist leans to balance torques. A banked road can give the normal force "
            "a horizontal component. The original explanation remains in the historical record.")


def apply_inquiry_erratum(question, answer, metadata):
    correction = corrected_inquiry(question, answer)
    if correction and metadata is not None and "inquiry_practice" in metadata:
        metadata["inquiry_practice"] = {
            "prompt_zh": "在水平路面转弯而不侧滑时，哪一个力指向圆心？",
            "prompt_en": "In a steady turn on level ground, which force points toward the center?",
            "solution_zh": FLAT_TURN_GUIDANCE,
            "solution_en": "The tire-road static friction provides the inward force; the normal force is vertical."}
    return correction


def term_key(text):
    return "".join(normalize("NFKC", text).casefold().split())


def _lesson_content(lesson):
    return [term_key(text) for text in (lesson["explanation"], lesson["example"]["walkthrough"])]


def _has_term(content, term):
    if re.fullmatch(r"[0-9].*", term):
        return any(re.search(r"(?<![0-9.])" + re.escape(term) + r"(?![0-9.])", text) for text in content)
    return any(term in text for text in content)


def validate_taught_content(label, text, terms, allowed, lessons, node_names=None):
    """Check declared terms and detect quantified targets taught only in later lessons."""
    all_content = {code: _lesson_content(item) for code, item in lessons.items()}
    available = [text for code in allowed for text in all_content.get(code, ())]
    if terms and not available:
        raise ToolError("E_NOGATE", "%s 引用的能力点尚无讲解" % label)
    missing = [term for term in terms if not _has_term(available, term_key(term))]
    if missing:
        raise ToolError("E_NOGATE", "%s 所需术语「%s」未在指定讲解中出现" % (label, "、".join(missing)))
    normalized_text = term_key(text)
    # Reuse teaching-side terms even if an exercise's own terms are absent.
    outside = {}
    for code, lesson in lessons.items():
        if code in allowed:
            continue
        labels = list(lesson.get("terms", []))
        name = (node_names or {}).get(code, "")
        if len(term_key(name)) >= 2 and _has_term(all_content[code], term_key(name)):
            labels.append(name)
        for term in labels:
            key = term_key(term)
            if _has_term([normalized_text], key) and not _has_term(available, key):
                outside.setdefault(term, []).append(code)
    if outside:
        detail = "、".join("%s（%s）" % (term, "、".join(codes)) for term, codes in outside.items())
        raise ToolError("E_NOGATE", "%s 涉及范围外的已登记术语：%s" % (label, detail))
    quantities = re.findall(r"(?<![0-9.])(?:\d+(?:\.\d+)?(?:mm|cm|km|ms|秒|分钟|%|毫米|厘米|公里)|(?:1\d{3}|20\d{2})年)",
                            term_key(text))
    for term in dict.fromkeys(quantities):
        if _has_term(available, term):
            continue
        later = [code for code, content in all_content.items() if code not in allowed and _has_term(content, term)]
        if later:
            raise ToolError("E_NOGATE", "%s 要求的「%s」只在范围外的讲解 %s 出现"
                            % (label, term, "、".join(later)))


def validate_alignment_nodes(label, terms, nodes, lessons):
    """Each cited lesson needs to contribute to the declared criterion."""
    unrelated = [code for code in sorted(nodes)
                 if code not in lessons or not any(
                     _has_term(_lesson_content(lessons[code]), term_key(term)) for term in terms)]
    if unrelated:
        raise ToolError("E_NOGATE", "%s 引用的讲解未贡献任何判据术语：%s"
                        % (label, "、".join(unrelated)))


def lesson_prerequisites(nodes, code):
    by_code = {node["code"]: node.get("requires", []) for node in nodes}
    seen, pending = set(), [code]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(by_code.get(current, ()))
    return seen


def validate_lesson_text(lesson):
    if (not has_evidence(lesson["explanation"], minimum=8)
            or not has_evidence(lesson["example"]["prompt"])
            or not has_evidence(lesson["example"]["walkthrough"])):
        raise ToolError("E_SCHEMA", "讲解和已解示例应给出实际概念、例题与解法")
    content = _lesson_content(lesson)
    for term in lesson.get("terms", []):
        if not _has_term(content, term_key(term)):
            raise ToolError("E_SCHEMA", "教学术语「%s」没有出现在讲解或已解示例中" % term)



def validate_term_pacing(nodes, lessons):
    """Check term introductions against lessons that precede them in the dependency graph."""
    spellings = {term_key(term): term_key(term) for lesson in lessons.values()
                 for term in lesson.get("terms", [])}
    for code, lesson in lessons.items():
        if not lesson.keys() & TERM_PACING_FIELDS:
            continue
        if not {"terms", "new_terms", "cards"} <= lesson.keys():
            raise ToolError("E_SCHEMA", "%s 的术语课须同时填写 terms、new_terms 和 cards" % code)
        declared = _unique_terms(code, "terms", lesson["terms"])
        new = _unique_terms(code, "new_terms", lesson["new_terms"])
        limit = lesson.get("max_new_terms", MAX_NEW_TERMS)
        if len(new) > limit:
            raise ToolError("E_SCHEMA", "%s 声明了 %d 个新术语，本课最多 %d 个。请把多出的词拆到下一课。"
                            % (code, len(new), limit))
        _require_listed_terms(code, new, declared, "new_terms 的词也要列入 terms")
        predecessors = lesson_prerequisites(nodes, code) - {code}
        taught = {term_key(term) for prior in predecessors for term in lessons.get(prior, {}).get("terms", [])}
        familiar = {key: term for key, term in declared.items() if key not in new}
        _require_listed_terms(code, familiar, taught,
                              "这些词既不是本课新词，也没有在前置讲解中登记")
        cards = lesson["cards"]
        card_terms = _unique_terms(code, "cards", [card["term"] for card in cards])
        _require_listed_terms(code, new, card_terms, "新词缺少术语卡")
        _require_listed_terms(code, card_terms, new, "术语卡只能对应本课新词")
        for card in cards:
            term, description = card["term"], card["oneline"]
            if alias := card.get("alias"):
                key, canonical = term_key(alias), term_key(term)
                if spellings.setdefault(key, canonical) != canonical:
                    raise ToolError("E_SCHEMA", "%s 的术语卡「%s」别名「%s」与其他术语重名"
                                    % (code, term, alias))
            if _repeats_term(description, term):
                raise ToolError("E_SCHEMA", "%s 的术语卡「%s」需要用白话解释，oneline 请避免复述术语本身。"
                                % (code, term))


def _unique_terms(code, field, entries):
    terms = {}
    for term in entries:
        key = term_key(term)
        if key in terms:
            raise ToolError("E_SCHEMA", "%s 的 %s 重复填写了「%s」" % (code, field, term))
        terms[key] = term
    return terms


def _require_listed_terms(code, terms, allowed, reason):
    missing = [term for key, term in terms.items() if key not in allowed]
    if missing:
        raise ToolError("E_SCHEMA", "%s %s：" % (code, reason) + "、".join(missing))


def _repeats_term(description, term):
    spelling = normalize("NFKC", term).strip().casefold()
    sentence = normalize("NFKC", description).casefold()
    if re.fullmatch(r"[一-鿿]", spelling):
        return sentence.strip() == spelling or bool(re.match(
            r"^\s*" + re.escape(spelling) + r"\s*(?:就是|是指|指的是)\s*" + re.escape(spelling)
            + r"(?![一-鿿])", sentence))
    if spelling and spelling.isascii() and spelling[0].isalnum() and spelling[-1].isalnum():
        words = r"\s+".join(re.escape(word) for word in spelling.split())
        return bool(re.search(r"(?<![a-z0-9])" + words + r"(?![a-z0-9])", sentence))
    return term_key(term) in term_key(description)
