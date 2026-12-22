#!/bin/sh
# usage-kit status line for Claude Code. Needs jq.
#
# Line 1: model, effort, current directory.
# Line 2: context window: the harness's own used_percentage, plus tokens held now and this session.
# Line 3: plan meters (5h and 7d) with time to reset, then session cost and minutes.
#
# Side effect, on purpose: the 5h/7d numbers (`rate_limits`) reach only this script's stdin and
# are written nowhere else. So each refresh saves them to ~/.claude/usage-state.json, which
# usage-resets and the usage_nudge hook read. Several sessions share that file: per meter, a
# later resets_at wins, and in the same window the higher percentage wins (usage only rises
# within a window). The snapshot step is best effort and never changes the printed line.
_IN=$(cat)
_US="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/usage-state.json"
_OLD=$(cat "$_US" 2>/dev/null); [ -n "$_OLD" ] || _OLD='{}'
printf '%s' "$_IN" | jq -ce --argjson o "$_OLD" '
  def pick($n; $o): if $o == null then $n elif $n == null then $o
    elif ($n.resets_at // 0) > ($o.resets_at // 0) then $n
    elif ($n.resets_at // 0) < ($o.resets_at // 0) then $o
    elif ($n.used_percentage // 0) >= ($o.used_percentage // 0) then $n else $o end;
  select(.rate_limits.five_hour != null)
  | {rate_limits: {five_hour: pick(.rate_limits.five_hour; $o.rate_limits.five_hour),
                   seven_day: pick(.rate_limits.seven_day; $o.rate_limits.seven_day)},
     model: .model.id, captured_at: now}' > "$_US.tmp.$$" 2>/dev/null \
  && mv -f "$_US.tmp.$$" "$_US" 2>/dev/null
[ -f "$_US.tmp.$$" ] && mv -f "$_US.tmp.$$" "$_US.last-failed" 2>/dev/null
printf '%s' "$_IN" | exec jq -r '
  def bar($p; $w): (($p * $w / 100) | floor) as $f
    | (("█" * $f) // "") + (("░" * ($w - $f)) // "");
  def hue($p): if $p >= 90 then "\u001b[31m" elif $p >= 70 then "\u001b[33m" else "\u001b[32m" end;
  def left($s): ($s - now | floor) as $r
    | if   $r <= 0     then "0m"
      elif $r >= 86400 then "\($r / 86400 | floor)d\($r % 86400 / 3600 | floor)h"
      elif $r >= 3600  then "\($r / 3600 | floor)h\($r % 3600 / 60 | floor)m"
      else                  "\($r / 60 | floor)m" end;
  def limit($n): (.used_percentage | floor) as $p
    | "\u001b[2m\($n)\u001b[0m \(hue($p))\(bar($p; 8))\u001b[0m \($p)%"
      + (if .resets_at then " \u001b[2m~\(left(.resets_at))\u001b[0m" else "" end);

  .context_window as $w
  | ($w.used_percentage // 0 | floor) as $ctx
  | ($w.current_usage // {}) as $now
  | (($now.input_tokens // 0) + ($now.cache_read_input_tokens // 0)
     + ($now.cache_creation_input_tokens // 0)) as $held
  | (($w.total_input_tokens // 0) + ($w.total_output_tokens // 0)) as $ever
  | ((.cost.total_cost_usd // 0) * 100 | round) as $cents
  | ([(.rate_limits.five_hour // empty | limit("5h")),
      (.rate_limits.seven_day // empty | limit("7d"))] | join("   ")) as $limits
  |
  "\u001b[36m\(.model.display_name // "?")\u001b[0m"
    + (if .effort.level then "\u001b[2m/\(.effort.level)\u001b[0m" else "" end)
    + "  \u001b[34m\(.workspace.current_dir // .cwd // "" | split("/") | last)\u001b[0m",

  "\u001b[2mctx\u001b[0m \(hue($ctx))\(bar($ctx; 16))\u001b[0m \($ctx)% "
    + "\u001b[2m\($held / 1000 | floor)k held  \($ever / 1000 | floor)k this session\u001b[0m",

  (if ($limits | length) > 0 then $limits
   else "\u001b[2m5h/7d: n/a until first reply\u001b[0m" end)
    + "   \u001b[2m$\($cents / 100 | floor).\("0\($cents % 100)" | .[-2:])"
    + "  \((.cost.total_duration_ms // 0) / 60000 | floor)m\u001b[0m"
'
