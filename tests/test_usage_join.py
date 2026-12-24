"""usage-kit keeps no meters of its own: it calls pacekeeper, and the old names say so and still work."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent / "usage-kit"
STUB = """#!%s
import json, os, sys
cfg = os.environ.get("PACEKEEPER_CONFIG")
env = {k: v for k, v in os.environ.items() if k.startswith("PACEKEEPER_")}
stdin = sys.stdin.read() if sys.argv[1] in ("hook", "statusline") else ""
with open(os.environ["HOME"] + "/calls.jsonl", "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": stdin, "env": env, "config": json.load(open(cfg)) if cfg else None}) + "\\n")
print("from pacekeeper")
""" % sys.executable
needs_jq = pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")


@pytest.fixture
def kit(tmp_path):
    class Kit:
        home = tmp_path
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "PACEKEEPER_", "USAGE_KIT_", "XDG_"))}

        def pacekeeper(self):
            exe = tmp_path / ".local" / "bin" / "pacekeeper"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text(STUB)
            exe.chmod(0o755)

        def run(self, *cmd, stdin="", **env):
            return subprocess.run([str(c) for c in cmd], env={**self.env, **env}, input=stdin, text=True, capture_output=True)

        def calls(self):
            f = tmp_path / "calls.jsonl"
            return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

        def settings(self):
            return json.loads((tmp_path / ".claude" / "settings.json").read_text())

        def notes(self):
            return [h["command"] for g in self.settings()["hooks"].get("UserPromptSubmit", []) for h in g["hooks"]]
    k = Kit()
    py = tmp_path / "py"
    py.mkdir()
    (py / "python3").symlink_to(sys.executable)
    k.env.update(HOME=str(tmp_path), PATH=f"{tmp_path}/.local/bin:{py}:/usr/bin:/bin")
    return k


def test_old_commands_forward_and_name_the_new_one(kit):
    kit.pacekeeper()
    for cmd, new, argv in (
            (["usage-resets"], "pacekeeper resets", ["resets"]),
            (["usage-resets", "--table"], "pacekeeper resets", ["resets", "--table"]),
            (["usage-resets", "--note", "a b"], "pacekeeper resets", ["resets", "--note", "a b"]),
            (["cost-top"], "pacekeeper cost", ["cost", "24", "--by", "project", "--top", "20"]),
            (["cost-top", "6", "--sessions"], "pacekeeper cost", ["cost", "6", "--by", "session", "--top", "20"])):
        r = kit.run(sys.executable, KIT / "bin" / cmd[0], *cmd[1:])
        assert f"replaced by `{new}`" in r.stderr and r.stdout == "from pacekeeper\n"
        assert kit.calls()[-1]["argv"] == argv


def test_old_commands_say_what_to_install(kit):
    for name in ("usage-resets", "cost-top"):
        r = kit.run(sys.executable, KIT / "bin" / name)
        assert r.returncode == 1 and "pipx install git+https://github.com/decentralizeallengineering/pacekeeper" in r.stderr


def test_usage_resets_continues_an_old_log(kit):
    kit.pacekeeper()
    old = kit.home / ".claude" / "usage-kit"
    old.mkdir(parents=True)
    kit.run(sys.executable, KIT / "bin" / "usage-resets")
    assert "PACEKEEPER_RESETS_LOG" not in kit.calls()[-1]["env"]
    (old / "resets.log").write_text("")
    kit.run(sys.executable, KIT / "bin" / "usage-resets", USAGE_KIT_SNAPSHOT="/x.json")
    assert kit.calls()[-1]["env"] == {"PACEKEEPER_RESETS_LOG": f"{old}/resets.log", "PACEKEEPER_RESETS_STATE": f"{old}/resets.json",
                                      "PACEKEEPER_SNAPSHOT": "/x.json"}


def test_usage_nudge_forwards(kit):
    nudge = KIT / "hooks" / "usage_nudge.py"
    r = kit.run(sys.executable, nudge, stdin="{}")
    assert (r.returncode, r.stdout) == (0, "")  # no pacekeeper: silent, never blocks
    kit.pacekeeper()
    assert kit.run(sys.executable, nudge, stdin='{"a": 1}').stdout == "from pacekeeper\n"
    call = kit.calls()[-1]
    assert (call["argv"], call["stdin"], call["config"]) == (["hook"], '{"a": 1}', None)
    kit.run(sys.executable, nudge, stdin="{}", USAGE_KIT_WARN_5H="50", USAGE_KIT_WARN_7D="70")
    cfg = kit.calls()[-1]["config"]
    assert [t["at"] for t in cfg["tiers"]] == [50, 95] and cfg["week"]["at"] == 70
    n = len(kit.calls())
    assert kit.run(sys.executable, nudge, stdin="{}", USAGE_KIT_OFF="1").stdout == "" and len(kit.calls()) == n


@needs_jq
def test_status_line_hands_its_input_to_pacekeeper(kit):
    data = json.dumps({"model": {"display_name": "M"}, "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1}}})
    alone = kit.run("sh", KIT / "statusline.sh", stdin=data)
    kit.pacekeeper()
    joined = kit.run("sh", KIT / "statusline.sh", stdin=data)
    assert joined.stdout == alone.stdout and "12%" in alone.stdout and joined.returncode == 0
    assert kit.calls() == [{"argv": ["statusline", "--quiet"], "stdin": data, "env": {}, "config": None}]


@needs_jq
def test_install_adds_one_usage_note_and_uninstall_removes_it(kit):
    r = kit.run("bash", KIT / "install.sh")
    assert "pacekeeper not found" in r.stdout and kit.notes() == []
    kit.pacekeeper()
    for _ in range(2):
        assert "pacekeeper not found" not in kit.run("bash", KIT / "install.sh").stdout
    assert kit.notes() == [f'"{kit.home}/.local/bin/pacekeeper" hook # usage-kit']
    assert kit.run("sh", "-c", kit.notes()[0], stdin="{}").stdout == "from pacekeeper\n"
    kit.run("bash", KIT / "uninstall.sh")
    assert kit.settings().get("hooks", {}) == {}


@needs_jq
@pytest.mark.parametrize("have", ["python3 /x/usage_nudge.py", "pacekeeper hook"])
def test_install_keeps_the_usage_note_you_have(kit, have):
    kit.pacekeeper()
    (kit.home / ".claude").mkdir()
    (kit.home / ".claude" / "settings.json").write_text(json.dumps(
        {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": have}]}]}}))
    assert kit.run("bash", KIT / "install.sh").returncode == 0
    assert kit.notes() == [have]
