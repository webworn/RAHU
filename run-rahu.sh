#!/usr/bin/env bash
# Launch Claude Code with the Google OAuth settings from .env loaded (macOS / Linux / Git Bash).
# Claude Code only expands ${VAR} in .mcp.json from its own process environment, and it does
# not read .env itself, so load it here first. Same rules as run-rahu.ps1: KEY=value lines,
# optional `export `, quoted values, inline " # comment", blank/comment lines, CRLF. The file is
# PARSED, never executed, so a stray `$(...)` in it does nothing.
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
envfile="$here/.env"

if [ -f "$envfile" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line#"${line%%[![:space:]]*}"}"           # trim leading space
    case "$line" in ''|'#'*) continue ;; esac
    line="${line#export }"
    case "$line" in *=*) ;; *) continue ;; esac
    name="${line%%=*}"; value="${line#*=}"
    name="${name%"${name##*[![:space:]]}"}"           # trim trailing space on the name
    [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    value="${value#"${value%%[![:space:]]*}"}"
    if [[ "$value" =~ ^\"([^\"]*)\"[[:space:]]*(#.*)?$ ]]; then
      value="${BASH_REMATCH[1]}"                      # "quoted": what is inside the quotes
    elif [[ "$value" =~ ^\'([^\']*)\'[[:space:]]*(#.*)?$ ]]; then
      value="${BASH_REMATCH[1]}"
    else
      value="$(printf '%s' "$value" | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//')"
    fi
    export "$name=$value"
  done < "$envfile"
else
  echo "warning: .env not found at $envfile" >&2
fi

# Sign-in pages open in the system default browser. To force one, set BROWSER yourself, e.g.
#   macOS:  export BROWSER='open -a "Google Chrome" %s'
cd "$here" || exit 1
exec claude "$@"
