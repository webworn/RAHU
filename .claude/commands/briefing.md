---
description: Generate today's RAHU morning (or evening) briefing as a Google Doc — triage, drafts, tasks, meeting prep, all in one.
argument-hint: "[account|all] [morning|evening] [window e.g. 1d]"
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

Run the RAHU briefing workflow.

Parse `$ARGUMENTS`: first token is mode (`morning` default, or `evening`), second is
the lookback window (default `1d`).

Invoke:

```
Workflow({ name: "rahu-morning-briefing", args: { mode: "<mode>", window: "<window>" /*, account: {name, email} */ } })
```

When it returns, give the user the Google Doc URL, the counts (triaged / drafted /
tasks), and explicitly list any drafts flagged for human review under "Needs you".
Do not send anything — drafts wait in Gmail for review.

If Google tool calls fail, run `python3 .claude/memory/store.py doctor` and relay
its findings instead of retrying blindly.
