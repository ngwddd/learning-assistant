#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""MCP stdio transport and service lifecycle."""

import argparse
from project_version import SERVER_VERSION
from contextlib import closing
from math import isfinite
import json
import sys
from pathlib import Path

import mcp_tools
import tools_registry
from checks import _check_measure
from domain_constants import TASK_KINDS
from errors import ToolError
from schema_catalog import load_schemas
from store import Store
from learning_contracts.validation import check_arguments, input_schema
from validate import SchemaError, validate

# Preserve the historical direct-import API used by scripts and tests.
from mcp_tools import _public_task


def __getattr__(name):
    if name.startswith("t_"):
        return getattr(mcp_tools, name)
    raise AttributeError(name)


ROOT = Path(__file__).resolve().parent
SERVER_NAME = "study-path-engine"

MAX_MESSAGE_BYTES = 1_048_576
MAX_NESTING = 64
PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", PROTOCOL_VERSION)

for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")


TOOLS = tools_registry.specs({"TASK_KINDS": TASK_KINDS})

TOOL_MAP = {}
for _name, _desc, _fn, _props, _required in TOOLS:
    TOOL_MAP[_name] = {
        "name": _name,
        "description": _desc,
        "inputSchema": input_schema(_props, _required, allow_extensions=True),
        "fn": getattr(mcp_tools, _fn) if isinstance(_fn, str) else _fn,
    }


def tool_listing():
    return [{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
            for t in TOOL_MAP.values()]


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def rpc_error(msg_id, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def call_tool(st, name, arguments):
    spec = TOOL_MAP.get(name)
    if not spec:
        return True, {"ok": False, "code": "E_NOTFOUND", "message": "没有这个工具：%s" % name}
    try:
        if arguments is None:
            arguments = {}
        check_arguments(arguments, spec["inputSchema"])
        with st.operation():
            from storage.exam_records import guard
            guard(st.main, name == 'learning_state')
            data = spec["fn"](st, arguments)
        return False, data
    except ToolError as exc:
        return True, {"ok": False, "code": exc.code, "message": exc.message}
    except SchemaError as exc:
        return True, {"ok": False, "code": "E_SCHEMA", "message": str(exc),
                      "issues": [{"path": path, "message": message} for path, message in exc.errors]}
    except Exception as exc:
        print("[%s] %s: %s" % (SERVER_NAME, name, type(exc).__name__), file=sys.stderr)
        return True, {"ok": False, "code": "E_INTERNAL", "message": "工具执行失败，请查看服务端日志"}


def handle(st, msg):
    if not isinstance(msg, dict):
        return rpc_error(None, -32600, "请求必须是 JSON 对象")
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params", {})
    if msg.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return rpc_error(msg_id, -32600, "不是有效的 JSON-RPC 2.0 请求")

    if msg_id is None:      # 通知，不回包
        return None

    if not isinstance(params, dict):
        return rpc_error(msg_id, -32602, "params 必须是 JSON 对象")

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tool_listing()}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return rpc_error(msg_id, -32602, "name 必须是工具名")
        is_error, data = call_tool(st, name, params.get("arguments"))
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}],
            "structuredContent": data, "isError": is_error,
        }}
    return rpc_error(msg_id, -32601, "不支持的方法：%s" % method)


def _reject_constant(_value):
    raise ValueError("JSON 数值必须有限")


def _finite_float(text):
    value = float(text)
    if not isfinite(value):
        _reject_constant(text)
    return value


def _parse_message(line):
    message = json.loads(line.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float)
    stack = [(message, 0)]
    while stack:
        value, depth = stack.pop()
        if depth > MAX_NESTING:
            raise ValueError("JSON 嵌套过深")
        if isinstance(value, dict):
            stack.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            stack.extend((item, depth + 1) for item in value)
    return message


def _process_message(st, msg, phase):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return handle(st, msg), phase
    method, msg_id = msg["method"], msg.get("id")
    if method == "notifications/initialized" and phase == "negotiated" and "id" not in msg:
        return None, "ready"
    if msg_id is None:
        return None, phase
    if method == "initialize":
        if phase != "initial":
            return rpc_error(msg_id, -32600, "连接已初始化"), phase
        reply = handle(st, msg)
        return reply, "negotiated" if "result" in reply else phase
    if phase != "ready" and method != "ping":
        return rpc_error(msg_id, -32002, "请先完成 MCP 初始化"), phase
    return handle(st, msg), phase


def serve(root, input_roots=()):
    store = Store(root, input_roots=input_roots)
    print("[%s] 服务就绪，数据目录 %s" % (SERVER_NAME, store.data_dir), file=sys.stderr)
    phase = "initial"
    stream = sys.stdin.buffer
    try:
        while line := stream.readline(MAX_MESSAGE_BYTES + 1):
            if len(line) > MAX_MESSAGE_BYTES:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_MESSAGE_BYTES + 1)
                send(rpc_error(None, -32700, "MCP 消息超过 1 MiB"))
                continue
            if not line.strip():
                continue
            try:
                msg = _parse_message(line)
            except (ValueError, UnicodeError, RecursionError):
                send(rpc_error(None, -32700, "MCP 消息包含无效或过深的 JSON"))
                continue
            reply, phase = _process_message(store, msg, phase)
            if reply is not None:
                send(reply)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


def _operator_confirmed():
    if not sys.stdin.isatty():
        return False
    try:
        return input("确认本机操作，请输入 YES：").strip() == "YES"
    except (EOFError, KeyboardInterrupt):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="study-path MCP server")
    parser.add_argument("--root", default=str(ROOT if (ROOT / "verify_mvp.py").is_file()
                                                 else Path.home() / ".study-path"), help="数据根目录（其下建 data/）")
    parser.add_argument("--input-root", action="append", default=[], help="允许读取的附加本地资料目录，可重复")
    parser.add_argument("--version", action="store_true")
    maintenance = parser.add_mutually_exclusive_group()
    maintenance.add_argument("--restore", metavar="SNAPSHOT", help="在本机终端交互确认后恢复备份")
    maintenance.add_argument("--human-judge", nargs=3, metavar=("TASK_ID", "VERDICT", "REASON"),
                             help="在本机终端交互确认后记录人工审核")
    parser.add_argument("--repair-legacy-maps", action="store_true", help="恢复副本时清理无会话归属的旧目标和导图草稿")
    parser.add_argument("--correct-key", metavar="JSON", help="人工审核时可同步修正预设答案键")
    args = parser.parse_args(argv)
    if args.repair_legacy_maps and not args.restore:
        parser.error("--repair-legacy-maps 只能与 --restore 一起使用")
    corrected_key = None
    if args.correct_key is not None:
        if not args.human_judge:
            parser.error("--correct-key 只能与 --human-judge 一起使用")
        try:
            from plan_contracts import ANSWER_VERIFICATION
            corrected_key = _parse_message(args.correct_key.encode("utf-8"))
            if validate(corrected_key, ANSWER_VERIFICATION):
                raise ValueError()
        except (ValueError, RecursionError):
            parser.error("--correct-key 需要有效的答案键 JSON")
    if args.version:
        print("%s %s" % (SERVER_NAME, SERVER_VERSION))
        return 0
    if args.restore or args.human_judge:
        if not _operator_confirmed():
            print("操作已取消，需要本机终端确认。", file=sys.stderr)
            return 2
        try:
            with closing(Store(args.root, input_roots=args.input_root)) as store, store.operation():
                if args.restore:
                    result = store.restore(args.restore, repair_legacy_maps=args.repair_legacy_maps)
                else:
                    result = store.judge_answer(*args.human_judge, human=True, corrected_key=corrected_key)
        except (LookupError, ValueError, OSError, ToolError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    serve(args.root, args.input_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
