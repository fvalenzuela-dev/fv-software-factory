#!/bin/bash
# Claude Code status line of the harness.
#
# Reads the session JSON that Claude Code sends on stdin and prints one line
# with: model, folder, git branch, context usage, session cost and the
# five-hour and seven-day rate limits with the time left until each reset.
# Requires jq.

input=$(cat)

readonly CRITICAL_THRESHOLD=90
readonly WARNING_THRESHOLD=70
readonly DAY_SECONDS=86400
readonly HOUR_SECONDS=3600
readonly MINUTE_SECONDS=60
readonly RESET_REACHED_TEXT="ya"
readonly MISSING_TEXT="—"

readonly CYAN='\033[36m'
readonly GREEN='\033[32m'
readonly YELLOW='\033[33m'
readonly RED='\033[31m'
readonly MAGENTA='\033[35m'
readonly BLUE='\033[34m'
readonly DIM='\033[2m'
readonly RESET='\033[0m'
readonly SEPARATOR="${DIM} │ ${RESET}"

MODEL=$(echo "$input" | jq -r '.model.display_name // "Claude"')
DIR=$(echo "$input" | jq -r '.workspace.current_dir // .cwd // "."')
PCT=$(echo "$input" | jq -r '.context_window.used_percentage // 0' | cut -d. -f1)
COST=$(echo "$input" | jq -r '.cost.total_cost_usd // 0')
H5=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
H5_RESET=$(echo "$input" | jq -r '.rate_limits.five_hour.resets_at // empty')
D7=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
D7_RESET=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')
[ -z "$PCT" ] && PCT=0

# Print the color for a usage percentage: red when critical, yellow when high.
color_for() {
  if [ "$1" -ge "$CRITICAL_THRESHOLD" ]; then printf '%s' "$RED"
  elif [ "$1" -ge "$WARNING_THRESHOLD" ]; then printf '%s' "$YELLOW"
  else printf '%s' "$GREEN"; fi
}

# Print the time left until an epoch as "3d 4h", "2h 13m" or "25m".
format_remaining() {
  local diff=$(( $1 - $(date +%s) ))
  if [ "$diff" -le 0 ]; then
    echo "$RESET_REACHED_TEXT"
    return
  fi
  local days=$((diff / DAY_SECONDS))
  local hours=$(((diff % DAY_SECONDS) / HOUR_SECONDS))
  local minutes=$(((diff % HOUR_SECONDS) / MINUTE_SECONDS))
  if [ "$days" -gt 0 ]; then echo "${days}d ${hours}h"
  elif [ "$hours" -gt 0 ]; then echo "${hours}h ${minutes}m"
  else echo "${minutes}m"; fi
}

# Print a rate limit segment (percentage and time to reset), or a dash if absent.
format_limit() {
  local used=$1 resets_at=$2
  if [ -z "$used" ]; then
    printf '%s' "${DIM}${MISSING_TEXT}${RESET}"
    return
  fi
  local rounded
  rounded=$(printf '%.0f' "$used")
  printf '%s' "$(color_for "$rounded")${rounded}%${RESET} ${DIM}↻ $(format_remaining "$resets_at")${RESET}"
}

BRANCH=$(git -C "$DIR" branch --show-current 2>/dev/null)
[ -z "$BRANCH" ] && BRANCH=$(git -C "$DIR" rev-parse --short HEAD 2>/dev/null)
[ -z "$BRANCH" ] && BRANCH="$MISSING_TEXT"

OUT="${MAGENTA}✨ ${MODEL}${RESET}"
OUT="${OUT}${SEPARATOR}${CYAN}📁 ${DIR##*/}${RESET}"
OUT="${OUT}${SEPARATOR}${BLUE}🌿 ${BRANCH}${RESET}"
OUT="${OUT}${SEPARATOR}$(color_for "$PCT")🧠 ${PCT}%${RESET}"
OUT="${OUT}${SEPARATOR}${YELLOW}💰 \$$(printf '%.2f' "$COST")${RESET}"
OUT="${OUT}${SEPARATOR}⏳ 5h $(format_limit "$H5" "$H5_RESET")"
OUT="${OUT}${SEPARATOR}📅 7d $(format_limit "$D7" "$D7_RESET")"

echo -e "$OUT"
