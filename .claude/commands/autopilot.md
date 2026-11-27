---
description: Inbox Autopilot — continuously triage new mail and pre-draft replies/tasks. Wrap with /loop for always-on.
argument-hint: "[account|all] [since e.g. 2h]"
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

Run one Inbox Autopilot pass now:

```
Workflow({ name: "rahu-inbox-autopilot", args: { since: "$ARGUMENTS" /*, account: {name, email} */ } })
```

(Default `since` = `2h` if no argument.)

Report processed / drafted / tasked counts. Drafts sit in Gmail for review — RAHU
does **not** send unless the user has explicitly moved `gmail_send_message` from
`permissions.ask` to `allow`.

If Google tool calls fail, run `python3 .claude/memory/store.py doctor` and relay
its findings instead of retrying blindly.

## Always-on mode
For continuous operation the user types:

```
/loop --interval 15m /autopilot 20m        # single account
/loop --interval 15m /autopilot all 20m    # every account, each its own team
```

That re-runs this pass every 15 minutes over the last 20 minutes of mail. When the
session is idle and self-paced, schedule the next pass ~900s out (cache stays warm);
stop the loop when the user says so. Prefer the loop over a tight polling cron so the
human stays in control.
