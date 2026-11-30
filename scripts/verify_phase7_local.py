"""Rehearse a release restart and snapshot recovery on disposable local workspaces."""

from contextlib import closing
import json
from pathlib import Path
import secrets
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_web.http import make_server
from store import Store
from scripts.verify_phase7_remote import exercise


def request(server, token, route, data, expected=200, key=None):
    url = f"http://127.0.0.1:{server.server_port}/v1/{route}"
    req = Request(url, json.dumps(data).encode(), headers={"Content-Type": "application/json",
                  "Authorization": f"Bearer {token}", "Idempotency-Key": key or uuid4().hex})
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

        receipt = {"run": uuid4().hex}

        def check(mode):
            def scenario(server):
                def post(workspace):
                    return lambda route, data, *, key=None, status=200: request(
                        server, tokens[workspace], route, data, status, key)
                exercise(mode, receipt, post("alpha"), post("beta"))
            reboot(root, tokens, scenario)

        check("seed")
        with closing(Store(root / "alpha")) as store, store.operation():
            snapshot = store.snapshot()["snapshot"]
        check("after-restart")
        with closing(Store(root / "alpha")) as store, store.operation():
            recovery = store.restore(snapshot)["recovery_snapshot"]
            assert (store.backup_dir / recovery).is_file()
        check("after-restore")

        # Exercise the operator's two-database export on disposable records while the service is stopped.
        with TemporaryDirectory(prefix="study-test-export-", dir=root) as export:
            alpha = root / "alpha"
            attachment = alpha / "lesson.txt"
            attachment.write_text("synthetic lesson", encoding="utf8")
            with closing(Store(alpha)) as store, store.operation():
                for scope in ("main", "tpl"):
                    artifact = store.snapshot(scope)
                    shutil.copyfile(artifact["path"], Path(export) / artifact["snapshot"])
                shutil.copyfile(attachment, Path(export) / attachment.name)
            with TemporaryDirectory(prefix="study-verify-import-", dir=root) as restored:
                with closing(Store(restored)) as store, store.operation():
                    for snapshot_file in Path(export).glob("*.db"):
                        shutil.copyfile(snapshot_file, store.backup_dir / snapshot_file.name)
                        store.restore(snapshot_file.name)
                    assert store.get_session(receipt["before"])
                    assert not store.get_session(receipt["peer"])
                assert (Path(export) / attachment.name).read_text(encoding="utf8") == "synthetic lesson"
            # The only deletion target is this test's own synthetic tenant and its snapshots.
            shutil.rmtree(alpha)
            assert not alpha.exists()
            with closing(Store(root / "beta")) as peer:
                assert peer.get_session(receipt["peer"])
        assert not Path(export).exists()
    print("PASS local rehearsal: restart, workspace isolation, snapshot recovery pre-restore backup, synthetic export and scoped deletion")


if __name__ == "__main__":
    main()
