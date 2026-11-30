---
description: Show a 7-day summary of what RAHU has actually done — messages labeled, top labels, memory totals — from the local audit trail. Read-only.
argument-hint: "[account|all]"
---

## Account (multi-account mode)

First run `python3 .claude/memory/store.py accounts resolve "<first token of $ARGUMENTS>"`.
- Exit code 2 → show its message and stop.
- `"mode":"single"` → if `"consumed":true`, drop that first token; otherwise continue below exactly as written.
- `"mode":"multi"` → if `"consumed":true`, drop that first token from `$ARGUMENTS`. Then run
  everything below once per entry in `accounts` — one account after another, never mixed:
  put `--account <name>` right after `store.py` in every command below.
  Start that account's part of your report with `[<name>]`.

Read-only report. Do not label, draft, send, or modify anything — only read the local
memory store.

```bash
python3 .claude/memory/store.py stats
python3 .claude/memory/store.py list --kind audit --limit 500 --full
```

If the `audit` list is empty, tell the user the audit trail starts accruing after the
next `/label` or `/catchup` run, and stop there.

Otherwise, each audit line looks like `[id] audit key +Label; from:sender-domain; ts:<epoch seconds>`.
From it:
- Keep only lines whose `ts:` falls within the last 7 days (now − 7×86400 seconds). A 13-digit
  value is milliseconds — divide by 1000 first.
- Count how many kept lines there are → messages labeled in the window.
- Tally labels that appear after a leading `+` and report the top few.
- Pull `by_kind` from the `stats` output for overall memory totals (unfiltered by time).

Present a short report, e.g.:

```
Last 7 days: 42 messages labeled
Top labels: Finance/Invoices (14), Newsletters (9), Action-Needed (6)
Memory: 118 facts total (audit: 60, tagging: 22, contact: 18, labelmap: 1, pref: 4, ...)
```

If a label or message looks off, that's a signal for the correction loop — don't fix
it here, just report what's in the trail.
