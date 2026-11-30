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


def request(path, body=None):
    headers = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
               "Idempotency-Key": "container-smoke-create"}
    with urlopen(Request(URL + path, json.dumps(body).encode() if body else None, headers),
                 timeout=10) as response:
        return json.load(response)


def start():
    docker("run", "-d", "--name", NAME, "-p", "127.0.0.1:18770:8080", "-e", "PORT=8080",
           "-e", "STUDY_WEB_CLIENTS", "-e", "STUDY_MODEL_PROVIDER=none", "-v", NAME + ":/data", IMAGE,
           env={**os.environ, "STUDY_WEB_CLIENTS": json.dumps({"ci": TOKEN})})
    for _ in range(30):
        try:
            if request("/healthz")["ok"]:
                return
        except (URLError, OSError):
            sleep(1)
    docker("logs", NAME)
    raise RuntimeError("Container health check failed")


def main():
    docker("volume", "create", NAME)
    try:
        start()
        goal = {"raw_goal": "Learn how to read contour lines"}
        first = request("/v1/goals/open", goal)
        docker("exec", NAME, "study-path-backup", "/data/workspaces/ci", "/data/backups")
        docker("stop", NAME)
        docker("rm", NAME)
        start()
        assert request("/v1/goals/open", goal) == first
        sid = first["session_id"]
        assert request("/v1/learning/state", {"session_id": sid})["session_id"] == sid
    finally:
        subprocess.run(["docker", "rm", "-f", NAME], check=False)
        docker("volume", "rm", NAME)


if __name__ == "__main__":
    main()
