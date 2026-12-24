#!/usr/bin/env python3
"""PreToolUse Bash hook: block shell waits that can hang forever.
Rule 1: pgrep/pkill -f whose pattern self-matches the bash command line (no [x] bracket trick).
Rule 2: until/while loop containing sleep with no bound (timeout, counter, seq, $SECONDS, date deadline, break).
Rule 3: sleep over 300 s, tail -f, watch, builtin wait, interactive editors and pagers, top without -b, unless the
command carries `timeout N`. Words inside quotes and heredocs do not count.
run_in_background skips rules 2 and 3. Block = exit 2 + one-line stderr. Any internal error = exit 0."""
import sys, json, re, os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import POS, fire, strip_quotes  # noqa: E402

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
PG = re.compile(r"""\b(pgrep|pkill)\b((?:\s+-[A-Za-z0-9]+)*)\s+(?:--\s+)?("[^"]*"|'[^']*'|[^\s;&|)<>]+)""")
LOOP = re.compile(r"""(?:^|[;&|(){\n]|\bthen\b|\bdo\b|\belse\b|-c\s+['"]|\$\()\s*(until|while)\b""")
BOUND = [
    re.compile(r"\btimeout\s+(?:-\S+\s+)*\d"),
    re.compile(r"\$\{?SECONDS\b"),
    re.compile(r"\bseq\s+\d"),
    re.compile(r"\{\d+\.\.\d+\}"),
    re.compile(r"\bdate\s+\+?%?s|\bdate\s+-d|\$\(date\b|`date\b"),
    re.compile(r"\bbreak\b"),
    re.compile(r"\bkill\s+-0\b"),
    re.compile(r"\(\(\s*\+*\w+\s*\+\+|\+\+\s*\w+|\w+\s*\+=|\w+\+\+|\$\(\(\s*\w+\s*\+\s*\d|\blet\b"),
    re.compile(r"\s-(?:lt|le|gt|ge)\s"),
    re.compile(r"\bfor\s*\(\("),
]

def strip_heredocs(cmd):
    return HEREDOC.sub("", cmd)

def rule1(cmd, in_loop):
    for m in PG.finditer(cmd):
        tool, flags, pat = m.group(1), m.group(2), m.group(3)
        if not re.search(r"-\w*f", flags or ""):
            continue
        p = pat.strip("'\"")
        if not p or "[" in p and "]" in p:
            continue
        # self-match matters when result gates a wait (loop/condition) or pkill would kill own shell
        occurrences = cmd.count(p)
        gated = in_loop or bool(re.search(r"(?:\b(?:until|while)\b|!)\s*$", cmd[:m.start()])) 
        if tool == "pkill" and occurrences >= 1 and re.search(r"\bpkill\b", cmd) and occurrences >= 2:
            return ("pkill -f %r also appears in this command line, so it kills its own shell: use the bracket trick "
                    "(pkill -f '[%s]%s'), or kill by PID" % (p, p[:1], p[1:]))
        if tool == "pgrep" and gated:
            return ("pgrep -f %r matches this bash command line itself and never goes false: wait on a PID with "
                    "`while kill -0 PID`, on a file, or use the bracket trick '[%s]%s'" % (p, p[:1], p[1:]))
    return None

EDITORS = r"(?:vim|vi|nvim|nano|emacs|pico|less|more|htop)"


def secs(tok):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", tok)
    if not m:
        return 0
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def hang(cmd, background):
    c = strip_quotes(cmd)
    bounded = re.search(r"\btimeout\s+(?:-\S+\s+)*\d", c)
    for m in re.finditer(POS + r"sleep((?:\s+[\d.]+[smhd]?)+)", c):
        total = sum(secs(t) for t in m.group(1).split())
        if total > 300 and not background:
            return "sleep %ds blocks the turn longer than 300 s; use run_in_background or a bounded loop" % total
    if background or bounded:
        return None
    if re.search(POS + r"tail\b[^;&|\n]*?\s(?:-[A-Za-z]*[fF][A-Za-z]*|--follow\b)", c):
        return "tail -f never returns; use `timeout N tail -f ...`, or read the last lines with tail -n"
    if re.search(POS + r"watch\b", c):
        return "watch never returns; run the command once, or `timeout N watch ...`"
    if re.search(POS + r"wait\b(?!-)", c):
        return "bare `wait` has no timeout; wait on a PID with `timeout N tail --pid=PID -f /dev/null` or poll with a bound"
    if re.search(POS + EDITORS + r"\b", c):
        return "interactive editor/pager has no tty here; use cat, sed -n, head or Read/Edit tools"
    for m in re.finditer(POS + r"top\b([^;&|\n]*)", c):
        if not re.search(r"\s-[A-Za-z]*b", m.group(1)):
            return "`top` without -b is interactive; use `top -b -n 1`"
    return None

def decide(cmd, background=False):
    return loops(cmd, background) or (hang(cmd, background) if isinstance(cmd, str) else None)

def loops(cmd, background=False):
    if not cmd or not isinstance(cmd, str):
        return None
    c = strip_heredocs(cmd)
    loop = LOOP.search(c) is not None
    r = rule1(c, loop and "sleep" in c)
    if r:
        return r
    if background or not loop or not re.search(r"\bsleep\b", c):
        return None
    if any(b.search(c) for b in BOUND):
        return None
    return ("unbounded until/while-sleep loop can hang the turn forever: wrap it as `timeout 600 bash -c '...'` "
            "or add a counter (for i in $(seq 1 120); do ... && break; sleep 5; done)")

def main():
    try:
        d = json.load(sys.stdin)
        if d.get("tool_name") not in (None, "Bash"):
            return 0
        ti = d.get("tool_input") or {}
        why = decide(ti.get("command", ""), bool(ti.get("run_in_background")))
    except Exception:
        return 0
    if why:
        fire("wait_guard", "block: " + why)
        sys.stderr.write("wait_guard: " + why.replace("\n", " ") + "\n")
        return 2
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
