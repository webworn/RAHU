#!/usr/bin/env bash
# SessionStart hook — inject a COMPACT digest of the RAHU memory profile so agents
# start context-aware for almost no tokens. We inject counts + a few top voice/labelmap
# facts, NOT the whole store (that would defeat the token-efficiency goal).
set -euo pipefail
cd "$(dirname "$0")/.." 2>/dev/null || cd "$(dirname "$0")/.."

STORE="memory/store.py"
[ -f "$STORE" ] || { echo '{}'; exit 0; }

# Multi-account mode: list the teams only. A voice/labelmap digest here would blend one
# account's profile into every session, so per-account facts are recalled per run instead.
if [ -f "${HOME:-}/.rahu/accounts.json" ]; then
  ACCTS="$(python3 "$STORE" accounts list 2>/dev/null || echo '{}')"
  CTX="RAHU multi-account mode — one isolated team per Google account: ${ACCTS}
Every RAHU command takes the account first (e.g. /label work 1d, /briefing personal) or \`all\`
to run each account separately. Never mix accounts: Google calls carry that account's
user_google_email, memory calls carry --account <name>."
  python3 - "$CTX" <<'PY'
import json,sys
print(json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":sys.argv[1]}}))
PY
  exit 0
fi

STATS="$(python3 "$STORE" stats 2>/dev/null || echo '{}')"
# The label scheme + the headline voice facts — the things every draft/triage session needs.
LABELMAP="$(python3 "$STORE" recall --kind labelmap --k 1 --max-chars 400 2>/dev/null || echo '{}')"
VOICE="$(python3 "$STORE" recall --kind voice --query 'default greeting sign-off tone' --k 3 --max-chars 600 2>/dev/null || echo '{}')"

CTX="RAHU memory loaded. ${STATS}
Label scheme: ${LABELMAP}
Voice headline: ${VOICE}
(Recall more per task via .claude/memory/store.py — do not dump the whole store.)"

# Emit as additionalContext for the session.
python3 - "$CTX" <<'PY'
import json,sys
print(json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":sys.argv[1]}}))
PY
