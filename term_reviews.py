"""Spaced term-card recall, separate from exercises and mastery."""

from datetime import date, timedelta

from storage.common import transaction
from errors import ToolError
import learning_clock
from lessons import lesson_inventory, lesson_view


REVIEW_GAPS = (1, 2, 4)


def due_term_reviews(st, active, lessons, today):
    if not active:
        return []
    completed, history = {}, {}
    for kind, body, day in st.lesson_events(active["session_id"], active["id"]):
        code = body["node_code"]
        if kind == "lesson_completed":
            completed.setdefault(code, date.fromisoformat(day[:10]))
        else:
            for term in body["terms"]:
                history.setdefault((code, term), []).append(date.fromisoformat(body["date"]))

    due = []
    for code, read_day in completed.items():
        lesson = lesson_view(active["spec"], code, lessons.get(code))
        if not lesson:
            continue
        cards = []
        for card in lesson.get("cards", []):
            dates = history.get((code, card["term"]), [])
            if len(dates) >= len(REVIEW_GAPS):
                continue
            due_day = (dates[-1] if dates else read_day) + timedelta(days=REVIEW_GAPS[len(dates)])
            if due_day <= today:
                cards.append({**card, "due_date": due_day.isoformat(), "review_number": len(dates) + 1})
        if cards:
            due.append({"node_code": code, "title": lesson["title"], "cards": cards})
    return due


def confirm_term_reviews(st, active, code, requested):
    sid, path_id = active["session_id"], active["id"]
    today = learning_clock.current().date()
    with transaction(st.main, immediate=True):
        current = st.path_active(sid)
        if not current or current["id"] != path_id:
            raise ToolError("E_CONFLICT", "路径已变，请重新读取今日复习")
        lessons, _ = lesson_inventory(st, current)
        due = due_term_reviews(st, current, lessons, today)
        cards = next((item["cards"] for item in due if item["node_code"] == code), [])
        wanted = set(requested)
        terms = [card["term"] for card in cards if card["term"] in wanted]
        if terms:
            st.record_term_reviews(sid, path_id, code, terms, today.isoformat())
        reviewed = set(terms)
        return {"reviewed_terms": terms, "terms_not_due": [term for term in dict.fromkeys(requested)
                                                            if term not in reviewed]}
