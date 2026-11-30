"""Verify the installed image and its persisted workspace across container replacement."""
import json
import os
import subprocess
from time import sleep
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

IMAGE = "study-path:ci"
URL = "http://127.0.0.1:18770"
NAME = "study-path-" + uuid4().hex
TOKEN = "local-ci-only-" + uuid4().hex


def docker(*args, **options):
    subprocess.run(["docker", *args], check=True, **options)


def request(path, body=None, *, key=None):
    headers = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
               "Idempotency-Key": key or uuid4().hex}
    with urlopen(Request(URL + path, json.dumps(body).encode() if body is not None else None, headers),
                 timeout=10) as response:
        return json.load(response)


def start(workspace="ci"):
    docker("run", "-d", "--name", NAME, "-p", "127.0.0.1:18770:8080", "-e", "PORT=8080",
           "-e", "STUDY_WEB_CLIENTS", "-e", "STUDY_MODEL_PROVIDER=none", "-v", NAME + ":/data", IMAGE,
           env={**os.environ, "STUDY_WEB_CLIENTS": json.dumps({workspace: TOKEN})})
    for _ in range(30):
        try:
            if request("/readyz")["ok"]:
                return
        except (URLError, OSError):
            sleep(1)
    docker("logs", NAME)
    raise RuntimeError("Container health check failed")


def main():
    rejected = subprocess.run(["docker", "run", "--rm", IMAGE], capture_output=True, text=True)
    assert rejected.returncode and "Mount a persistent volume" in rejected.stderr
    docker("volume", "create", NAME)
    try:
        start()
        goal = {"raw_goal": "Learn how to read contour lines"}
        first = request("/v1/goals/open", goal, key="container-smoke-create")
        card = request("/v1/memory/save", {"front": "What is a contour line?", "back": "Equal elevation"})
        archive = subprocess.check_output(
            ["docker", "exec", "--user", "10001:10001", NAME, "study-path-backup",
             "/data/workspaces/ci", "/data/backups"], text=True).strip()
        docker("exec", "--user", "10001:10001", NAME, "study-path-restore", archive, "/data/workspaces/recovered")
        docker("stop", NAME)
        docker("rm", NAME)
        start()
        assert request("/v1/goals/open", goal, key="container-smoke-create") == first
        sid = first["session_id"]
        assert request("/v1/memory/list", {})["cards"] == [card]
        docker("stop", NAME)
        docker("rm", NAME)
        start("recovered")
        assert request("/v1/goals/open", goal, key="container-smoke-create") == first
        assert request("/v1/memory/list", {})["cards"] == [card]
        assert request("/v1/learning/state", {"session_id": sid})["session_id"] == sid
    finally:
        subprocess.run(["docker", "rm", "-f", NAME], check=False)
        docker("volume", "rm", NAME)


if __name__ == "__main__":
    main()
