#!/usr/bin/env bash
# SessionStart hook — inject a COMPACT digest of the RAHU memory profile so agents
# start context-aware for almost no tokens. We inject counts + a few top voice/labelmap
# facts, NOT the whole store (that would defeat the token-efficiency goal).
set -uo pipefail   # no -e: a failing helper must never stop us printing a decision
cd "$(dirname "$0")/.." || { echo '{}'; exit 0; }

# No usable python3 (e.g. only the Windows Store stub) -> inject nothing rather than die.
PY=python3
"$PY" -c 'import sys' >/dev/null 2>&1 || { echo '{}'; exit 0; }

STORE="memory/store.py"
[ -f "$STORE" ] || { echo '{}'; exit 0; }

# Multi-account mode: list the teams only. A voice/labelmap digest here would blend one
# account's profile into every session, so per-account facts are recalled per run instead.
# Same test as account-guard.sh: store.py uses the Windows profile dir, Git Bash $HOME can
# differ, and an empty registry ({}) is single-account mode.
multi=0
for base in "${HOME:-}" "${USERPROFILE:-}"; do
  [ -n "$base" ] && [ -f "$base/.rahu/accounts.json" ] || continue
  body="$(<"$base/.rahu/accounts.json")" || continue
  case "$body" in *@*) multi=1; break ;; esac
done
if [ "$multi" = 1 ]; then
  ACCTS="$("$PY" "$STORE" accounts list 2>/dev/null || echo '{}')"
  CTX="RAHU multi-account mode — one isolated team per Google account: ${ACCTS}
Every RAHU command takes the account first (e.g. /label work 1d, /briefing personal) or \`all\`
to run each account separately. Never mix accounts: Google calls carry that account's
user_google_email, memory calls carry --account <name>."
  "$PY" - "$CTX" <<'PY'
import json,sys
print(json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":sys.argv[1]}}))
PY
  exit 0
fi

STATS="$("$PY" "$STORE" stats 2>/dev/null || echo '{}')"
# The label scheme + the headline voice facts — the things every draft/triage session needs.
LABELMAP="$("$PY" "$STORE" recall --kind labelmap --k 1 --max-chars 400 2>/dev/null || echo '{}')"
VOICE="$("$PY" "$STORE" recall --kind voice --query 'default greeting sign-off tone' --k 3 --max-chars 600 2>/dev/null || echo '{}')"

CTX="RAHU memory loaded. ${STATS}
Label scheme: ${LABELMAP}
Voice headline: ${VOICE}
(Recall more per task via .claude/memory/store.py — do not dump the whole store.)"

# Emit as additionalContext for the session.
"$PY" - "$CTX" <<'PY'
import json,sys
print(json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":sys.argv[1]}}))
PY
