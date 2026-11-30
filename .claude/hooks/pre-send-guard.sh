#!/usr/bin/env bash
# PreToolUse hook on any Gmail SEND tool — the autopilot safety latch.
#
# RAHU drafts by default and NEVER auto-sends. We DENY every send and tell the agent to
# leave a draft instead. Creating .claude/memory/AUTOSEND_ENABLED only downgrades the deny
# to an "ask": each send still needs a human click. This keeps "never auto-send" true even
# if someone widens permissions by mistake. (This hook never returns "allow".)
#
# FAIL-CLOSED BY DESIGN: this script must ALWAYS print a decision. It deliberately uses
# only bash builtins — no python3, no jq. It previously shelled out to python3 under
# `set -e`, so on a machine without python3 it exited non-zero printing NOTHING, and the
# send fell through to normal permissioning. A safety latch that needs an interpreter to
# say "no" is not a safety latch. Do not reintroduce that dependency.
set -uo pipefail   # NOTE: no `-e` — a non-zero builtin must never abort before we print.

cd "$(dirname "$0")/.." || true   # -> .claude/

emit() {  # $1 = permissionDecision, $2 = reason
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"%s","permissionDecisionReason":"%s"}}\n' "$1" "$2"
}

if [ -f "memory/AUTOSEND_ENABLED" ]; then
  emit "ask" "AUTOSEND_ENABLED present — each send still needs your confirmation."
else
  emit "deny" "RAHU safety latch: sending is disabled. Save a Gmail draft for review instead. To be asked per send instead of denied, create .claude/memory/AUTOSEND_ENABLED."
fi
exit 0
