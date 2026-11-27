---
description: Manage the Google accounts RAHU serves — personal Gmail or business, any domain. Each account gets its own isolated team (its own labels, rules, voice, memory).
argument-hint: "add <name> <email> [--adopt] | list | remove <name> | signin <name>"
---

Each account is a separate team: its own learned labels, labeling rules, writing voice,
contacts, deals and cursors, in `~/.rahu/accounts/<name>/memory.db`. Nothing is shared
between accounts. This needs the self-hosted Google server (`.mcp.json`): the claude.ai
connectors can only hold one account each, and once any account is added RAHU blocks them
(the account-guard hook in `settings.json`).

Parse `$ARGUMENTS`:

**`add <name> <email> [--adopt]`** (name: lowercase letters, digits, `-`; e.g. `work`, `personal`)
1. `python3 .claude/memory/store.py accounts add <name> <email> [--adopt]` — on exit 2,
   relay the message and stop. `--adopt` copies the existing single-account profile into
   this account; offer it when this is the first account and the user already ran `/learn`
   (the copy leaves the original in place).
2. Sign in: call `mcp__google-workspace__start_google_auth` with `service_name: "Gmail"`
   and `user_google_email: "<email>"`. Show the link it returns and tell the user: open it,
   pick **<email>** in Google's account chooser (not another signed-in account), and if
   Google says the app isn't verified, choose Advanced → continue — it is their own OAuth
   client. One sign-in covers Gmail, Calendar, Tasks, Drive and Docs.
3. When they say they're done, run `python3 .claude/memory/store.py doctor --account <name>`
   and confirm the account shows "signed in". If not, they most likely picked a different
   Google account in the browser — repeat step 2.
4. Next step for them: `/learn <name>`.

**`signin <name>`** — repeat steps 2–3 for an existing account (after `invalid_grant` or a
revoked token). Get its email from `accounts list`.

**`list`** — `python3 .claude/memory/store.py accounts list`; show name · email · signed in ·
facts learned.

**`remove <name>`** — confirm with the user first, then
`python3 .claude/memory/store.py accounts remove <name>`. Tell them the learned profile was
kept at the printed path (re-adding the same name picks it back up), that the Google token
stays in `~/.google_workspace_mcp/credentials/` until they delete it, and that access can be
revoked at https://myaccount.google.com/permissions. Removing the last account switches RAHU
back to single-account mode.

On the first `add`, remind them once:
- The OAuth client must use the **External** user type and be **Published** (Production),
  so personal Gmail and accounts on other domains can sign in without a weekly re-login.
  No Google Workspace subscription is needed.
- Leave `USER_GOOGLE_EMAIL` unset, so a Google call that forgets its account fails instead
  of landing in a default inbox.
- A company account whose admin blocks unverified third-party apps needs that admin to
  allow the OAuth client ID.
