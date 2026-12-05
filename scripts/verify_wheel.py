"""Install and probe the exact distributable from an isolated working directory."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from urllib.request import ProxyHandler, Request, build_opener


COMPATIBILITY_MODULES = {
    "coach": "learning_core.coach",
    "learning_web.application": "learning_services.application",
    "learning_web.phase2": "learning_services.course",
    "learning_web.phase4": "learning_services.ongoing",
    "learning_web.phase5": "learning_services.library",
    "learning_web.prompts": "learning_ai.prompts",
    "learning_web.provider": "learning_ai.provider",
    "learning_web.records": "storage.model_records",
    "learning_web.research": "learning_ai.research",
    "learning_web.views": "learning_contracts.results",
    "lessons": "learning_core.lessons",
    "path_compiler": "learning_core.path_compiler",
    "plan_upgrade": "learning_core.plan_upgrade",
    "planner": "learning_core.planner",
    "planning_workflow": "learning_core.planning_workflow",
}


def isolated_environment(environ):
    # Do not let deployment, provider, Python or proxy settings from the invoking
    # shell change the behavior of the temporary installation being verified.
    platform_keys = {"PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
                     "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}
    return {**{key: value for key, value in environ.items() if key.upper() in platform_keys},
            "PYTHONUTF8": "1", "PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1"}


def main():
    directory = Path(sys.argv[1]).resolve()
    wheel, = directory.glob("*.whl")
    with ZipFile(wheel) as artifact:
        names = artifact.namelist()
        assert {"learning_ai/teaching_policy_v1.txt", "learning_web/static/studio.js", "learning_web/static/study-ui.js",
                "learning_web/static/draft-cache.js", "learning_services/video_catalog.json"} <= set(names)
        assert len([n for n in names if n.startswith("schema/") and n.endswith(".json")]) == 5
        assert len([n for n in names if n.startswith("skill/") and n.endswith(".md")]) == 7
        assert not any(n.startswith(("data/", "tests/")) or n.endswith((".db", ".sqlite", ".pyc")) for n in names)
    with TemporaryDirectory(prefix="study-wheel-") as temp:
        root = Path(temp)
        env = isolated_environment(os.environ)
        subprocess.run([sys.executable, "-m", "venv", str(root / "env")], cwd=root, env=env, check=True)
        scripts = root / "env" / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", str(wheel)],
                       cwd=root, env=env, check=True)
        server = scripts / ("study-path.exe" if os.name == "nt" else "study-path")
        http = scripts / ("study-path-http.exe" if os.name == "nt" else "study-path-http")
        # A fresh interpreter per alias catches initialization and import-order regressions.
        for legacy, owner in COMPATIBILITY_MODULES.items():
            subprocess.run([str(python), "-I", "-c",
                            "from importlib import import_module as load; import sys; "
                            "assert load(sys.argv[1]) is load(sys.argv[2])", legacy, owner], cwd=root, env=env, check=True)
        version = subprocess.check_output([str(server), "--version"], text=True, cwd=root, env=env)
        package_version = wheel.name.split("-")[1]
        runtime_version = (package_version.removesuffix("a0") + "-alpha" if package_version.endswith("a0")
                           else package_version.replace("rc", "-rc"))
        assert version.strip() == f"study-path-engine {runtime_version}"
        assert "--root" in subprocess.check_output([str(http), "--help"], encoding="utf-8", cwd=root,
                                                    env=env)
        messages = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25",
                "capabilities": {}, "clientInfo": {"name": "wheel-verification", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
        ]
        payload = "".join(json.dumps(dict(message, jsonrpc="2.0")) + "\n" for message in messages)
        proc = subprocess.run([str(server), "--root", str(root / "workspace")], cwd=root, check=True, timeout=20,
                              input=payload, capture_output=True, encoding="utf-8", env=env)
        outputs = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
        assert outputs[0]["serverInfo"]["version"] in version
        assert len(outputs[1]["tools"]) == 42
        token = "artifact-install-verification" * 2
        http_env = {**env, "STUDY_WEB_CLIENTS": json.dumps({"verify": token}), "STUDY_AUTH_MODE": "legacy"}
        process = subprocess.Popen([str(http), "--root", str(root / "web-root"), "--host", "127.0.0.1", "--port", "0",
                                    "--provider", "none"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", env=http_env)
        urlopen = build_opener(ProxyHandler({})).open
        try:
            start = process.stdout.readline().strip()
            assert start.startswith("Study Path HTTP on http://127.0.0.1:"), start
            prefix = start.removeprefix("Study Path HTTP on ")
            with urlopen(prefix + "/", timeout=10) as page:
                assert "学习助手" in page.read().decode("utf-8")
                assert "connect-src 'self'" in page.headers["Content-Security-Policy"]
            with urlopen(prefix + "/course-tools.js", timeout=10) as script:
                assert b"plans/apply_replan" in script.read()
            with urlopen(prefix + "/course-flow.js", timeout=10) as script:
                assert b"learning/explain" in script.read()
            with urlopen(prefix + "/phase4.js", timeout=10) as script:
                assert b"agenda/today" in script.read()
            with urlopen(prefix + "/phase5.js", timeout=10) as script:
                assets = script.read()
                assert b"network/open" in assets and b"library/list" in assets
            request = Request(prefix + "/v1/goals/open", data=b'{"raw_goal":"Verify installed service"}',
                              headers={"Content-Type": "application/json", "Authorization": "Bearer " + token,
                                       "Idempotency-Key": "wheel-smoke-goal"})
            # The first authenticated call creates and migrates a fresh workspace on disk.
            with urlopen(request, timeout=45) as response:
                result = json.load(response)
                assert response.status == 200 and result["stage"] == "A"
            state = Request(prefix + "/v1/learning/state", data=json.dumps({"session_id": result["session_id"]}).encode(),
                            headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
            with urlopen(state, timeout=30) as response:
                assert response.status == 200 and json.load(response)["session_id"] == result["session_id"]
        finally:
            process.terminate()
            process.communicate(timeout=10)
    print(version.strip())
    print(f"Verified {wheel.name}, SHA-256 {sha256(wheel.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
