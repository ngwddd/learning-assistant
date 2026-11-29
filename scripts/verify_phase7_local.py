"""Rehearse a release restart and snapshot recovery on disposable local workspaces."""

from contextlib import closing
import json
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_web.http import make_server
from store import Store


def request(server, token, route, data, expected=200):
    url = f"http://127.0.0.1:{server.server_port}/v1/{route}"
    req = Request(url, json.dumps(data).encode(), headers={"Content-Type": "application/json",
                  "Authorization": f"Bearer {token}", "Idempotency-Key": uuid4().hex})
    try:
        response = urlopen(req, timeout=45)
    except HTTPError as error:
        response = error
    with response:
        if response.status != expected:
            raise RuntimeError(f"{route}: expected {expected}, got {response.status}")
        return json.load(response)


def reboot(root, tokens, scenario):
    with make_server(("127.0.0.1", 0), root, tokens) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            return scenario(server)
        finally:
            server.shutdown()
            thread.join()


def main():
    with TemporaryDirectory(prefix="study-phase7-rehearsal-") as directory:
        root = Path(directory)
        tokens = {key: secrets.token_urlsafe(32) for key in ("alpha", "beta")}

        def seed(server):
            return request(server, tokens["alpha"], "goals/open", {"raw_goal": "Rehearsal only"})["session_id"]

        sid = reboot(root, tokens, seed)

        def verify_isolation(server):
            assert request(server, tokens["alpha"], "learning/state", {"session_id": sid})["session_id"] == sid
            request(server, tokens["beta"], "learning/state", {"session_id": sid}, 404)

        reboot(root, tokens, verify_isolation)
        with closing(Store(root / "alpha")) as store, store.operation():
            snapshot = store.snapshot()["snapshot"]
        later = reboot(root, tokens, seed)
        assert sid != later
        with closing(Store(root / "alpha")) as store, store.operation():
            recovery = store.restore(snapshot)["recovery_snapshot"]
            assert (store.backup_dir / recovery).is_file()

        def verify_restore(server):
            verify_isolation(server)
            request(server, tokens["alpha"], "learning/state", {"session_id": later}, 404)

        reboot(root, tokens, verify_restore)
    print("PASS local rehearsal: restart, workspace isolation, snapshot recovery and pre-restore backup")


if __name__ == "__main__":
    main()
