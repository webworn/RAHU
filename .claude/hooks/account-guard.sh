#!/usr/bin/env bash
# PreToolUse hook on the claude.ai-hosted Google connectors (Gmail / Google_Calendar /
# Google_Drive) — the multi-account isolation latch.
#
# Those connectors are each signed in to ONE Google account and take no account
# parameter, so a team working for account A could silently read or write account B
# through them. Once RAHU is in multi-account mode (~/.rahu/accounts.json lists at least
# one account — the same registry store.py keys off), every call to them is DENIED; teams
# must use the mcp__google-workspace__ tools with user_google_email. With no registered
# account this hook prints "{}" (no decision), so single-account users get normal
# permissioning.
#
# Where "~" is: store.py (Python) uses the Windows profile directory, while Git Bash's
# $HOME can differ from it, so check both $HOME and $USERPROFILE.
#
# Same rules as pre-send-guard.sh: bash builtins only, no `-e`, and it ALWAYS prints.
set -uo pipefail

multi=0
for base in "${HOME:-}" "${USERPROFILE:-}"; do
  [ -n "$base" ] || continue
  f="$base/.rahu/accounts.json"
  [ -f "$f" ] || continue
  # An empty registry ({}) means single-account mode in store.py, so it must not deny here
  # either. Registry values are emails, so a non-empty one always contains an "@".
  body="$(<"$f")" || continue
  case "$body" in *@*) multi=1; break ;; esac
done

if [ "$multi" = 1 ]; then
  printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"RAHU multi-account mode: the claude.ai Google connectors are tied to one account. Use mcp__google-workspace__ tools with user_google_email set to your team account."}}'
else
  printf '%s\n' '{}'
fi
exit 0
