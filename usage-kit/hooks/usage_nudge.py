#!/usr/bin/env python3
"""usage_nudge: UserPromptSubmit hook. Tells the model when the plan's usage meters run high.

Reads ~/.claude/usage-state.json, which the kit's statusline.sh writes from the rate_limits the
Claude Code status line receives (5-hour and 7-day meters). When a meter crosses a tier it adds
one short note to the model's context:
  5h >= 80%  "finish the current step, start nothing large"
  5h >= 95%  "stop after this reply; say what is left"
  7d >= 90%  "weekly meter high: small steps only"
Each tier is said once per window (state in ~/.claude/usage-kit/nudge-state.json), so it costs
almost nothing. A snapshot older than 15 minutes is ignored. Never blocks; always exits 0.
Thresholds: USAGE_KIT_WARN_5H, USAGE_KIT_STOP_5H, USAGE_KIT_WARN_7D. Off switch: USAGE_KIT_OFF=1.
"""
import json, os, sys, time

HOME = os.path.expanduser("~")
SNAP = os.environ.get("USAGE_KIT_SNAPSHOT", HOME + "/.claude/usage-state.json")
STATE = HOME + "/.claude/usage-kit/nudge-state.json"


def num(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def left(resets_at, now):
    s = max(0, int((resets_at or now) - now))
    return "%dh%02dm" % (s // 3600, s % 3600 // 60)


def main():
    if os.environ.get("USAGE_KIT_OFF"):
        return 0
    try:
        snap = json.load(open(SNAP))
    except Exception:
        return 0
    now = time.time()
    if now - float(snap.get("captured_at") or 0) > 900:
        return 0
    rl = snap.get("rate_limits") or {}
    h5, d7 = rl.get("five_hour") or {}, rl.get("seven_day") or {}
    p5, p7 = float(h5.get("used_percentage") or 0), float(d7.get("used_percentage") or 0)
    notes = []
    if p5 >= num("USAGE_KIT_STOP_5H", 95):
        notes.append(("5h-stop", h5.get("resets_at"), "5-hour usage is at %d%% (resets in %s). Stop after this reply and say what is left." % (p5, left(h5.get("resets_at"), now))))
    elif p5 >= num("USAGE_KIT_WARN_5H", 80):
        notes.append(("5h-warn", h5.get("resets_at"), "5-hour usage is at %d%% (resets in %s). Finish the current step; start nothing large; prefer small agents." % (p5, left(h5.get("resets_at"), now))))
    if p7 >= num("USAGE_KIT_WARN_7D", 90):
        notes.append(("7d-warn", d7.get("resets_at"), "7-day usage is at %d%% (resets in %s). Small steps only." % (p7, left(d7.get("resets_at"), now))))
    try:
        said = json.load(open(STATE))
    except Exception:
        said = {}
    out = []
    for key, window, text in notes:
        if said.get(key) != window:
            said[key] = window
            out.append(text)
    if not out:
        return 0
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(said, open(STATE, "w"))
    except Exception:
        pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                             "additionalContext": "usage_nudge: " + " ".join(out)}}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
