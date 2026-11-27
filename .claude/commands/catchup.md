---
description: Catch Up — summarize every new email and leave a ready-to-send Gmail draft for each.
argument-hint: "[account|all] [window e.g. 1d]"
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

Run the Catch-Up workflow over new mail.

Use `$ARGUMENTS` as the window (default `1d`). Invoke:

```
Workflow({ name: "rahu-catchup", args: { window: "$ARGUMENTS" /*, account: {name, email} */ } })
```

Present the result as a scannable list: for each message — sender · subject ·
1-line summary · the draft gist (already saved in Gmail). End with how many drafts
are waiting for the user to review and send. Never auto-send.

If Google tool calls fail, run `python3 .claude/memory/store.py doctor` and relay
its findings instead of retrying blindly.
