"""Run acceptance suites against isolated databases."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def main():
    checks = [
        ("自动测试", ["-m", "unittest", "discover", "-q"]),
        ("真实 MCP 联调", ["test_tools.py"]),
        ("A 到 G 与双库回滚", ["e2e_mcp.py"]),
        ("分日教学与结课", ["tests/fixtures/independent_learning_path.py"]),
        ("存储自检", ["selftest.py"]),
        ("流程演示", ["demo_session.py"]),
        ("八张卡片", ["demo_cards.py"]),
    ]
    failures = []
    extra_results = []
    for name, script in (("阶段六合成复测协议", "scripts/verify_phase6_protocol.py"),
                         ("阶段七本地恢复演练", "scripts/verify_phase7_local.py")):
        result = subprocess.run([sys.executable, "-X", "utf8", script], cwd=ROOT,
                                encoding="utf-8", capture_output=True, check=False)
        print("%s %s" % ("失败" if result.returncode else "通过", name), flush=True)
        if result.returncode:
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            extra_results.append(name)
    with TemporaryDirectory(prefix="study-mvp-verify-") as root:
        checks.append(("SQL 示例", ["run_goal.py", "--root", root, "--out", str(Path(root) / "sql.md")]))
        for name, args in checks:
            result = subprocess.run([sys.executable, "-X", "utf8", *args], cwd=ROOT, encoding="utf-8",
                                    capture_output=True, check=False)
            print("%s %s" % ("失败" if result.returncode else "通过", name), flush=True)
            if result.returncode:
                failures.append(name)
                print(result.stdout)
                print(result.stderr, file=sys.stderr)
    print("%d/%d 个验收套件通过" % (len(checks) - len(failures), len(checks)))
    return bool(failures or extra_results)


if __name__ == "__main__":
    sys.exit(main())
