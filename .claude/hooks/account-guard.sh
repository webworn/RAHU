#!/usr/bin/env bash
# PreToolUse hook on the claude.ai-hosted Google connectors (Gmail / Google_Calendar /
# Google_Drive) — the multi-account isolation latch.
#
# Those connectors are each signed in to ONE Google account and take no account
# parameter, so a team working for account A could silently read or write account B
# through them. Once RAHU is in multi-account mode (~/.rahu/accounts.json exists — the
# same file store.py keys off), every call to them is DENIED; teams must use the
# mcp__google-workspace__ tools with user_google_email. Without the registry this hook
# prints "{}" (no decision), so single-account users get normal permissioning.
#
# Same rules as pre-send-guard.sh: bash builtins only, no `-e`, and it ALWAYS prints.
set -uo pipefail

if [ -n "${HOME:-}" ] && [ -f "${HOME}/.rahu/accounts.json" ]; then
  printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"RAHU multi-account mode: the claude.ai Google connectors are tied to one account. Use mcp__google-workspace__ tools with user_google_email set to your team account."}}'
else
  printf '%s\n' '{}'
fi
exit 0
