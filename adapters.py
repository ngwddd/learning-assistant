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
from datetime import datetime


class ManualAdapter:
    """Read session-owned observations imported from data/evidence.json."""

    name = "manual"
    kinds = ("score", "time", "demo", "recall")

    def read(self, store, sid, kind):
        result = {"source": self.name, "kind": kind, "available": False, "confidence": 0.0,
                  "payload": "没有本会话的已归属证据"}
        try:
            with (store.data_dir / "evidence.json").open("rb") as stream:
                items = json.loads(stream.read(1_000_001))
                if stream.tell() > 1_000_000:
                    return result
        except (OSError, ValueError, RecursionError):
            return result
        if not isinstance(items, list):
            return result
        active = store.path_active(sid)
        nodes = {node["code"] for node in (active or {}).get("spec", {}).get("nodes", [])}
        candidates = []
        for item in items:
            if not isinstance(item, dict) or item.get("session_id") != sid or item.get("kind") != kind:
                continue
            node = item.get("node_code")
            source = item.get("origin")
            if (not isinstance(node, str) or (node != "course" and node not in nodes)
                    or not isinstance(source, str) or not source.strip() or "payload" not in item):
                continue
            try:
                stamp = datetime.fromisoformat(item["observed_at"])
                if stamp.utcoffset() is None or stamp > datetime.now(stamp.tzinfo):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            confidence = item.get("confidence", 0.8)
            if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
                continue
            candidates.append((stamp, {**result, "available": True, "confidence": confidence,
                                       "payload": item["payload"], "node_code": node, "origin": source,
                                       "observed_at": item["observed_at"], "assurance": "self_report"}))
        return max(candidates, key=lambda row: row[0])[1] if candidates else result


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
