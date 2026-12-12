"""Hook: run the tests whenever the code has changed, and say clearly if one fails.

Claude Code starts this after it edits a file or runs a command (see .claude/settings.json).
It compares the code with what it was at the last run, so nothing happens if no code changed.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(__file__).with_name(".last_tests.json")
SKIP = {".git", "__pycache__", "data", "my-data"}


def fingerprint() -> str:
    """Changes when any Python file or requirements.txt is added, removed or edited."""
    files = []
    for folder, names, found in os.walk(ROOT):
        names[:] = [n for n in names if n not in SKIP]
        files += [Path(folder, f) for f in found if f.endswith(".py") or f == "requirements.txt"]
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def run_tests() -> tuple[bool, str]:
    try:
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=ROOT,
                              capture_output=True, text=True, errors="replace", timeout=240,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    except subprocess.TimeoutExpired:
        return False, "The tests did not finish within 4 minutes."
    return done.returncode == 0, done.stdout + done.stderr


def main() -> None:
    last = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    now = fingerprint()
    if now == last.get("code"):
        return
    ok, output = run_tests()
    STATE.write_text(json.dumps({"code": now, "ok": ok}), encoding="utf-8")
    if not ok:
        names = re.findall(r"^(?:FAIL|ERROR): (\S+)", output, re.MULTILINE)
        failed = ", ".join(names) or "the test run itself"
        print(json.dumps({
            "systemMessage": f"❌ TESTS FAILED: {failed}",
            "decision": "block",
            "reason": f"TESTS FAILED: {failed}. Tell the user plainly, then fix it.\n\n{output[-3000:]}",
        }))
    elif last.get("ok") is False:
        print(json.dumps({"systemMessage": "✅ Tests are passing again."}))


if __name__ == "__main__":
    main()
