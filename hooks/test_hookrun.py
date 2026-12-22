"""Tests for hookrun: helpers fail open, guards fail closed. Run: python3 -m pytest hooks/test_hookrun.py"""
import os
import subprocess

import pytest

RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hookrun")


@pytest.mark.parametrize("name,body,want", [
    ("note.py", None, 0),                              # missing helper: plain python3 would exit 2 and block
    ("rm_guard.py", None, 2),                          # missing guard: blocks
    ("note.py", "import sys; sys.exit(2)", 2),         # a hook's own block passes through
    ("note.py", "import time; time.sleep(9)", 0),      # slow helper: stopped, passes
    ("rm_guard.py", "import time; time.sleep(9)", 2),  # slow guard: blocks
    ("rm_guard.py", "raise SystemExit(1)", 2),         # crashed guard: blocks
    ("rm_guard.py", "pass", 0),
])
def test_exit_code(tmp_path, name, body, want):
    if body is not None:
        (tmp_path / name).write_text(body)
    env = dict(os.environ, HOOK_FIRES_LOG=str(tmp_path / "log"), HOOKRUN_TIMEOUT="1")
    r = subprocess.run([RUN, str(tmp_path / name)], env=env, input="{}", text=True, capture_output=True, timeout=20)
    assert r.returncode == want, r.stderr
