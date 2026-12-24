#!/usr/bin/env bash
# usage-kit uninstaller. Removes the kit's entries from ~/.claude/settings.json (your own hooks
# stay), disables the login timer if the kit enabled it, and moves every file the kit installed
# into one folder, ~/.claude/usage-kit-removed-<time>. A file you changed stays. Nothing is deleted: check that folder,
# then delete it yourself when you are sure.
set -euo pipefail

CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
DEST="$CLAUDE_DIR/usage-kit"
SETTINGS="$CLAUDE_DIR/settings.json"
OUT="$CLAUDE_DIR/usage-kit-removed-$(date +%Y%m%d-%H%M%S)"
command -v jq >/dev/null 2>&1 || { echo "uninstall.sh: jq is required" >&2; exit 1; }

if [ -s "$SETTINGS" ]; then
  cp "$SETTINGS" "$SETTINGS.bak-usage-kit-$(date +%Y%m%d-%H%M%S)"
  # Written into the file, never moved over it: its mode, its owner and a link to it stay as they are.
  NEW=$(jq --arg d "$DEST/" '
    def ours: (.command // "") | contains($d) or endswith("# usage-kit");
    (if .hooks then
       .hooks |= (with_entries(.value |= (map(.hooks |= map(select(ours | not)))
                                          | map(select((.hooks | length) > 0))))
                  | with_entries(select((.value | length) > 0)))
     else . end)
    | if (.statusLine.command // "") | contains($d) then del(.statusLine) else . end
  ' "$SETTINGS")
  printf '%s\n' "$NEW" > "$SETTINGS"
  echo "settings cleaned: $SETTINGS"
fi

mkdir -p "$OUT"
if [ -f "$DEST/manifest.txt" ]; then
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    case "$f" in */claude-login-watch.timer)
      command -v systemctl >/dev/null 2>&1 && systemctl --user disable --now claude-login-watch.timer 2>/dev/null || true ;;
    esac
    was=$(awk -F '\t' -v p="$f" '$2 == p { s = $1 } END { print s }' "$DEST/sums.txt" 2>/dev/null || true)
    if [ -e "$f" ] && [ -n "$was" ] && [ "$was" != "$(cksum < "$f")" ]; then
      echo "KEPT: $f, you changed it"
    elif [ -e "$f" ]; then
      mkdir -p "$OUT$(dirname "$f")"
      mv "$f" "$OUT$f"; echo "moved: $f"
    fi
  done < "$DEST/manifest.txt"
fi
[ -d "$DEST" ] && mv "$DEST" "$OUT/usage-kit" && echo "moved: $DEST"
echo "done. Removed files are in $OUT (delete it when you are sure)."
echo "Restart open Claude Code sessions so they drop the hooks."
