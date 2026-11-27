---
description: Learn / refresh the user's writing voice and Gmail tagging conventions from their email trails into local memory.
argument-hint: "[account|all]"
---

## Account (multi-account mode)

First run `python3 .claude/memory/store.py accounts resolve "<first token of $ARGUMENTS>"`.
- Exit code 2 → show its message and stop.
- `"mode":"single"` → if `"consumed":true`, drop that first token; otherwise continue below exactly as written.
- `"mode":"multi"` → if `"consumed":true`, drop that first token from `$ARGUMENTS`. Then run
  everything below once per entry in `accounts` — one account after another, never mixed:
  add `account: {name, email}` (from the entry) to the Workflow `args`, and put
  `--account <name>` right after `store.py` in every memory command below.
  Start that account's part of your report with `[<name>]`.

Refresh the RAHU context profile from the user's own email history.

Preflight: run `python3 .claude/memory/store.py doctor` (with `--account <name>` in multi-account mode). If it exits non-zero
(core blockers), show the doctor output and STOP — tell the user to fix the
listed issues and re-run `/learn`.

```
Workflow({ name: "rahu-learn-voice" /*, args: { account: {name, email} } */ })
```

When done, summarize what the profile now knows (voice patterns per audience, tagging
rules) and flag anything thin. Remind the user this is local-only (`.claude/memory/`),
stores distilled patterns not raw email, and should be re-run periodically as their
style drifts. This is what makes drafts sound like them and triage tag like them.
