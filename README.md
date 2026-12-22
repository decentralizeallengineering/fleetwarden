![fleetwarden](docs/banner.webp)

# fleetwarden

**Guards for coding agents that run on their own.** Claude Code hooks against runaway deletes, kills, endless waits and runaway subagents, and a launcher for long sessions.

[![tests](https://img.shields.io/github/actions/workflow/status/decentralizeallengineering/fleetwarden/tests.yml?label=tests&labelColor=000000)](https://github.com/decentralizeallengineering/fleetwarden/actions) [![release](https://img.shields.io/github/v/release/decentralizeallengineering/fleetwarden?color=f0dfae&labelColor=000000)](https://github.com/decentralizeallengineering/fleetwarden/releases) [![python](https://img.shields.io/badge/python-3.9%2B-f0dfae?labelColor=000000)](https://github.com/decentralizeallengineering/fleetwarden#readme) [![license](https://img.shields.io/badge/license-Apache--2.0-f0dfae?labelColor=000000)](LICENSE)

![Ten shell commands and the verdict of the hooks: six dangerous ones stopped, four safe ones pass](docs/result.png)

## What is in it

| File | Hook event | Effect |
| --- | --- | --- |
| `hooks/rm_guard.py` | PreToolUse Bash | Denies `rm`/`rmdir` forms that can delete more than intended or stall on the built-in approval prompt: globs, unguarded `$var`, relative paths, `rm` inside `sh -c` or an `ssh` command, `xargs rm`, `find -exec rm`. Literal absolute paths and `"${VAR:?}"` pass. If the guard itself fails, it denies. |
| `hooks/wait_guard.py` | PreToolUse Bash | Blocks unbounded `until/while ... sleep` loops and `pgrep -f` patterns that match their own command line. |
| `hooks/protected_dir_guard.py` | PreToolUse Bash, Write, Edit | Makes one directory read-only except an allow list. |
| `hooks/protected_set_guard.py` | PreToolUse Bash | Blocks destructive commands (rm, mv-over, truncate, redirects, dd, mkfs, wipefs, zpool destroy, xargs/find/ssh/`sh -c` forms) that touch a configurable protected set, or a disk whose filesystem holds one. Complements `protected_dir_guard.py`, which protects a single tree from Write/Edit. |
| `hooks/rm_catastrophe_guard.py` | PreToolUse Bash | Narrow companion to `rm_guard.py`: blocks only recursive `rm` on `/`, `$HOME`, `~`, unguarded `$VAR`, or paths outside `$HOME` and the temp dirs. |
| `hooks/hang_guard.py` | PreToolUse Bash | Blocks `sleep` over 300 s, `tail -f`, `watch`, builtin `wait`, editors and pagers unless `timeout N` or background. Complements `wait_guard.py` (loops and self-matching `pgrep`). |
| `hooks/kill_guard.py` | PreToolUse Bash | Blocks `kill`/`pkill`/`killall` that resolve to pid 1, claude processes, the tmux server, sshd, systemd or unnamed qemu VMs. |
| `hooks/haiku_cap.py` | PreToolUse (all tools) | Denies further tool calls from a Haiku subagent once its prompt passes `HAIKU_CAP` tokens (default 85000) and orders it to answer. |
| `hooks/worker_cap.py` | PreToolUse (all tools) | A context limit per subagent that follows the work: it rises by a step each time the subagent reaches it with work written since the last limit, up to a maximum; a subagent that wrote nothing is told to checkpoint and finish. Limits per agent type in `hooks/worker_caps.json`; `ctx: 300K` in a brief sets the start for one run. |
| `hooks/hookrun` | launcher | Runs any hook above so that a broken one cannot stop the session. `python3 missing.py` exits 2, and exit 2 blocks the tool call, so one renamed file blocks every call. Under `hookrun` a helper hook that is missing or slow is skipped and logged; a guard that is missing or crashes blocks. |
| `hooks/rtk_widen.py` | PreToolUse Bash | Rewrites Bash commands through the `rtk` output filter when `rtk` is installed; no-op otherwise. |
| `hooks/hooklib.py` | helper | Fire log (`$HOOK_FIRES_LOG`, default `~/.claude/hook-fires.log`) and command-text cleaning shared by the hooks above. |
| `hooks/commit-msg-strip-trailers` | git commit-msg | Strips `Co-Authored-By:`, `Claude-Session:` and "Generated with" lines from commit messages. Install: `cp hooks/commit-msg-strip-trailers .git/hooks/commit-msg`. |
| `hooks/cadence_guard.py` | PreToolUse ScheduleWakeup, CronCreate | Raises wakeup delays to a floor of 900 s and refuses sub-hourly crons. |
| `hooks/_role.py` | helper | Session role from `$CLAUDE_ROLE`, else the transcript's project folder. |
| `bin/claude-session-up` | | Starts one long-lived session in a tmux socket from an env file. |
| `systemd/claude@.service` | | User unit template that runs the launcher. |

## Install

    mkdir -p ~/.claude/hooks ~/.local/bin ~/.config/systemd/user ~/.config/claude-sessions ~/.claude/agents
    cp leanagents/leanagents.py intentpin/intentpin.py hooks/*.py hooks/hookrun hooks/worker_caps.json ~/.claude/hooks/
    cp bin/claude-session-up ~/.local/bin/
    cp systemd/claude@.service ~/.config/systemd/user/
    cp leanagents/agents/*.md ~/.claude/agents/

Merge the `hooks` object from `examples/settings.hooks.json` into `~/.claude/settings.json`.

## Configure

All settings are environment variables with defaults; set them in the hook command or the session env file.

- `PROTECTED_DIR` (absolute path; unset disables the guard), `PROTECTED_DIR_ALLOW` (default `PROPOSALS.md,drafts/`), `PROTECTED_DIR_ADMIN` (roles allowed to edit).
- What `intentpin` injects: see [`intentpin/`](intentpin).
- `CADENCE_NO_WAKEUP_ROLES`, `CADENCE_OVERRIDE_FILE` (JSON `{"role": seconds}`), `TICK_POLICY` (optional executable printing `<seconds> <reason>`).
- Where `leanagents` routes: see [`leanagents/`](leanagents).
- `SUDO_GUARD_PROTECTED` (colon-separated paths) or `~/.config/fleetwarden/protected-paths` (one per line; defaults to `~/.ssh`, `~/.claude/projects`, `~/.claude/.credentials.json`), `SUDO_GUARD_NAMES` (file names protected anywhere), `SUDO_GUARD_APPEND_ONLY` (directory names where `>>` stays allowed), `SUDO_GUARD_LOG`; `RM_GUARD_ALLOWED` (extra roots for `rm_catastrophe_guard`); `HAIKU_CAP`; `HOOK_FIRES_LOG`.
- `WORKER_CAPS` (registry file), `WORKER_CAP_STATE` (state directory), `HOOKRUN_TIMEOUT` (seconds, default 30).
- `COST_STACK_OFF=1` disables `cadence_guard`.
- Sessions: copy `examples/session.env` to `~/.config/claude-sessions/NAME.env`, then `systemctl --user enable --now claude@NAME`.

An internal error in a hook never blocks a tool call, except in `rm_guard`. A missing hook file does, unless the hook is started through `hookrun`, as in the example settings; there, guards block when they are missing or crash.

## Example

    echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf build/*"}}' | python3 hooks/rm_guard.py

prints a `permissionDecision: deny` JSON with the rewrite advice. The newer guards block with exit code 2 and one stderr line:

    echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf ~"},"cwd":"/tmp"}' | python3 hooks/rm_catastrophe_guard.py; echo $?

prints the reason and `2`. Run the tests with `python3 -m pytest`.

## Also here

Each folder has its own README and tests.

| folder | what it does |
|---|---|
| [`usage-kit`](usage-kit) | One command installs a chosen set of these hooks, a status line with the 5-hour and 7-day meters, and spend per project. `uninstall.sh` takes it out again. |
| [`leanagents`](leanagents) | Sends default subagent calls to small-prompt agents and cheaper models. |
| [`intentpin`](intentpin) | Puts your own words into every session start and after every compaction, newest first. |
| [`hushwire`](hushwire) | Stops status-only and repeated messages between sessions; batches the rest. |
| [`trash30`](trash30) | A trash folder that empties itself after 30 days: where files go when `rm` is denied. |
| [`addonly`](addonly) | Put a file into a folder you only ever add to; never overwrites. |

## License

Apache-2.0, see `LICENSE` and `NOTICE`.
