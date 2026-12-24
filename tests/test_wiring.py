"""Every hook named in the example settings and by usage-kit/install.sh exists and starts."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def commands(settings):
    return [h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]]


def test_example_settings_name_files_the_readme_installs(tmp_path):
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    line = next(x for x in (ROOT / "README.md").read_text().splitlines() if x.strip().startswith("cp ") and "hookrun" in x)
    subprocess.run(line.replace("~", str(tmp_path)), shell=True, cwd=ROOT, check=True)
    env = dict(os.environ, HOME=str(tmp_path))
    for c in commands(json.loads((ROOT / "examples" / "settings.hooks.json").read_text())):
        r = subprocess.run(c, shell=True, env=env, input="{}", text=True, capture_output=True)
        assert r.returncode == 0 and "missing" not in r.stderr, (c, r.stderr)


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_usage_kit_installs_twice_and_every_hook_starts(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    for _ in range(2):
        subprocess.run(["bash", str(ROOT / "usage-kit" / "install.sh")], env=env, check=True, capture_output=True)
    got = commands(json.loads((tmp_path / ".claude" / "settings.json").read_text()))
    assert len(got) == len(set(got)) >= 5  # one more with pacekeeper
    for c in got:
        assert os.path.exists(re.search(r'"([^"]+)"', c)[1]), c
        r = subprocess.run(c, shell=True, env=env, input="{}", text=True, capture_output=True)
        assert r.returncode == 0, (c, r.stderr)
    subprocess.run(["bash", str(ROOT / "usage-kit" / "uninstall.sh")], env=env, check=True, capture_output=True)
    assert "usage-kit" not in (tmp_path / ".claude" / "settings.json").read_text()


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
@pytest.mark.parametrize("linked", [False, True])
def test_usage_kit_keeps_mode_owner_and_link_of_the_settings(tmp_path, linked):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    real = tmp_path / "dotfiles.json" if linked else settings
    real.write_text('{"env": {"KEY": "x"}}')
    real.chmod(0o600)
    if linked:
        settings.symlink_to(real)
    before = real.stat()
    for script, there in (("install.sh", True), ("install.sh", True), ("uninstall.sh", False)):
        subprocess.run(["bash", str(ROOT / "usage-kit" / script)], env=env, check=True, capture_output=True)
        after = real.stat()
        assert settings.is_symlink() == linked, script
        assert oct(after.st_mode & 0o777) == "0o600", script
        assert after.st_ino == before.st_ino, script  # the same file, so the same owner
        text = real.read_text()
        assert ("usage-kit" in text) == there and json.loads(text)["env"] == {"KEY": "x"}, script
    for f in settings.parent.glob("settings.json*"):
        assert f.stat().st_mode & 0o077 == 0, f


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_usage_kit_makes_new_settings_private(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    subprocess.run(["bash", str(ROOT / "usage-kit" / "install.sh")], env=env, check=True, capture_output=True)
    assert (tmp_path / ".claude" / "settings.json").stat().st_mode & 0o077 == 0


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_usage_kit_keeps_what_you_changed_and_updates_the_rest(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    kit = tmp_path / "clone"
    for d in ("usage-kit", "hooks", "leanagents"):
        shutil.copytree(ROOT / d, kit / d)
    agents = tmp_path / ".claude" / "agents"
    build, search, tool = agents / "lean-build.md", agents / "lean-search.md", tmp_path / ".local" / "bin" / "cost-top"

    def run(script):
        return subprocess.run(["bash", str(kit / "usage-kit" / script)], env=env, check=True, capture_output=True, text=True).stdout

    agents.mkdir(parents=True)
    search.write_text("my own agent")
    assert f"skipped (you already have it): {search}" in run("install.sh")
    assert "KEPT" not in run("install.sh")
    build.write_text(build.read_text() + "my line\n")
    new = kit / "usage-kit" / "bin" / "cost-top"
    new.write_text(new.read_text() + "# next version\n")
    shipped = kit / "leanagents" / "agents" / "lean-build.md"
    shipped.write_text(shipped.read_text() + "next version\n")
    for _ in range(2):
        assert f"KEPT, not updated: {build}" in run("install.sh")
        assert build.read_text().endswith("my line\n") and search.read_text() == "my own agent"
        assert tool.read_text().endswith("# next version\n")  # not changed by the user: updated
    assert f"KEPT: {build}" in run("uninstall.sh")
    assert build.read_text().endswith("my line\n") and search.read_text() == "my own agent" and not tool.exists()


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_usage_kit_from_before_the_checksums_keeps_changed_files(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    install = ["bash", str(ROOT / "usage-kit" / "install.sh")]
    subprocess.run(install, env=env, check=True, capture_output=True)
    (tmp_path / ".claude" / "usage-kit" / "sums.txt").unlink()
    build = tmp_path / ".claude" / "agents" / "lean-build.md"
    build.write_text(build.read_text() + "my line\n")
    assert f"KEPT, not updated: {build}" in subprocess.run(install, env=env, check=True, capture_output=True, text=True).stdout
    assert build.read_text().endswith("my line\n")


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_usage_kit_updates_an_unchanged_file_from_before_the_checksums(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = str(tmp_path)
    kit = tmp_path / "clone"
    for d in ("usage-kit", "hooks", "leanagents"):
        shutil.copytree(ROOT / d, kit / d)
    install = ["bash", str(kit / "usage-kit" / "install.sh")]
    tool = tmp_path / ".local" / "bin" / "cost-top"
    subprocess.run(install, env=env, check=True, capture_output=True)
    (tmp_path / ".claude" / "usage-kit" / "sums.txt").unlink()
    tool.write_text("an older version\n")
    crc = subprocess.run(["cksum"], input="an older version\n", text=True, capture_output=True).stdout.strip()
    with open(kit / "usage-kit" / "shipped-sums.txt", "a") as f:
        f.write(f"{crc}\tcost-top\n")
    subprocess.run(install, env=env, check=True, capture_output=True)
    assert tool.read_text() == (ROOT / "usage-kit" / "bin" / "cost-top").read_text()
