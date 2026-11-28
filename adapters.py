# -*- coding: utf-8 -*-
"""证据适配器：外部数据源的统一入口。

设计对应「证据写成 if 结构」：
    if 有适配器且可用 → 读，带 confidence
    elif 用户能贴      → 手动录入（ManualAdapter）
    else              → available: false，不算失败，也不影响路径成立

新增数据源时，实现 read 方法并加入 ADAPTERS。
"""

from __future__ import annotations

import json
from pathlib import Path


class ManualAdapter:
    """用户手动贴进来的证据：data/evidence.json。

    格式：[{"kind": "score", "payload": {...}, "confidence": 0.8}, ...]
    """

    name = "manual"
    kinds = ("score", "time", "demo", "recall")
    note = "把成绩/用时贴进 data/evidence.json 就能被读到"

    def _path(self, store):
        return Path(store.data_dir) / "evidence.json"

    def read(self, store, sid, kind):
        path = self._path(store)
        if not path.is_file():
            return {"source": "manual", "kind": kind, "available": False,
                    "confidence": 0.0, "payload": self.note}
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {"source": "manual", "kind": kind, "available": False,
                    "confidence": 0.0, "payload": "evidence.json 读不了：%s" % exc}
        for item in items:
            if item.get("kind") == kind:
                return {"source": "manual", "kind": kind, "available": True,
                        "confidence": float(item.get("confidence", 0.8)),
                        "payload": item.get("payload")}
        return {"source": "manual", "kind": kind, "available": False,
                "confidence": 0.0, "payload": "evidence.json 里没有 %s 这一类" % kind}


class CorosAdapter:
    """跑步数据占位：真接的时候在这里实现 read()，主流程不用改。"""

    name = "coros"
    kinds = ("training_load", "pace", "recovery")
    note = "未接入 COROS：需要在适配器里填凭据与字段映射"

    def read(self, store, sid, kind):
        return {"source": "coros", "kind": kind, "available": False,
                "confidence": 0.0, "payload": self.note}


ADAPTERS = [ManualAdapter(), CorosAdapter()]


def read_evidence(store, sid, kinds):
    """按 kinds 逐个找适配器；找不到就返回不可用，不抛错。"""
    items = []
    for kind in kinds:
        for adapter in ADAPTERS:
            if kind in adapter.kinds or kind == adapter.name:
                items.append(adapter.read(store, sid, kind))
                break
        else:
            items.append({"source": kind, "available": False, "confidence": 0.0,
                          "payload": "没有对应的适配器：%s" % kind})
    return items
