#!/usr/bin/env python3
"""worker_cap.py: PreToolUse hook (no matcher, all tools), a context limit per subagent that follows the work.

Purpose: a fixed cap stops a subagent in the middle of good work; no cap lets a lost one burn tokens. Here each subagent
  starts at a limit, and the limit rises only while it produces work.
  Context = last prompt in the subagent's transcript (input + cache read + cache creation tokens).
  Start limit: `ctx: 300K` in the subagent's first prompt (bounded by max), else `base` of its type.
  Registry worker_caps.json (next to this file; WORKER_CAPS env = another file): per agent type {base, step, max};
  a plain number = base (step = base/4, max = 2 x base). base <= 0 = no cap. Types not listed, and the main session: untouched.
  Haiku subagents of any type: past HAIKU_CAP tokens (default 85000, 0 = off) every call is denied with an order to
  answer now, which keeps them below a long-context price tier.
  Marks: at 60% and 85% of the current limit, once per level, the subagent is told what is used and left, and to checkpoint.
  At the limit: if it wrote since the last limit point (Write, Edit, or Bash with `git commit`) and limit < max, the limit
  rises by step. Else every call is denied, except Write/Edit and Bash made only of cd and git add|commit|status|diff --stat,
  with an order to checkpoint and give the final reply. The decision is made once per limit, so a write after a deny
  buys no more room.
  State per agent id: ~/.local/state/worker_cap/<id>.json (WORKER_CAP_STATE env = other dir). State lost in the middle of a
  run is rebuilt above the current tokens; that call is never denied.
Why: fixed caps ended builders with half a change made and nothing tested.
Fire log: ~/.claude/hook-fires.log (utc, worker_cap, warn|extend|rebuild|nocap|deny|allow-final|failopen: type NK/LK agent id).
Removal condition: remove when subagents get a native max-context setting.
Fails open on any error, an unreadable transcript, or a run over 2 s. Exit 0; JSON on stdout only when it fires.
"""
import json
import os
import re
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import fire  # noqa: E402

REG = os.environ.get("WORKER_CAPS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker_caps.json")
STATE = os.environ.get("WORKER_CAP_STATE") or os.path.expanduser("~/.local/state/worker_cap")
MARKS = (0.60, 0.85)
TAIL = 512 << 10
HEAD = 1 << 20
BUDGET_S = 2
HAIKU_CAP = int(os.environ.get("HAIKU_CAP") or 85_000)
OK_SEG = re.compile(r"\s*(cd\s+\S+|git(\s+-C\s+\S+)?\s+(add|commit|status|diff\s+--stat)\b.*)\s*$", re.S)
CTX = re.compile(r"(?<![\w-])ctx:\s*(\d+(?:\.\d+)?)\s*([KkMm]?)(?![\w])")
CHECKPOINT = "checkpoint: put done steps and exact next steps in your result file now, then keep working"


def ok_bash(cmd):
    """True when every &&/;/newline segment (quoted text blanked) is cd or git add|commit|status|diff --stat; no pipe, ||, $(, <(, >( or backtick."""
    if "`" in cmd or "$(" in cmd or "<(" in cmd or ">(" in cmd:
        return False
    blank = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", cmd)
    segs = [x for x in re.split(r"&&|;|\n", blank) if x.strip()]
    return bool(segs) and all(OK_SEG.match(x) for x in segs) and "|" not in blank


def tail_lines(path):
    """(lines of the last TAIL bytes, first piece dropped when cut mid-line)."""
    size = os.path.getsize(path)
    start = max(size - TAIL, 0)
    with open(path, "rb") as f:
        f.seek(start)
        lines = f.read().split(b"\n")
    return (lines[1:] if start else lines), size


def last_prompt(lines, haiku_only=False):
    for l in reversed(lines):
        if b'"usage"' not in l:
            continue
        try:
            m = json.loads(l).get("message") or {}
        except ValueError:
            continue
        u = m.get("usage")
        if u and haiku_only and "haiku" not in str(m.get("model", "")):
            return 0
        if u:
            return u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    return 0


def is_write(p):
    """True when this call is a Write/Edit-type call, or Bash with `git commit`."""
    tool = p.get("tool_name")
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return True
    cmd = str((p.get("tool_input") or {}).get("command") or "")
    return tool == "Bash" and bool(re.search(r"\bgit\b[^\n;&|]*\bcommit\b", cmd))


def first_prompt(path):
    with open(path, "rb") as f:
        head = f.read(HEAD)
    for l in head.split(b"\n"):
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get("type") != "user":
            continue
        c = (d.get("message") or {}).get("content")
        if isinstance(c, list):
            c = "\n".join(str(b.get("text") or "") for b in c if isinstance(b, dict))
        return str(c or "")
    return ""


def ctx_from_prompt(text):
    m = CTX.search(text)
    if not m:
        return None
    return int(float(m.group(1)) * {"": 1, "k": 1000, "m": 1000000}[m.group(2).lower()])


def entry(raw):
    """Registry value to (base, step, max); a plain number is base. None = no cap (base <= 0)."""
    if isinstance(raw, dict):
        base = int(raw["base"])
        step, mx = int(raw.get("step") or base // 4), int(raw.get("max") or 2 * base)
    else:
        base = int(raw)
        step, mx = base // 4, 2 * base
    if base <= 0:
        return None
    return base, max(step, 1), max(mx, base)


def load_state(sp):
    try:
        with open(sp) as f:
            s = json.load(f)
        return s if isinstance(s, dict) and s.get("limit") else None
    except (OSError, ValueError):
        return None


def save_state(sp, s):
    os.makedirs(os.path.dirname(sp), exist_ok=True)
    tmp = "%s.%d.tmp" % (sp, os.getpid())
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, sp)


def emit(ctx_line=None, deny=None):
    if deny:
        out = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": deny}
    else:
        out = {"hookEventName": "PreToolUse", "additionalContext": ctx_line}
    sys.stdout.write(json.dumps({"hookSpecificOutput": out}) + "\n")


def check(p):
    aid = str(p.get("agent_id") or "")
    if p.get("hook_event_name") != "PreToolUse" or not aid:
        return
    path = p.get("agent_transcript_path") or ""
    if not path:
        tp = str(p.get("transcript_path") or "")
        path = os.path.join(tp[:-6] if tp.endswith(".jsonl") else tp, "subagents", "agent-%s.jsonl" % aid)
    lines, size = tail_lines(path) if os.path.isfile(path) else (None, 0)
    n = last_prompt(lines, haiku_only=True) if HAIKU_CAP > 0 and lines else 0
    if n and n >= HAIKU_CAP:
        fire("worker_cap", "deny: haiku %dK tokens agent %s" % (n // 1000, aid[:12]))
        emit(deny="worker_cap: your context is %dK, the cap for Haiku is %dK. Make no more tool calls. Reply now with your "
                  "findings so far and a list of what is left." % (n // 1000, HAIKU_CAP // 1000))
        return
    if REG == "none":  # only the Haiku cap, as the forwarder haiku_cap.py asks
        return
    with open(REG) as f:
        raw = json.load(f).get(str(p.get("agent_type") or ""))
    if not raw:
        return
    e = entry(raw)
    if e is None:
        fire("worker_cap", "nocap: %s base <= 0" % p.get("agent_type"))
        return
    base, step, mx = e
    if lines is None:
        fire("worker_cap", "failopen: no transcript %s agent %s" % (p.get("agent_type"), aid[:12]))
        return
    sp = os.path.join(STATE, re.sub(r"[^\w.-]", "_", aid) + ".json")
    st = load_state(sp)
    n = last_prompt(lines)
    if st is None:
        want = ctx_from_prompt(first_prompt(path))
        start = min(want, mx) if want and want > 0 else base
        st = {"limit": start, "wrote": False, "said": [], "stopped": False}
        if n >= start:  # state lost mid-run: rebuild, never deny on this call
            lim = start
            while lim <= n and lim < mx:
                lim += step
            st["limit"] = min(lim, mx)
            st["wrote"] = is_write(p)
            save_state(sp, st)
            fire("worker_cap", "rebuild: %s %dK limit %dK agent %s" % (p.get("agent_type"), n // 1000, st["limit"] // 1000, aid[:12]))
            return
    if is_write(p) and not st.get("wrote"):
        st["wrote"] = True
        save_state(sp, st)
    lim = st["limit"]
    tag = "%s %dK/%dK agent %s" % (p["agent_type"], n // 1000, lim // 1000, aid[:12])
    if n >= lim and not st["stopped"]:
        # one decision per limit point
        if lim < mx and st.get("wrote"):
            new = min(lim + step, mx)
            fire("worker_cap", "extend: %s -> %dK" % (tag, new // 1000))
            st.update(limit=new, wrote=False, said=[])
            save_state(sp, st)
            emit("worker_cap: context %dK, limit raised %dK to %dK (max %dK). %s." % (n // 1000, lim // 1000, new // 1000, mx // 1000, CHECKPOINT))
            return
        st["stopped"] = True
    if n >= lim:
        save_state(sp, st)
        msg = ("worker_cap: context %dK, limit %dK reached%s. Checkpoint (done steps and exact next steps in your "
               "result file), then give the final reply with what is left." %
               (n // 1000, lim // 1000, " (max)" if lim >= mx else ", no work written since the last limit point"))
        tool, cmd = p.get("tool_name"), str((p.get("tool_input") or {}).get("command") or "")
        if tool in ("Write", "Edit") or (tool == "Bash" and ok_bash(cmd)):
            fire("worker_cap", "allow-final: %s %s" % (tool, tag))
            return
        fire("worker_cap", "deny: %s %s" % (tool, tag))
        emit(deny=msg)
        return
    for pct in reversed(MARKS):
        if n >= lim * pct:
            key = "%d" % round(pct * 100)
            if key not in st["said"]:
                st["said"] = sorted(set(st["said"]) | {k for k in ("60", "85") if k <= key})
                save_state(sp, st)
                fire("worker_cap", "warn%s: %s" % (key, tag))
                emit("worker_cap: %dK used, %dK left of %dK. The limit rises by %dK each time you reach it while you are writing results (max %dK): do not end early for context. %s." % (n // 1000, (lim - n) // 1000, lim // 1000, step // 1000, mx // 1000, CHECKPOINT))
            return
    if not os.path.exists(sp):
        save_state(sp, st)  # pin the start limit (ctx line read once)


def _slow(*_):
    raise TimeoutError("over %d s" % BUDGET_S)


if __name__ == "__main__":
    p = {}
    try:
        signal.signal(signal.SIGALRM, _slow)
        signal.alarm(BUDGET_S)
        p = json.load(sys.stdin)
        if not isinstance(p, dict):
            p = {}
        check(p)
    except BaseException as e:  # fail open, one line
        fire("worker_cap", "failopen: %s agent %s %s" % (type(e).__name__, str(p.get("agent_id") or "")[:12], str(e)[:80]))
    sys.exit(0)
