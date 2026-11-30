"""Learning workflow facade and model-facing hint quality check."""

import re

from coaching.progress import LearningProgress
from coaching.practice import DailyPractice
from coaching.feedback import PracticeFeedback
from coaching.assessment import BandAssessment
from coaching.reports import LearningReports


def _tokens(text):
    """粗粒度取词：中文按 2 字滑窗，英文按单词。用来判断「有没有新东西」。"""
    text = text or ""
    words = set(w.lower() for w in re.findall(r"[A-Za-z]{3,}", text))
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", text)
    grams = {cjk[i:i + 2] for i in range(len(cjk) - 1)}
    return words | grams

def hint_ladder_issue(hints):
    """每一级必须比前面多给一点新东西，否则就是「同一句话换个说法」。"""
    hs = [h for h in (hints or []) if (h or "").strip()]
    if len(hs) < 2:
        return ""
    seen = _tokens(hs[0])
    for i, h in enumerate(hs[1:], start=2):
        now = _tokens(h)
        # 任一边取不出词（纯符号提示）就跳过：宁可漏报，不冤枉人
        if not now or not seen:
            seen |= now
            continue
        if now <= seen:
            return "H%d 和前面的提示没有新信息（同一句话说两遍），" \
                   "学习者花了次数却学不到下一步" % i
        seen |= now
    return ""


class Coach(LearningProgress, DailyPractice, PracticeFeedback, BandAssessment, LearningReports):
    def __init__(self, store):
        self.st = store
