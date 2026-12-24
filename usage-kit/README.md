# usage-kit

Hooks and small tools for one person running Claude Code on a subscription plan. They do two things:

1. **Usage awareness.** See the plan's 5-hour and 7-day meters in the status line. Saving them, the log, spend per project and the note to the model are done by [pacekeeper](https://github.com/decentralizeallengineering/pacekeeper), which the kit calls.
2. **Safety and thrift.** Stop the agent from deleting by wildcard, killing processes by name, or hanging in endless wait loops. Send cheap subagents by default, and stop it from waking itself every minute.

Everything is plain Python 3 and shell. Nothing reads your login token or calls the network.

## Requirements

- Claude Code 2.1 or newer. The status line must receive `rate_limits`, which subscription plans (Pro, Max) get. With an API key there are no 5h/7d meters, and the meter parts stay empty.
- `jq` 1.6 or newer.
- `python3` 3.9 or newer.
- [`pacekeeper`](https://github.com/decentralizeallengineering/pacekeeper) is needed for everything about usage except the status line itself. Without it the guards and the status line work, and `install.sh` says what is missing.
- Linux or macOS with bash. `systemd` only for the optional login timer.
- Optional: `rtk` (Rust Token Killer) on PATH, for the `rtk_widen` hook.

## 5-minute quick start

```sh
pipx install git+https://github.com/decentralizeallengineering/pacekeeper
git clone https://github.com/decentralizeallengineering/fleetwarden.git
cd fleetwarden/usage-kit
./install.sh                 # add --with-login-timer for the login alarm
export PATH="$HOME/.local/bin:$PATH"   # if install.sh said so; add it to your shell profile
```

Then:

1. Restart any open Claude Code session and send one message. The status line now shows three lines, and the third has `5h` and `7d` bars.
2. In a terminal, run `pacekeeper usage`. You see both meters, their reset times and your pace.
3. Run `pacekeeper cost` to see the last 24 hours of tokens by project.
4. Ask the agent to run `rm -rf ./build/*`. It is denied with a reason, and `~/.claude/hook-fires.log` gets one line.

To remove everything: `./uninstall.sh`. See "Uninstall" below.

## What install.sh changes

- Copies the hooks and `statusline.sh` to `~/.claude/usage-kit/`.
- Copies `usage-resets`, `cost-top` and `claude-login-watch` to `~/.local/bin/`, and the agent files `lean-build.md` and `lean-search.md` to `~/.claude/agents/`. A file you already have, or have changed since, is kept and named, never overwritten. The folder `~/.claude/usage-kit/` is the kit's own and is written again at each install.
- Merges `~/.claude/settings.json` with `jq`. Your settings and hooks stay; the kit's hooks are added once, so running it again adds nothing. A backup `settings.json.bak-usage-kit-<time>` is written first.
- The settings file keeps its mode, its owner and, if it is a link, the link. Versions before 23 December 2026 made it readable for every user of the machine (mode 644). If you installed one, run `chmod 600 ~/.claude/settings.json*`, and set up a linked file again.
- Sets `statusLine` only if you have none. If you have one, it is kept: see "Status line".
- `--with-login-timer` installs and enables a systemd user timer for `claude-login-watch`.

## The hooks

| Hook | Event | What it does |
|---|---|---|
| `rm_guard.py` | PreToolUse, Bash | Denies `rm`/`rmdir` on the home folder, `/` or a top-level folder, and with globs, unguarded `$VAR`, `$(...)`, relative paths, `sh -c`/`eval` wrapping, `xargs rm`, `find -exec rm`, and `rm -r` outside your home and the temp folders (`RM_GUARD_ALLOWED` adds roots). Allows other literal absolute paths and `"${VAR:?}"`. If the guard itself fails, it denies (fail closed). |
| `kill_guard.py` | PreToolUse, Bash | Blocks `kill`, `pkill` and `killall` that would hit pid 1, a claude process, the tmux server, sshd, systemd or an unnamed VM. |
| `wait_guard.py` | PreToolUse, Bash | Blocks `until`/`while` loops with `sleep` and no bound (timeout, counter, deadline, break), and `pgrep -f` waits that match their own shell. Also `sleep` over 300 s, and `tail -f`, `watch`, editors and pagers without `timeout`. Background commands may wait. |
| `rtk_widen.py` | PreToolUse, Bash | Only if `rtk` is installed. Rewrites more commands to their `rtk` compact form than rtk's own hook does. Fewer tokens read per command. |
| `leanagents.py` | PreToolUse, Agent | A subagent with no type or `general-purpose` becomes `lean-build` (if the prompt asks for a change) or `lean-search` (read only). These have a small prompt; `lean-build` uses Sonnet, `lean-search` Haiku. Analysis prompts get Sonnet. Prompts that need the web, MCP, skills or a browser are left alone. |
| `cadence_guard.py` | PreToolUse, ScheduleWakeup / CronCreate | The cadence floor. Raises a self-wakeup delay to at least 900 s and denies crons that fire more often than hourly. Each wakeup is a full turn over the whole context. |
| `pacekeeper hook` | UserPromptSubmit | Tells the model to wind down at 5h >= 80% and 95%, and to take small steps at 7d >= 90%. Thresholds: `tiers` and `week` in pacekeeper's `config.json`. If you already have `usage_nudge.py` or `pacekeeper hook` in your settings, nothing is added. |

The guards (`rm`, `kill`, `wait`) and `rtk_widen` append one line to `~/.claude/hook-fires.log` each time they act. Read it after a month. A guard that never fired, or only fired on harmless commands, is a candidate to remove.

Settings by environment variable: `LEANAGENTS_OFF=1` turns off `leanagents`, `COST_STACK_OFF=1` turns off `cadence_guard`.

## How to read usage and resets

The plan has two meters. The **5h** meter covers a rolling 5-hour window that starts with your first message after a reset. The **7d** meter covers a week. Each has a reset time. The status line shows both:

```
Sonnet/high  my-project
ctx ██████░░░░░░░░░░ 42% 81k held  209k this session
5h ██████░░ 83% ~1h29m   7d ███░░░░░ 41% ~3d11h   $1.23  10m
```

- `ctx`: how full this session's context window is. `held` is what is in the window now; `this session` is everything sent and received.
- `5h 83% ~1h29m`: 83% of the 5-hour allowance is used; it resets in 1 hour 29 minutes. Green below 70, yellow to 90, red above.
- `$1.23 10m`: what this session would cost at API prices, and its length. On a plan this is a size guide, not a bill.

Only the status line receives the meter numbers. `statusline.sh` hands them to pacekeeper at each refresh (every 30 s). With no session open, the numbers age; `pacekeeper usage` prints the age.

Three old names stay for one release and say what replaced them:

| Old name | Now |
|---|---|
| `usage-resets` | `pacekeeper resets`. A log you already have in `~/.claude/usage-kit` is continued there. |
| `cost-top [hours] [--sessions]` | `pacekeeper cost [hours] [--by session]` |
| `usage_nudge.py` | `pacekeeper hook`. The old `USAGE_KIT_*` variables still work through the old name only. |

`~/.claude/usage-state.json` is no longer written; pacekeeper keeps its own snapshot.

- `claude-login-watch` writes `LOGIN EXPIRED` to `~/.claude/usage-kit/alarms.log` (and a `wall` message) when sessions start failing on an expired login. It does not log you in again: run `claude /login`.

Pace rule of thumb: divide the 7d percentage by the days gone in the week. If it runs above about 14% a day, the week runs out early. The meters are ceilings, not targets: an unused allowance is fine.

## Status line

If you had your own status line, install kept it, and pacekeeper has no data. Either set the kit's line in `~/.claude/settings.json`:

```json
"statusLine": {"type": "command", "command": "~/.claude/usage-kit/statusline.sh", "padding": 1, "refreshInterval": 30}
```

or pass the input of yours to `pacekeeper statusline --quiet` as well.

## Uninstall

`./uninstall.sh` removes only the kit's entries from `settings.json` (your own hooks stay; a backup is written first). It disables the login timer if the kit enabled it. It moves every file the kit installed into `~/.claude/usage-kit-removed-<time>/`; an agent file you changed stays. It deletes nothing. Look in that folder, then delete it yourself.

Remove the kit only this way: if you delete `~/.claude/usage-kit/` by hand, the settings still name its hooks and every Bash call is blocked. `./uninstall.sh` then takes them out of the settings.

What stays: `pacekeeper` and its data, `~/.claude/hook-fires.log`, an old `~/.claude/usage-state.json` and the backups `~/.claude/settings.json.bak-usage-kit-*`. The settings hold what they held before, but `jq` may have changed spacing and dropped an empty hook list.

## Tested

On Linux with Claude Code 2.1, jq 1.7 and Python 3.12, against a throwaway `HOME` that already had its own hooks, settings and a `lean-search` agent. Install ran twice with no duplicate entries and kept the user's own agent. Uninstall gave `settings.json` its former content back. The tests did not cover macOS or the systemd timer.
