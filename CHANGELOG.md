# Changelog

## 2026-12-23

Four hooks joined the hook that did half of the same job. The old file names still work, for one release: they print what replaced them. Copy all of `hooks/` when you update, then change the names in `~/.claude/settings.json`.

| Old name | Now in | What changes if you used only the second |
|---|---|---|
| `rm_catastrophe_guard.py` | `rm_guard.py` | `rm -r` on a path outside your home and the temp folders is denied. `RM_GUARD_ALLOWED=/srv:/data` allows more roots. |
| `hang_guard.py` | `wait_guard.py` | `sleep` over 300 s, and `tail -f`, `watch`, `wait`, editors and pagers without `timeout`, are blocked. |
| `protected_dir_guard.py` | `protected_set_guard.py` | Nothing, unless `PROTECTED_DIR` is set. Add `Write\|Edit\|NotebookEdit` to its matcher. |
| `haiku_cap.py` | `worker_cap.py` | Haiku subagents stop at 85000 tokens. `HAIKU_CAP` changes the number, `HAIKU_CAP=0` turns it off. |

- `usage-kit` now needs [pacekeeper](https://github.com/decentralizeallengineering/pacekeeper) for the usage log, the spend per project and the note to the model: `pipx install git+https://github.com/decentralizeallengineering/pacekeeper`, then run `install.sh` again. Without it the guards and the status line still work; the rest is off, and `install.sh` says so.
- The old names work for one release: `usage-resets` runs `pacekeeper resets` and continues your log, `cost-top` runs `pacekeeper cost`, `usage_nudge.py` runs `pacekeeper hook`.
- `~/.claude/usage-state.json` is no longer written. A script of yours that reads it should ask pacekeeper.
- `usage-kit`: a file you changed, such as `~/.claude/agents/lean-build.md`, is kept and named when you install again or uninstall. Before, your changes were lost.
- `rm_guard.py` stops `rm` on the home folder, `/` and top-level folders.
