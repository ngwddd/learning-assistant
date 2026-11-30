"""Check two disposable remote workspaces across operator-controlled restart and restore."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import ssl
from urllib.parse import urlsplit
from uuid import uuid4

if __package__:
    from .verify_live_http import client
else:
    from verify_live_http import client


def exercise(mode, state, primary, other):
    def visible(sid):
        if primary("learning/state", {"session_id": sid})["session_id"] != sid:
            raise ValueError("Unexpected session")
        other("learning/state", {"session_id": sid}, status=404)

    def marker(label, post):
        args = {"raw_goal": "Release rehearsal " + label}
        key = state["run"] + "-" + label
        receipt = post("goals/open", args, key=key)
        if post("goals/open", args, key=key) != receipt:
            raise ValueError("Idempotent write returned a different receipt")
        return receipt["session_id"]

    if mode != "seed" and "peer" not in state:
        raise ValueError("Start a new rehearsal to verify both workspaces")
    if mode == "seed":
        state["before"] = marker("before", primary)
        visible(state["before"])
        state["peer"] = marker("peer", other)
    elif mode == "after-restart":
        visible(state["before"])
        state["after"] = marker("after", primary)
        visible(state["after"])
    else:
        visible(state["before"])
        primary("learning/state", {"session_id": state["after"]}, status=404)
    other("learning/state", {"session_id": state["peer"]})
    primary("learning/state", {"session_id": state["peer"]}, status=404)
    state[mode] = datetime.now(timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["seed", "after-restart", "after-restore"])
    parser.add_argument("url")
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--ca")
    args = parser.parse_args()
    url = args.url.rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or any((parts.username, parts.password, parts.query, parts.fragment)):
        parser.error("An HTTPS service address is required")
    tokens = [os.getenv(name) for name in ("STUDY_WEB_SMOKE_TOKEN", "STUDY_WEB_SECOND_TOKEN")]
    if not all(tokens) or tokens[0] == tokens[1]:
        parser.error("Configure two independent test workspace tokens")
    if args.mode == "seed" and not args.receipt.exists():
        with args.receipt.open("x", encoding="utf8") as file:
            json.dump({"url": url, "run": uuid4().hex}, file)
    state = json.loads(args.receipt.read_text(encoding="utf8"))
    previous = {"after-restart": "seed", "after-restore": "after-restart"}.get(args.mode)
    if state["url"] != url or previous and previous not in state or args.mode in state:
        parser.error("Receipt endpoint or rehearsal sequence mismatch")
    tls = ssl.create_default_context(cafile=args.ca)
    exercise(args.mode, state, *(client(url, token, tls) for token in tokens))
    temp = args.receipt.with_suffix(".tmp-" + uuid4().hex)
    temp.write_text(json.dumps(state, indent=2), encoding="utf8")
    temp.replace(args.receipt)
    print("PASS", args.mode)


if __name__ == "__main__":
    main()
