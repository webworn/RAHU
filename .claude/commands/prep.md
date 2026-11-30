---
description: Prepare briefs for today's (or a named) meeting — context, recent threads, follow-ups — into the Calendar event.
argument-hint: "[account|all] [today|tomorrow|<meeting title>]"
---

## Account (multi-account mode)

First run `python3 .claude/memory/store.py accounts resolve "<first token of $ARGUMENTS>"`.
- Exit code 2 → show its message and stop.
- `"mode":"single"` → if `"consumed":true`, drop that first token; otherwise continue below exactly as written.
- `"mode":"multi"` → if `"consumed":true`, drop that first token from `$ARGUMENTS`. Then run
  everything below once per entry in `accounts` — one account after another, never mixed:
  start the agent prompt with the entry's `team` text and a blank line, and put
  `--account <name>` right after `store.py` in every memory command below.
  Start that account's part of your report with `[<name>]`.

Use the **meeting-prep** agent to prepare upcoming meetings.

Scope from `$ARGUMENTS` (default `today`). Spawn:

```
Agent({ subagent_type: "meeting-prep",
        prompt: "Prepare briefs for <scope> meetings. Write each into its Calendar event description or a linked Google Doc. Recall contact + deal context from memory first. Return one line per meeting with the prep link." })
```

If a meeting is high-stakes (investor / customer exec / board), note it and offer an
Opus re-run for sharper risk framing. Existing events are only annotated (the description), never moved or rescheduled; writing
a description is an approval prompt (`ask`).

If Google tool calls fail, run `python3 .claude/memory/store.py doctor` and relay
its findings instead of retrying blindly.
