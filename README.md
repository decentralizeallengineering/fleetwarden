![fleetwarden](docs/banner.gif)

# fleetwarden

Claude Code hooks that stop dangerous shell commands and endless waits.

Claude Code's own `permissions.deny` rules forbid a command by its pattern. Use them to forbid `rm` outright. Use these hooks to let `rm -rf /tmp/build` pass and stop `rm -rf ~`.

Python 3.9 or newer, no dependencies. Apache-2.0.

## Start with three

| Hook | Stops |
|---|---|
| `rm_guard.py` | `rm` on your home folder, `/` or a top-level folder, `rm -r` outside your home and the temp folders (`RM_GUARD_ALLOWED` adds roots), and `rm` with a wildcard, an unguarded variable or a relative path |
| `wait_guard.py` | `sleep` loops without an end, `pgrep -f` waits that match themselves, `sleep` over 300 s, and `tail -f`, `watch`, editors and pagers without `timeout` |
| `kill_guard.py` | `kill`, `pkill` and `killall` on pid 1, Claude Code, the tmux server, sshd or systemd |

    git clone https://github.com/decentralizeallengineering/fleetwarden && cd fleetwarden
    mkdir -p ~/.claude/hooks
    cp hooks/rm_guard.py hooks/wait_guard.py hooks/kill_guard.py hooks/hooklib.py ~/.claude/hooks/

Merge this into `~/.claude/settings.json` and start a new session:

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
  {"type": "command", "command": "python3 \"$HOME/.claude/hooks/rm_guard.py\""},
  {"type": "command", "command": "python3 \"$HOME/.claude/hooks/wait_guard.py\""},
  {"type": "command", "command": "python3 \"$HOME/.claude/hooks/kill_guard.py\""}
]}]}}
```

Each stop writes one line to `~/.claude/hook-fires.log`.

## Example

A hook reads the command as text. Nothing is executed:

    echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf ~"}}' | python3 hooks/rm_guard.py

It prints a JSON answer with `"permissionDecision": "deny"` and the reason. The number in the picture is these ten commands, given to the three hooks:

| Stopped | Passed |
|---|---|
| `rm -rf ~` | `rm -rf /tmp/build` |
| `rm -rf build/*` | `rm -rf "${DIR:?}/build"` |
| `rm -rf "$DIR"` | `timeout 60 tail -f server.log` |
| `until curl -s localhost; do sleep 5; done` | `git status` |
| `while pgrep -f server; do sleep 1; done` | |
| `kill -9 1` | |

## Limits

- The hooks read text; they are not a sandbox. `find -delete`, `git clean` or a Python script that deletes files passes.
- If you remove a hook file but keep its line in the settings, every Bash call is blocked. `hooks/hookrun`, used in the full set below, reports this and lets helper hooks pass.

## More hooks

| File in `hooks/` | Effect |
|---|---|
| `protected_set_guard.py` | Shell commands that would damage a list of paths: `SUDO_GUARD_PROTECTED`, or `~/.config/fleetwarden/protected-paths`. Also makes one folder, `PROTECTED_DIR`, read-only for Write, Edit and the shell, except `PROTECTED_DIR_ALLOW`. |
| `worker_cap.py` | A context limit per subagent that rises while it writes work: `worker_caps.json`. Haiku subagents stop at `HAIKU_CAP`, default 85000 tokens. |
| `cadence_guard.py` | Raises self-wakeups to at least 900 s and refuses crons more often than hourly. |
| `rtk_widen.py` | Sends more commands through the `rtk` output filter, if it is installed. |
| `commit-msg-strip-trailers` | A git hook, not a Claude Code hook: removes `Co-Authored-By:` and similar lines from commit messages. |

To install all of them, with the agents and the session launcher:

    mkdir -p ~/.claude/hooks ~/.local/bin ~/.config/systemd/user ~/.config/claude-sessions ~/.claude/agents
    cp leanagents/leanagents.py intentpin/intentpin.py hooks/*.py hooks/hookrun hooks/worker_caps.json ~/.claude/hooks/
    cp bin/claude-session-up ~/.local/bin/
    cp systemd/claude@.service ~/.config/systemd/user/
    cp -n leanagents/agents/*.md ~/.claude/agents/

`cp -n` keeps an agent of your own that has the same name; `diff leanagents/agents ~/.claude/agents` shows it. Then merge `examples/settings.hooks.json` into `~/.claude/settings.json`. The first lines of each file describe its other settings. Four old names (`hang_guard.py`, `rm_catastrophe_guard.py`, `protected_dir_guard.py`, `haiku_cap.py`) still work and name their replacement: see [`CHANGELOG.md`](CHANGELOG.md). For a long session in tmux that starts with your login, copy `examples/session.env` to `~/.config/claude-sessions/NAME.env` and run `systemctl --user enable --now claude@NAME`.

## Also here

| Folder | What it does |
|---|---|
| [`usage-kit`](usage-kit) | Instead of the steps above: one command installs the same three hooks and others, and a status line with the 5-hour and 7-day meters, which [pacekeeper](https://github.com/decentralizeallengineering/pacekeeper) saves and reports. `uninstall.sh` takes it out again. |
| [`leanagents`](leanagents) | Sends default subagent calls to small-prompt agents and cheaper models. |
| [`intentpin`](intentpin) | Puts your own words into every session start and after every compaction, newest first. |
| [`hushwire`](hushwire) | Stops status-only and repeated messages between sessions; batches the rest. |
| [`trash30`](trash30) | A trash folder that empties itself after 30 days: where files go when `rm` is denied. |
| [`addonly`](addonly) | Put a file into a folder you only ever add to; never overwrites. |

## Remove

First delete the lines that name `.claude/hooks/` from `~/.claude/settings.json`: a line without its file blocks every Bash call. Then delete the files:

    cd ~/.claude/hooks && rm ./rm_guard.py ./wait_guard.py ./kill_guard.py ./hooklib.py

After the full set, also the other files you copied: in `~/.claude/hooks`, `lean-build.md` and `lean-search.md` in `~/.claude/agents`, `~/.local/bin/claude-session-up` and `~/.config/systemd/user/claude@.service`. Stop a session first with `systemctl --user disable --now claude@NAME`. The log `~/.claude/hook-fires.log` stays until you delete it. `usage-kit` has its own `uninstall.sh`.

## Tests

    python3 -m pytest

## License

Apache-2.0, see `LICENSE` and `NOTICE`.
