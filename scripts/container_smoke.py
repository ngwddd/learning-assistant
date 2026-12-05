"""Verify the installed image and its persisted workspace across container replacement."""
from base64 import b64encode
import json
import os
from pathlib import Path
import subprocess
import sys
from time import sleep
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_version import SERVER_VERSION

IMAGE = "study-path:ci"
URL = None  # Docker assigns a private ephemeral loopback port for each test container.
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


def start(workspace="ci-test", *, accounts=False):
    global URL
    mode = "accounts" if accounts else "legacy"
    docker("run", "-d", "--name", NAME, "-p", "127.0.0.1::8080", "-e", "PORT=8080",
           "-e", "STUDY_WEB_CLIENTS", "-e", "STUDY_MODEL_PROVIDER=none", "-e", "STUDY_AUTH_MODE=" + mode,
           "-e", "STUDY_WEB_ORIGINS=https://example.test",
           "-v", NAME + ":/data", IMAGE,
           env={**os.environ, "STUDY_WEB_CLIENTS": json.dumps({workspace: TOKEN})})
    mapped = subprocess.check_output(["docker", "port", NAME, "8080/tcp"], text=True).strip()
    host, port = mapped.rsplit(":", 1)
    if host != "127.0.0.1" or not port.isdigit():
        raise RuntimeError("Could not resolve private smoke-test port")
    URL = f"http://{host}:{port}"
    for _ in range(30):
        try:
            if request("/readyz")["ok"]:
                return
        except (URLError, OSError):
            sleep(1)
    docker("logs", NAME)
    raise RuntimeError("Container health check failed")


def verify_accounts(first, goal):
    # The container listens over HTTP behind Railway. Its public browser origin is HTTPS.
    # Carry the Secure cookie explicitly over this local Docker test transport.
    headers = {"Content-Type": "application/json", "Origin": "https://example.test",
               "X-Study-Auth": "1", "Idempotency-Key": "container-smoke-create"}

    def auth_request(path, data=None):
        with urlopen(Request(URL + path, json.dumps(data).encode() if data is not None else None, headers), timeout=15) as response:
            return json.loads(response.read()), response.headers

    start(accounts=True)
    activation = {"username": "ci-test", "activation_code": TOKEN, "new_password": "a long unique container passphrase"}
    state, response = auth_request("/v1/auth/activate", activation)
    cookie = response["Set-Cookie"]
    assert cookie.startswith("__Host-study_session=") and "Secure" in cookie and "HttpOnly" in cookie
    headers.update({"Cookie": cookie.split(";", 1)[0], "X-CSRF-Token": state["csrf_token"]})
    assert auth_request("/versionz")[0] == {"version": SERVER_VERSION}
    assert auth_request("/v1/goals/open", goal)[0] == first
    docker("stop", NAME)
    docker("rm", NAME)
    start(accounts=True)
    assert auth_request("/v1/auth/session")[0] == state
    assert auth_request("/v1/learning/state", {"session_id": first["session_id"]})[0]["session_id"] == first["session_id"]
    docker("exec", "--user", "10001:10001", NAME, "study-path-auth", "backup", "/data/backups/ci-accounts.db")
    docker("exec", "--user", "10001:10001", NAME, "study-path-auth", "restore-check", "/data/backups/ci-accounts.db")


def sample_pdf():
    text = b"BT /F1 12 Tf 36 100 Td (Contour lines) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources "
        b"<< /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (index, obj)
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % entry for entry in offsets)
    return pdf + b"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n%d\n%%%%EOF\n" % xref


def main():
    rejected = subprocess.run(["docker", "run", "--rm", IMAGE], capture_output=True, text=True)
    assert rejected.returncode and "Mount a persistent volume" in rejected.stderr
    docker("volume", "create", NAME)
    try:
        start()
        extracted = request("/v1/library/extract", {"filename": "notes.pdf", "data": b64encode(sample_pdf()).decode()})
        assert extracted["content"] == "Contour lines"
        goal = {"raw_goal": "Learn how to read contour lines"}
        first = request("/v1/goals/open", goal, key="container-smoke-create")
        card = request("/v1/memory/save", {"front": "What is a contour line?", "back": "Equal elevation"})
        archive = subprocess.check_output(
            ["docker", "exec", "--user", "10001:10001", NAME, "study-path-backup",
             "/data/workspaces/ci-test", "/data/backups"], text=True).strip()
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
        docker("stop", NAME)
        docker("rm", NAME)
        verify_accounts(first, goal)
    finally:
        subprocess.run(["docker", "rm", "-f", NAME], check=False)
        docker("volume", "rm", NAME)


if __name__ == "__main__":
    main()
