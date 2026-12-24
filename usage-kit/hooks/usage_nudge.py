#!/usr/bin/env python3
"""usage_nudge: old name, kept for one release. Hands its input to `pacekeeper hook`, which replaces it.

USAGE_KIT_WARN_5H, USAGE_KIT_STOP_5H, USAGE_KIT_WARN_7D and USAGE_KIT_OFF=1 still work here. In
pacekeeper the thresholds are `tiers` and `week` in its config.json. Never blocks; always exits 0.
"""
import json, os, shutil, subprocess, sys, tempfile


def config():
    """pacekeeper's own config with this kit's thresholds, when any is set; else None."""
    names = ("USAGE_KIT_WARN_5H", "USAGE_KIT_STOP_5H", "USAGE_KIT_WARN_7D")
    if not any(os.environ.get(n) for n in names):
        return None
    warn, stop, week = (float(os.environ.get(n) or d) for n, d in zip(names, (80, 95, 90)))
    state = os.environ.get("PACEKEEPER_STATE_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "pacekeeper")
    try:
        cfg = json.load(open(os.environ.get("PACEKEEPER_CONFIG") or state + "/config.json"))
    except (OSError, ValueError):
        cfg = {}
    return {**cfg, "tiers": [{"at": warn, "action": "finish the current step, start nothing large"},
                             {"at": stop, "action": "stop after this reply and say what is left"}],
            "week": {"at": week, "action": "small steps only"}}


def main():
    if os.environ.get("USAGE_KIT_OFF"):
        return 0
    env = dict(os.environ)
    if env.get("USAGE_KIT_SNAPSHOT"):
        env["PACEKEEPER_SNAPSHOT"] = env["USAGE_KIT_SNAPSHOT"]
    exe = shutil.which("pacekeeper") or os.path.expanduser("~/.local/bin/pacekeeper")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = config()
        if cfg:
            env["PACEKEEPER_CONFIG"] = tmp + "/config.json"
            with open(env["PACEKEEPER_CONFIG"], "w") as f:
                json.dump(cfg, f)
        r = subprocess.run([exe, "hook"], input=sys.stdin.read(), env=env, capture_output=True, text=True, timeout=4)
    sys.stdout.write(r.stdout)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
