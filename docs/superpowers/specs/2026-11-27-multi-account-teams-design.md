# Multi-account teams — design

Status: draft for approval · 2026-11-27

## Intent

Let one RAHU install serve several Google accounts — personal `@gmail.com` and
business accounts on any domain — each signed in with a normal Google login, with no
Google Workspace organisation required. Each account gets its own **team**: the full
RAHU feature set (learn, label, catch-up, briefing, prep, memo, autopilot,
recalibrate, stats) working only on that account, with that account's own labels,
labeling rules, writing voice, and habits. Accounts never mix. The user decides which
account every command runs on.

## Goals

- Add any number of accounts, each via a Google sign-in in the browser.
- Every existing command runs against one chosen account (or each account in turn).
- Each account's profile is fully isolated: `voice`, `tagging`, `labelmap`, `contact`,
  `deal`, `pref`, `thread`, `cursor`, `audit`, fail counts — everything in memory.
- Every result is tagged with the account it came from (`[work] …`).
- Single-account users who never register an account see no change.

## Non-goals

- A combined briefing / catch-up across accounts.
- Sharing voice, contacts, or deals between accounts.
- Per-account agent prompts, models, or settings files.
- Multi-account on the claude.ai hosted connectors (impossible — see Constraints).

## Anti-goals (failure even if it "works")

- Any read, label, draft, task, or Doc landing in account X during account Y's run.
- Silently falling back to a default account when the account is unspecified.
- RAHU shipping a shared OAuth client (standing constraint — restricted Gmail scopes).

## Constraints (verified)

- **Self-hosted path only.** The pinned `workspace-mcp==1.22.0` (not run with
  `--single-user`) stores one token per email (`~/.google_workspace_mcp/credentials/`,
  file named by the URL-encoded email; overridable via `WORKSPACE_MCP_CREDENTIALS_DIR`
  / `GOOGLE_MCP_CREDENTIALS_DIR`) and every tool takes `user_google_email`
  (`auth/service_decorator.py`, `auth/google_auth.py:get_credentials`).
- **Fail-closed default is available.** With `USER_GOOGLE_EMAIL` empty, the server
  injects no default email and drops its "always use X" instruction
  (`core/server.py:262-282`), so a call without `user_google_email` errors
  (`'user_google_email' parameter is required`).
- **One sign-in covers all services.** `start_google_auth(service_name,
  user_google_email)` requests the scopes of every enabled tool; `service_name` is only
  a display label. The token is saved under the email Google reports after login, so
  signing in with the wrong browser account leaves the requested email unsigned.
- **Hosted connectors are one account each** and take no account parameter, so they
  cannot be pointed at a team's account.
- **OAuth client:** the user's own client, **External** user type, **Published**
  (Production). *Internal* restricts sign-in to one Workspace domain, locking out
  personal Gmail. Users see Google's "unverified app" screen once per account
  (Advanced → continue). A company admin may block unverified apps for their domain;
  that account then needs the admin to allow the client ID.
- Repo rules: Google tool names only from `TOOLNAMES.md`; settings ship as `.example`;
  workflow files are a DSL with no imports (shared text is inlined per file).

## Approaches

- **A. One RAHU, a team bound to an account at run time — CHOSEN.** One set of agent
  definitions; the command names the account; workflows hand every agent its account;
  each account has its own memory file. One place to run everything, one copy to
  maintain. Cost: ~30 files get small edits.
- **B. One cloned folder per account.** Nearly zero code; strongest separation. Cost:
  switch folders/sessions to switch accounts; update N copies per change. Rejected —
  A gets the same isolation from one place.
- **C. Copied agent files per account.** 8 agents × N accounts that drift apart.
  Rejected.

## Design

### 1. Account registry and memory (`.claude/memory/store.py`)

- Registry: `~/.rahu/accounts.json`, `{"<name>": "<email>", …}`. Deleted when the last
  account is removed (so "file exists" ⇔ multi-account mode — the hook relies on it).
- Name: `^[a-z0-9-]{1,32}$`; `all` is reserved.
- Per-account DB: `~/.rahu/accounts/<name>/memory.db`.
- New subcommands:
  - `accounts add <name> <email> [--adopt]` — registers; `--adopt` **copies** the
    existing single-profile DB (`RAHU_MEMORY_DB` or `~/.rahu/memory.db`) into this
    account (only if it exists and the account has no DB yet). Copy, not move: other
    clones may share that file via `RAHU_MEMORY_DB`. Rejects duplicate names/emails.
  - `accounts list` — JSON: name, email, fact count, signed-in (credentials file present).
  - `accounts remove <name>` — unregisters; **keeps** the DB on disk and prints its path.
  - `accounts resolve [token]` — prints `{mode, accounts:[{name,email,team}], consumed}` or exits 2
    with the registered list; `consumed` says whether the token was an account. Commands use this to resolve their first argument.
- `--account <name|email>` on every data subcommand (`add recall list forget stats
  reindex`). When given, it selects that account's DB and wins over `RAHU_MEMORY_DB`.
- **Fail-closed:** registry exists + no `--account` → exit 2:
  `multi-account mode: pass --account (one of: work, personal)`. Unknown account →
  exit 2. Registry absent → today's behavior, unchanged.
- `doctor [--account <name>]` gains an **Accounts** section: per account, signed in?
  learned (fact count)? Plus a warning when `USER_GOOGLE_EMAIL` is set while accounts
  are registered ("unset it — it's a silent fallback that can cross accounts").

### 2. Google side

- `.mcp.json`: `"USER_GOOGLE_EMAIL": "${USER_GOOGLE_EMAIL:-}"` so it can be left unset.
  Multi-account users leave it unset (README + doctor say so).
- Every team agent passes `user_google_email: "<email>"` on every
  `mcp__google-workspace__*` call.
- Add `start_google_auth` to `TOOLNAMES.md` (source: `core/server.py:798`).

### 3. The team (binding an account to a run)

A team = the existing agent roster + that account's memory, bound by the command.

**Command argument** — every command's first token is the account:
`/label work 1d`, `/label work dry-run`, `/briefing personal evening`,
`/loop 10m /label all 15m`. Resolution via `store.py accounts resolve`:

| first token | behavior |
|---|---|
| a registered name or email | run for that account |
| `all` | run once per account, one after another, each a separate isolated run; report in `[name]` blocks |
| omitted, 1 account registered | use it |
| omitted, 2+ registered | list the accounts and stop — never guess |
| no registry | today's single-account behavior (no account passed anywhere) |

**Team preamble** — the same text inlined at the top of each workflow (built from
`args.account`) and in each command that spawns an agent directly:

```
TEAM <name> — Google account <email>
- Pass user_google_email="<email>" on EVERY mcp__google-workspace__ call.
- Use ONLY mcp__google-workspace__ tools. Never the claude_ai Gmail / Google_Calendar /
  Google_Drive tools — they are connected to a different account.
- Every memory call: python3 .claude/memory/store.py <cmd> --account <name> …
- Never read, label, draft, or write anything in another account.
```

- Workflows receive `args.account = {name, email}`; with no account they emit no
  preamble and behave as today.
- Agents and skills: example `store.py` commands gain `--account <account>`, plus one
  line: "If your prompt opens with a TEAM block, follow it exactly."
- Drafts, labels, Tasks, Calendar notes, and briefing Docs all land in the team's own
  account (falls out of the preamble — no extra code).
- Results and logs are prefixed `[<name>]`.

**Per-account behavior** comes from that account's own `/learn` profile plus its own
`pref` facts (e.g. "never draft replies to recruiters" for `work` only). No new
settings system.

### 4. Team communication protocol

How the agents inside one team talk to each other. This formalizes what the workflows
already do and adds the account binding; it introduces no new message bus.

**4.1 Topology — hub and spoke, one hub per team run.**

```
 you ── /briefing work ──▶ COMMAND ── resolves "work" → {name, email}
                              │
                              ▼
                     COORDINATOR (the workflow run — plain code, not an LLM)
            task ▼  ▲ reply (JSON)       task ▼  ▲ reply       task ▼  ▲ reply
          inbox-triage ·  voice-drafter(×N) · voice-drafter-opus · action-extractor ·
          meeting-prep · briefing-writer · memory-curator · deal-analyst
                 │ read/write facts                    │ Google calls
                 ▼                                     ▼
   TEAM NOTEBOOK ~/.rahu/accounts/work/memory.db   Google, user_google_email=<work email>
```

- **Agents never talk to each other.** Every hand-off goes agent → coordinator → agent.
  This is enforced by construction: no agent definition is granted `Agent` or
  `SendMessage` (verified across `.claude/agents/*.md`), so no agent can start or
  message another. Keep it that way — never add those tools to a team agent.
- **Nothing crosses a team.** A coordinator serves exactly one account for its whole
  run. `all` means N coordinator runs one after another, never one run over N accounts.
  No message, fact, or result is passed from one team's run into another's.
- **Single-agent commands** (`/label`, `/prep`, `/memo`) are a one-spoke team: the command
  is the coordinator and spawns the one agent with the same task message.

**4.2 Messages.** There are exactly three.

| message | direction | carries |
|---|---|---|
| **Task** | coordinator → agent | ① the TEAM block (§3) — always first; ② the job, in plain words; ③ inputs: only the fields of earlier replies this agent needs (ids, sender, subject, summary, gist, priority, the hoisted voice text); ④ the reply schema |
| **Reply** | agent → coordinator | JSON matching the schema in the task (`schema:` option, as today). Ids and short gists only — never raw email bodies (token budget + privacy) |
| **Failure** | agent → coordinator | a thrown error or schema-invalid reply. The coordinator wraps every call in `settle()`, so a failure becomes `{ok:false, e}` and never aborts sibling agents |

Agents do not ask the coordinator follow-up questions mid-task; anything they can't
resolve becomes a field in their reply (e.g. `flagged: true`) or a failure.

**4.3 The team notebook (shared memory) — the only indirect channel.** Agents in one
team share that account's memory file; nothing else is shared.

| kind | written by | read by | rule |
|---|---|---|---|
| `voice` | memory-curator | voice-drafter(-opus), briefing-writer | coordinator recalls it once per pass and passes it in the task ("voice hoist") |
| `tagging`, `labelmap` | memory-curator | inbox-triage | |
| `contact`, `thread` | any agent that learned it | all | idempotent on (kind,key) — last write wins |
| `deal` | deal-analyst, meeting-prep | deal-analyst, meeting-prep | |
| `pref` | the user (via /learn or conversation) | all | |
| `audit` | inbox-triage | /stats, /recalibrate | |
| `cursor`, `failcount` | **coordinator only** | inbox-triage | agents may read but never write these; see 4.5 |

Every notebook call carries `--account <name>` (store.py refuses it otherwise, §1).

**4.4 Hand-offs per flow** (`→` sequential, `∥` concurrent, `×N` one agent per message):

| flow | sequence |
|---|---|
| `/autopilot` | triage → (voice-drafter ×N ∥ action-extractor) → persist |
| `/catchup` | triage → voice-drafter ×N (pipelined: each starts as soon as its message is triaged) → persist |
| `/briefing` | triage → (voice-drafter ×N ∥ action-extractor ∥ meeting-prep) → voice-drafter-opus ×flagged → briefing-writer → persist |
| `/learn` | memory-curator(voice) ∥ memory-curator(tagging) → memory-curator(report) |
| `/recalibrate` | inbox-triage(diff) → memory-curator(refine rules) |
| `/label` `/prep` `/memo` | command → one agent |

**Escalation** is always decided by the coordinator, never by an agent: a drafter
returns `flagged: true` → the coordinator sends a new Task to voice-drafter-opus →
if that fails, the item goes to the briefing's "Needs you" list for the user.

**4.5 State commits.** Only the coordinator decides when team state advances. It
computes cursor and fail-count updates from the replies (checkpoint up to the first
failure, poison cap at 3 — unchanged), then sends one final **persist** Task listing
the exact `store.py … --account <name>` commands for an executor agent to run verbatim
(the coordinator can't run Bash itself). Nothing advances when the run fails before
that step.

**4.6 Back to the user.** The coordinator's return value carries
`account: "<name>"` plus its counts; every `log()` line is prefixed `[<name>]`. For
`all`, the command prints one `[name]` block per team, in registry order.

### 5. Hosted-connector guard (hook)

New `.claude/hooks/account-guard.sh`, registered in `settings.example.json` as
PreToolUse on `mcp__claude_ai_(Gmail|Google_Calendar|Google_Drive)__.*`: if
`~/.rahu/accounts.json` exists → **deny** ("RAHU is in multi-account mode; use
mcp__google-workspace__ tools with user_google_email"). Otherwise allow through to
normal permissioning. Bash builtins only, always prints a decision (same fail-closed
rules as `pre-send-guard.sh`). Matcher is JS RegExp — no `(?i)`.
Like the send-latch, it is active only after `settings.json` is copied; doctor reports it.

### 6. `/accounts` command (new `.claude/commands/accounts.md`)

- `add <name> <email> [--adopt]` → `store.py accounts add …`, then
  `mcp__google-workspace__start_google_auth(service_name="Gmail",
  user_google_email=<email>)`; show the link; tell the user to sign in with **that**
  account; then run `store.py doctor --account <name>` to confirm, then suggest
  `/learn <name>`.
- `list` / `remove <name>` → the store subcommands, relayed.

### 7. Session-start hook

When the registry exists, inject only the account list with fact counts and a reminder
that commands take the account first. No voice/labelmap digest (it would blend one
account's profile into every session). No registry → current output.

### 8. Unchanged

Send-latch (`AUTOSEND_ENABLED`) stays global. Hosted Path A stays single-account.

### 9. Docs

README: a "More than one Google account" section (External + Published client, leave
`USER_GOOGLE_EMAIL` unset, `/accounts add`, `/learn <name>`, the admin-block caveat);
fix the "pick Internal" advice to say Internal only works when every account is on that
one domain. Same fix in `commands/doctor.md` and the doctor output. ROADMAP shipped entry.

### 10. Checks

- `store.py` self-check (`tests/test_accounts.py`, plain asserts, temp `HOME`): add in
  A, recall in B is empty; registry present + no `--account` exits 2; registry absent
  works as before; `--adopt` copies the legacy DB; remove keeps the DB file.
- Mock harness: each workflow run with `args.account` — every agent prompt carries
  the preamble with the right email and `--account <name>`, and never the other
  account's email; every persist command carries `--account <name>`; the return value
  has `account: <name>` and log lines are `[name]`-prefixed; run without
  `args.account` — no preamble, today's output.
- Protocol lint (in the same test file or a shell one-liner): no file in
  `.claude/agents/` grants `Agent` or `SendMessage`.
- `account-guard.sh`: deny with registry, allow without; matcher compiles as JS RegExp
  and matches the hosted names but not `mcp__google-workspace__*`.

## Left to the builder

argparse layout for `--account`; exact preamble wording; how doctor matches the
URL-encoded credentials filename; the order of edits.
