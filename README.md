# RAHU — your AI coworker, inside Gmail

RAHU turns Claude Code into an AI coworker that lives entirely in your Google apps.
It auto-sorts your inbox with **your own labels**, drafts replies in **your own voice**,
and writes your morning briefing — all landing as Gmail labels/drafts, Calendar notes,
Google Tasks, and Docs. No new app, no dashboard. It's a Google-native take on
[Dimension.dev](https://dimension.dev).

---

## Quickstart

### 1. Drop this repo into a folder and open Claude Code there
```bash
git clone https://github.com/webworn/RAHU.git
cd RAHU
claude
```

### 2. Connect Google — pick one of two paths

**Path A — hosted connectors (zero setup, recommended to start).**
Run `/mcp` and authenticate the claude.ai **Gmail**, **Google Calendar**, and
**Google Drive** connectors (a normal browser sign-in each; no OAuth app, no installs).
This covers labeling, voice drafts, the briefing Doc, and meeting prep.
Not on this path: Google Tasks (action items fall back to a checklist in the briefing
Doc or a draft) and updating a Doc in place (create-only). The hosted Gmail connector
*does* expose send / reply / forward tools; RAHU never calls them and its send-latch hook
(see `settings.json` below) hard-denies them, but until you copy that file only Claude
Code's own permission prompts stand in the way.

**Path B — self-hosted `workspace-mcp` (the full experience).**
The repo ships `.mcp.json` (version-pinned server); Claude Code auto-detects it and asks
you to approve. Two one-time prerequisites, ≈5 min:

```bash
# 1. uv — provides `uvx`, which fetches & runs the pinned Google server.
curl -LsSf https://astral.sh/uv/install.sh | sh     # Windows: irm https://astral.sh/uv/install.ps1 | iex

# 2. Your own Google OAuth *desktop* client — a self-hosted server acts as you.
export GOOGLE_OAUTH_CLIENT_ID=...       # Google Cloud Console → APIs & Services → Credentials
export GOOGLE_OAUTH_CLIENT_SECRET=...
export USER_GOOGLE_EMAIL=you@your-domain.com        # one account only — leave UNSET for several (below)
export WORKSPACE_MCP_DEFAULT_TIMEZONE=Asia/Kolkata   # optional, defaults to UTC
```

> **Publish the OAuth consent screen, or you'll re-login every week.** A client left in
> *Testing* status expires its tokens 7 days after consent (Google's rule for any app
> requesting Gmail/Calendar/Drive scopes). On the consent screen click **Publish app** →
> Production — unverified is fine, it's your own personal client. Use the **External**
> user type: it lets any Google account sign in — personal Gmail or any company domain —
> and needs no Google Workspace subscription. (*Internal* skips Testing mode but admits
> only accounts on that one Workspace domain.) If RAHU suddenly fails with
> `invalid_grant`, this is almost always why.

This adds real Google Tasks, in-place Doc updates, and (always ask-gated) send.
Every agent is wired for **both** families — see `TOOLNAMES.md`, the verified source of
truth for every Google tool name RAHU uses.

**Optional: let Claude create the OAuth client for you (Claude in Chrome).**
Instead of clicking through Google Cloud Console yourself, Claude Code can drive your
own Chrome ([docs](https://code.claude.com/docs/en/chrome)):

1. Install the **Claude in Chrome** extension from <https://claude.ai/chrome> and sign in
   to it with the **same claude.ai account** you use for Claude Code. Restart Chrome the
   first time.
2. In Claude Code run `/chrome` (or start with `claude --chrome`) and check it says
   *connected*. If it says the extension isn't connected, restart Chrome and re-run `/chrome`.
3. Ask: *"create a Google OAuth Desktop client for RAHU in a new Cloud project"*. Claude
   opens Cloud Console in a new tab, enables the Gmail / Calendar / Drive / Docs / Tasks
   APIs, sets up the consent screen (**External**, then **Publish app** → Production —
   Google requires a homepage and privacy-policy URL to publish; the repo's GitHub page
   works) and creates a **Desktop app** client.
4. **You** type any Google password / 2-step code yourself — Claude never enters
   passwords — and approve each setup step it asks about. Use the Google account that
   should own the Cloud project (watch the account chooser: a Workspace account can be
   blocked from Cloud Console until 2-step verification is on).
5. The client secret is shown **once**. Claude saves the ID and secret into `.env`
   (git-ignored) and your user environment variables; it should not print the secret in chat.

**Check your setup any time:**
```bash
python3 .claude/memory/store.py doctor    # or just run /doctor inside Claude Code
```
It tells you exactly what's missing and how to fix it. `/learn` runs it automatically.

### 3. Teach it your inbox, then use it
```
/learn      ← reads your existing labels + how you already sort mail, and learns your scheme
/label      ← auto-labels new mail using what it learned (try "/label dry-run" first to preview)
```

That's the whole setup. Everything below is optional.

---

## More than one Google account

Run personal Gmail and work accounts (any domain, mixed freely) from one RAHU. Each
account gets its **own team** — its own learned labels, labeling rules, writing voice,
contacts, deals and memory (`~/.rahu/accounts/<name>/memory.db`) — and nothing is ever
shared between accounts. Self-hosted path (Path B) only: the claude.ai connectors hold
one account each, so RAHU blocks them once you add an account.

1. Use one OAuth client for all of them: **External** user type, **Published**. No
   Google Workspace needed. **Leave `USER_GOOGLE_EMAIL` unset** — then any Google call
   that forgets its account fails instead of landing in a default inbox.
2. Add each account (a normal Google sign-in in the browser — pick that exact account):
   ```
   /accounts add work you@company.com
   /accounts add personal you@gmail.com      # add --adopt to the first one to keep your current profile
   ```
3. Teach each team its own inbox, then use any command with the account first:
   ```
   /learn work          /learn personal
   /label work 1d       /briefing personal       /catchup all      ← all = each account separately, in turn
   /loop 10m /label all 15m
   ```

### Adding a Gmail account in a new session

Every sign-in is a few steps, and the first one trips people up: Claude Code only passes
`GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` to the Google server **when the
session starts**. A session that started without them can't sign anyone in (the
authorization link contains the literal text `client_id=${GOOGLE_OAUTH_CLIENT_ID}`, and
Google rejects it). So:

1. **Put the OAuth values in `.env`** (git-ignored; copy the keys from the OAuth client):
   ```
   GOOGLE_OAUTH_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_OAUTH_CLIENT_SECRET=GOCSPX-...
   WORKSPACE_MCP_DEFAULT_TIMEZONE=Asia/Kolkata
   ```
   Leave `USER_GOOGLE_EMAIL` out.
2. **Start a fresh session through the launcher**, which loads `.env` first:
   ```powershell
   cd <repo>
   .\run-rahu.ps1        # blocked? powershell -ExecutionPolicy Bypass -File .\run-rahu.ps1
   ```
   Run it in a normal terminal *before* Claude Code starts — typing it into a Claude prompt
   does nothing. On **macOS / Linux** use the shell twin instead (it parses `.env` the same
   way and never executes it):
   ```bash
   cd <repo>
   ./run-rahu.sh         # or: bash run-rahu.sh — arguments are passed on to `claude`
   ```
   To open sign-in pages in a specific browser, export `BROWSER` first (macOS example:
   `export BROWSER='open -a "Google Chrome" %s'`). Setting Windows *user* environment
   variables also works, but only for programs started afterwards from a fresh
   Explorer/terminal — an already-open VS Code or Windows Terminal keeps the old environment.
3. **Register and sign in the account** (one per Gmail / company address):
   ```
   /accounts add work you@company.com
   ```
   A browser tab opens (Chrome — see Windows notes) — pick **that exact account**; if
   Google says the app isn't verified choose *Advanced → continue*. One consent covers
   Gmail, Calendar, Tasks, Drive and Docs. If the tab doesn't open, copy the URL Claude
   prints into any browser.
4. **Confirm** with `/accounts list` (should say *signed in*) or `/doctor`, then teach it
   the inbox: `/learn work`.
5. Re-do step 3 with `/accounts signin <name>` any time a token is revoked or expires
   (`invalid_grant`), always from a session started as in step 2.

A company address whose Workspace admin blocks unverified apps can't sign in until the
admin allows your OAuth client ID (Admin console → Security → API controls).

### Windows notes

- **`python3` / `uvx` not found.** RAHU's commands and hooks call `python3`. Windows' Store
  alias for `python3` shadows the real one: turn it off (Settings → Apps → Advanced app
  settings → App execution aliases) or put a `python3` shim that runs `py` on your PATH.
  `uvx` comes with `uv` (`pip install --user uv`, or the astral installer); make sure
  `uv.exe` / `uvx.exe` are on PATH.
- **Sign-in page opens in the wrong browser.** Python opens your Windows *default*
  browser. Set Chrome as default, or set a user variable
  `BROWSER` = `"C:\Program Files\Google\Chrome\Application\chrome.exe" %s` (the launcher
  does this when `BROWSER` is unset).
- **Hooks need `bash`** (Git for Windows provides it). `.gitattributes` keeps the `.sh` hooks
  LF even with `core.autocrlf=true` — a CRLF hook is a syntax error that blocks the tool
  call. Hook paths use `$CLAUDE_PROJECT_DIR`, so they work from any working directory.
- **Console encoding.** `store.py` forces UTF-8 output, so `/doctor`'s ✓/✗ marks print on
  cp1252 consoles.
- **Tests.** Run all three with Python:
  `python3 tests/test_accounts.py`, `python3 tests/test_team_workflows.py` (static account
  wiring) and `python3 tests/test_workflow_behavior.py` (cursor advance, poison cap, failure
  isolation — runs the workflows against fake agents, so it needs **Node.js LTS**:
  `winget install OpenJS.NodeJS.LTS`; without Node it prints SKIP, and
  `RAHU_REQUIRE_NODE=1` makes that a failure). RAHU itself never needs Node. Tests sandbox
  `HOME`/`USERPROFILE`.

With two or more accounts, a command that doesn't name one stops and asks — RAHU never
guesses. `/accounts list` shows who's signed in; `/accounts signin <name>` re-does a
login. A company account whose admin blocks unverified apps needs that admin to allow
your OAuth client ID. Inside a team, agents never talk to each other directly — the
workflow hands work between them (design: `docs/superpowers/specs/2026-11-27-multi-account-teams-design.md`).

---

## What you can say

| Type this | What happens |
|---|---|
| `/accounts` | Add / list / remove Google accounts — each gets its own isolated team (see above) |
| `/doctor` | Preflight — checks `uvx`, OAuth vars, python3, settings, and your memory store |
| `/learn` | Learns your labels, tagging rules, and writing voice from your own Gmail (run once, refresh monthly) |
| `/label` | Auto-applies **your** labels to new mail, silently. `/label dry-run` previews without changing anything |
| `/catchup` | Summarizes every new email and leaves a ready-to-send **draft** for each |
| `/briefing` | Writes today's briefing (overnight mail + meetings + tasks) as a **Google Doc** |
| `/prep` | Preps your upcoming meetings into the **Calendar** event |
| `/memo <company>` | Drafts a deal / IC memo into a **Google Doc** |
| `/autopilot` | One full pass: triage + draft + tasks for everything new |
| `/recalibrate` | Learns from your corrections — where you overrode a label, the rule gets refined |
| `/stats` | 7-day readout from the local audit trail: what RAHU labeled, top labels, memory totals |

Want it always-on? Keep a session open and run:
```
/loop 10m /label 15m
```
It re-labels new mail every 10 minutes — and thanks to a cursor pushed into the Gmail
query itself, each pass reads only genuinely-new mail instead of re-fetching the window.

---

## How it works (the short version)

- **Dynamic, per-user — nothing is hardcoded.** RAHU reads *your* live Gmail labels and
  learns *your* sorting rules from *your* history. A different person gets a different
  scheme with zero code changes.
- **It keeps learning.** Every applied label is recorded in a local audit trail; run
  `/recalibrate` and your manual corrections become refined rules instead of being
  forgotten.
- **Local memory.** What it learns lives in a small local SQLite file at
  `~/.rahu/memory.db` — never uploaded, and it survives re-clones. It recalls only the
  few facts it needs each time, so it stays fast and cheap.
- **Right model for the job.** Cheap **Haiku** for high-volume triage, **Sonnet** for
  writing, **Opus** for deal memos and high-stakes recipients (flagged drafts get an
  automatic Opus re-draft pass in the briefing).
- **Drafts, doesn't send.** No agent is granted a send tool on either path (the hosted
  Gmail connector has `send_message` / `reply` / `forward` and workspace-mcp has
  `send_gmail_message`, but none is in any agent's tool list). Two more things stand in
  the way: Claude Code asks before any send, and RAHU's send-latch hard-denies it. **The latch only runs once you copy
  `settings.json` (below)** — run `/doctor` to see which you have.

---

## What's inside `.claude/`

```
commands/    what you type   (/accounts /learn /label /catchup /briefing /prep /memo /autopilot /recalibrate /stats /doctor)
agents/      the specialists (inbox-triage, voice-drafter, briefing-writer, … model-routed, dual-connector)
skills/      the "how" for each capability
workflows/   multi-step orchestration (briefing, catch-up, autopilot, learn, recalibrate)
hooks/       session memory digest, the send-safety guard, the multi-account guard
memory/      store.py — your local, private learning store
```
Plus `TOOLNAMES.md` (the verified tool-name table — never guess a name) and `tests/`
(`test_accounts.py`; `test_team_workflows.py`, a static check that every workflow binds
its agents to one account's team; `test_workflow_behavior.py` + `mock-workflow-harness.mjs`,
which run catchup/autopilot against fake agents).

---

## Recommended: turn on the send-latch, permissions & hooks

The send-safety latch, the permission allowlist (so RAHU stops asking on every
label/draft), and the session-start memory digest all live in the example settings:
```bash
cp .claude/settings.example.json .claude/settings.json   # read it first
```
It ships as `.example` on purpose: nothing grants permissions or registers hooks until
you opt in. The cost is that a fresh clone has no send-latch and prompts on every tool
call — `/label` warns you about this, and `/doctor` reports it.
The underlying self-hosted server is the open-source
[`workspace-mcp`](https://github.com/taylorwilsdon/google_workspace_mcp), version-pinned
in `.mcp.json`.

---

## Privacy

RAHU runs on your machine through your own Claude Code. It stores distilled *patterns*
(e.g. "mail from vendor X → label Purchase") and a distilled audit trail
(label applied + sender domain) — never raw email bodies, passwords, or one-time codes.

**Your profile is yours, and it never ships.** Nothing learned is in this repo — a fresh
clone contains the engine, not the knowledge, which is why *you* run `/learn` once (your
labels aren't anyone else's). It lives outside the clone at **`~/.rahu/memory.db`**, so
re-cloning, moving the folder, or `git clean -xdf` can't wipe it. Point it elsewhere — or
share one profile across several clones — with `RAHU_MEMORY_DB=/path/to/memory.db`.
