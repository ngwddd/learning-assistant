# -*- coding: utf-8 -*-
"""最小 JSON Schema 校验器（零依赖）。

只实现本产品用到的关键字子集：
type / required / properties / additionalProperties(bool) / items /
minItems / maxItems / minLength / maxLength / enum / const / pattern /
minimum / maximum / anyOf / oneOf / allOf

设计原则：**出错不猜、不自动修**。校验失败就原样退回，让模型重写。
"""

from __future__ import annotations

import math
import re

_TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


class SchemaError(Exception):
    """校验失败，errors 里是 [(path, message), ...]。"""

    def __init__(self, errors):
        self.errors = errors
        msg = "；".join("%s %s" % (p, m) for p, m in errors[:6])
        if len(errors) > 6:
            msg += " …共 %d 处" % len(errors)
        super().__init__(msg)


def _is_type(value, name):
    if name == "boolean":
        return isinstance(value, bool)
    if name in ("number", "integer"):
        if isinstance(value, bool):
            return False
        if name == "integer":
            return isinstance(value, int)
        return isinstance(value, int) or isinstance(value, float) and math.isfinite(value)
    expected = _TYPE_MAP.get(name)
    if expected is None:
        return True  # 未知类型名不阻塞
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    return isinstance(value, expected)


def validate(obj, schema, path="$"):
    """返回错误列表 [(json_path, message), ...]，空列表表示通过。"""
    errors = []

    if "type" in schema:
        types = schema["type"]
        if isinstance(types, str):
            types = [types]
        if not any(_is_type(obj, t) for t in types):
            return [(path, "类型应为 %s，实际是 %s" % ("/".join(types), type(obj).__name__))]

    if "const" in schema and obj != schema["const"]:
        errors.append((path, "必须等于 %r" % (schema["const"],)))
    if "enum" in schema and obj not in schema["enum"]:
        errors.append((path, "必须是 %s 之一" % (schema["enum"],)))

    if isinstance(obj, str):
        if "minLength" in schema and len(obj) < schema["minLength"]:
            errors.append((path, "长度至少 %d" % schema["minLength"]))
        if "maxLength" in schema and len(obj) > schema["maxLength"]:
            errors.append((path, "长度至多 %d" % schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            errors.append((path, "不符合格式 %s" % schema["pattern"]))

    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errors.append((path, "不得小于 %s" % schema["minimum"]))
        if "maximum" in schema and obj > schema["maximum"]:
            errors.append((path, "不得大于 %s" % schema["maximum"]))

    if isinstance(obj, dict):
        for key in schema.get("required", []):
            if key not in obj:
                errors.append((path, "缺少必填字段 %r" % key))
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = [k for k in obj if k not in props]
            if extra:
                errors.append((path, "不接受额外字段 %s" % sorted(extra)))
        for key, sub in props.items():
            if key in obj:
                errors.extend(validate(obj[key], sub, "%s.%s" % (path, key)))
        ap = schema.get("additionalProperties")
        if isinstance(ap, dict):
            for key, val in obj.items():
                if key not in props:
                    errors.extend(validate(val, ap, "%s.%s" % (path, key)))

    if isinstance(obj, list):
        if "minItems" in schema and len(obj) < schema["minItems"]:
            errors.append((path, "至少 %d 项" % schema["minItems"]))
        if "maxItems" in schema and len(obj) > schema["maxItems"]:
            errors.append((path, "最多 %d 项" % schema["maxItems"]))
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for i, item in enumerate(obj):
                errors.extend(validate(item, item_schema, "%s[%d]" % (path, i)))

    for key in ("allOf", "anyOf", "oneOf"):
        if key not in schema:
            continue
        branches = schema[key]
        results = [validate(obj, b, path) for b in branches]
        ok = [not r for r in results]
        if key == "allOf":
            for r in results:
                errors.extend(r)
        elif key == "anyOf" and not any(ok):
            errors.append((path, "anyOf 全部不满足"))
        elif key == "oneOf" and sum(ok) != 1:
            errors.append((path, "oneOf 必须恰好满足一个分支"))

    return errors


def check(obj, schema):
    """通过就返回 None，失败抛 SchemaError。"""
    errs = validate(obj, schema)
    if errs:
        raise SchemaError(errs)
    return None
