---
description: Preflight check — verifies python3, the memory store, uvx, and the Google OAuth env vars, and tells you exactly what's missing.
---

Run the RAHU preflight and report the result to the user verbatim:

```bash
python3 .claude/memory/store.py doctor                    # every account, in multi-account mode
python3 .claude/memory/store.py doctor --account <name>   # if $ARGUMENTS names one account
```

Then, in one or two sentences, tell them the single most useful next step:

- **Core ✗** (python3 / store not writable) → that must be fixed first; nothing else works.
- **Workspace path incomplete** (`uvx` missing or OAuth vars unset) → they have a real
  choice, so state both: install `uv` + create a Google OAuth desktop client for the full
  experience (Tasks/Docs, `/briefing`, `/memo`), **or** run `/mcp` and pick the hosted
  Gmail connector for zero setup with labeling + drafting only.
- **Google auth was working and now fails with `invalid_grant`** → their OAuth client is
  almost certainly still in *Testing* status (tokens expire every 7 days). Tell them to
  publish the consent screen to Production, then re-authenticate once (`/accounts signin <name>`
  in multi-account mode). Keep the **External** user type if any account is personal Gmail or
  on another domain — Internal admits only accounts on that one Workspace domain.
- **0 facts learned** → run `/learn` (it builds their profile from their own Gmail);
  per account in multi-account mode: `/learn <name>`.
- **An account "not signed in"** → `/accounts signin <name>`, and pick that exact Google
  account in the browser.
- **All ✓** → suggest `/label dry-run`.

Do not paper over failures — if the Google server can't start, say so plainly rather than
implying setup is complete.
