#!/usr/bin/env bash
# usage-kit installer. Safe to run more than once.
#   ./install.sh                     install hooks, status line, tools and agents
#   ./install.sh --with-login-timer  also enable the claude-login-watch systemd user timer
# It never overwrites a file you already have or have changed (it keeps it and says so), and it merges
# ~/.claude/settings.json with jq: your existing hooks stay, the kit's hooks are added once.
# A backup of settings.json is written next to it before any change.
set -euo pipefail

KIT=$(cd "$(dirname "$0")" && pwd)
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
DEST="$CLAUDE_DIR/usage-kit"
BIN="$HOME/.local/bin"
SETTINGS="$CLAUDE_DIR/settings.json"
TIMER=0
for a in "$@"; do
  case "$a" in
    --with-login-timer) TIMER=1 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $a" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null 2>&1 || { echo "install.sh: $1 is required ($2)" >&2; exit 1; }; }
need jq "apt install jq, brew install jq"
need python3 "Python 3.9 or newer"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "install.sh: python3 must be 3.9 or newer" >&2; exit 1; }
if command -v claude >/dev/null 2>&1; then
  echo "found: $(claude --version 2>/dev/null | head -1)"
else
  echo "note: the claude command is not on PATH; the kit installs anyway"
fi

PACEKEEPER=$(command -v pacekeeper || true)
[ -n "$PACEKEEPER" ] || [ ! -x "$BIN/pacekeeper" ] || PACEKEEPER="$BIN/pacekeeper"
[ -n "$PACEKEEPER" ] || echo "note: pacekeeper not found, so usage is shown but not saved and the usage note is off." \
  "Install it, then run this again: pipx install git+https://github.com/decentralizeallengineering/pacekeeper"

mkdir -p "$DEST/hooks" "$BIN" "$CLAUDE_DIR/agents"
MANIFEST="$DEST/manifest.txt"
touch "$MANIFEST"
SUMS="$DEST/sums.txt"   # "checksum size<TAB>path" of each file as installed; the last line of a path counts
touch "$SUMS"
sum() { cksum < "$1"; }
installed_sum() { awk -F '\t' -v p="$1" '$2 == p { s = $1 } END { print s }' "$SUMS"; }
ours() { [ "$(installed_sum "$1")" = "$(sum "$1")" ] || { [ -z "$(installed_sum "$1")" ] && grep -qxF "$(sum "$1")	$(basename "$1")" "$KIT/shipped-sums.txt"; }; }
remember() { grep -qxF "$1" "$MANIFEST" || echo "$1" >> "$MANIFEST"; }

# 1. Hooks and status line live inside the kit's own folder: always refreshed.
for h in rm_guard kill_guard wait_guard rtk_widen cadence_guard hooklib _role; do cp "$KIT/../hooks/$h.py" "$DEST/hooks/"; done
cp "$KIT/../leanagents/leanagents.py" "$KIT"/hooks/*.py "$DEST/hooks/"
cp "$KIT/statusline.sh" "$DEST/statusline.sh"
chmod +x "$DEST"/hooks/*.py "$DEST/statusline.sh"
echo "hooks copied to $DEST/hooks"

# 2. Tools and agents go to shared folders: copy only when absent or already ours.
place() {   # place SRC DST
  if [ -e "$2" ] || [ -L "$2" ]; then
    if ! grep -qxF "$2" "$MANIFEST"; then
      echo "skipped (you already have it): $2"
      return
    fi
    if ! cmp -s "$1" "$2" && ! ours "$2"; then
      echo "KEPT, not updated: $2 is not as the kit installed it."
      echo "  Compare: diff \"$2\" \"$1\""
      return
    fi
  fi
  cp "$1" "$2"; chmod +x "$2" 2>/dev/null || true; remember "$2"; echo "installed: $2"
  printf '%s\t%s\n' "$(sum "$2")" "$2" >> "$SUMS"
}
for t in "$KIT"/bin/*; do [ -f "$t" ] || continue; place "$t" "$BIN/$(basename "$t")"; done
for f in "$KIT"/../leanagents/agents/*.md; do place "$f" "$CLAUDE_DIR/agents/$(basename "$f")"; done

# 3. Merge settings.json.
[ -s "$SETTINGS" ] || (umask 077; echo '{}' > "$SETTINGS")   # it can hold keys: private
jq -e 'type == "object"' "$SETTINGS" >/dev/null || { echo "install.sh: $SETTINGS is not a JSON object; fix it first" >&2; exit 1; }
cp "$SETTINGS" "$SETTINGS.bak-usage-kit-$(date +%Y%m%d-%H%M%S)"

hook() { printf 'python3 "%s/hooks/%s"' "$DEST" "$1"; }
RTK_ENTRY='[]'
if command -v rtk >/dev/null 2>&1; then
  RTK_ENTRY=$(jq -nc --arg c "$(hook rtk_widen.py)" '[{matcher: "Bash", hooks: [{type: "command", command: $c, timeout: 10}]}]')
  echo "rtk found: rtk_widen enabled"
else
  echo "rtk not found: rtk_widen left off (install rtk and rerun to enable it)"
fi
KIT_HOOKS=$(jq -nc \
  --arg rm "$(hook rm_guard.py)" --arg kill "$(hook kill_guard.py)" --arg wait "$(hook wait_guard.py)" \
  --arg lean "$(hook leanagents.py) hook" --arg cad "$(hook cadence_guard.py)" --arg nudge "${PACEKEEPER:+\"$PACEKEEPER\" hook # usage-kit}" \
  --argjson rtk "$RTK_ENTRY" '
  def entry($m; $c): {matcher: $m, hooks: [{type: "command", command: $c, timeout: 5}]};
  { PreToolUse: ([entry("Bash"; $rm), entry("Bash"; $kill), entry("Bash"; $wait)] + $rtk
                 + [entry("Agent|Task"; $lean), entry("ScheduleWakeup|CronCreate"; $cad)]),
    UserPromptSubmit: (if $nudge == "" then [] else [{hooks: [{type: "command", command: $nudge, timeout: 5}]}] end) }')

# Written into the file, never moved over it: its mode, its owner and a link to it stay as they are.
NEW=$(jq --argjson kit "$KIT_HOOKS" --arg sl "$DEST/statusline.sh" '
  (.hooks // {}) as $old
  | ([$old[]?[]?.hooks[]?.command]) as $have
  | ([$have[] | select(contains("usage_nudge.py") or test("pacekeeper\"? hook"))] | length > 0) as $noted
  | (if $noted then ($kit | .UserPromptSubmit = []) else $kit end | with_entries(select(.value | length > 0))) as $kit
  | .hooks = (reduce ($kit | to_entries[]) as $e ($old;
        .[$e.key] = ((.[$e.key] // []) + [$e.value[] | select(.hooks[0].command as $c | ($have | index($c)) | not)])))
  | if .statusLine == null then .statusLine = {type: "command", command: $sl, padding: 1, refreshInterval: 30} else . end
' "$SETTINGS")
printf '%s\n' "$NEW" > "$SETTINGS"
echo "settings merged: $SETTINGS"
if [ "$(jq -r '.statusLine.command // ""' "$SETTINGS")" != "$DEST/statusline.sh" ]; then
  echo "note: you already have a status line, so it was kept. To save the 5h/7d"
  echo "      meters, pass its input to \`pacekeeper statusline --quiet\` too. See README, 'Status line'."
fi

# 4. Optional login watch timer.
if [ "$TIMER" = 1 ]; then
  if command -v systemctl >/dev/null 2>&1; then
    U="$HOME/.config/systemd/user"; mkdir -p "$U"
    for u in claude-login-watch.service claude-login-watch.timer; do place "$KIT/systemd/$u" "$U/$u"; done
    systemctl --user daemon-reload && systemctl --user enable --now claude-login-watch.timer \
      && echo "timer enabled: claude-login-watch.timer"
  else
    echo "no systemctl: add '*/2 * * * * $BIN/claude-login-watch' to crontab -e instead"
  fi
fi

case ":$PATH:" in *":$BIN:"*) ;; *) echo "note: add $BIN to PATH to run the kit's tools" ;; esac
echo "done. Restart open Claude Code sessions so they load the hooks."
