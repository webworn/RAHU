# Multi-account teams Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One RAHU install serves N Google accounts, each run by its own isolated team.

**Architecture:** `store.py` owns the account registry and per-account memory files and
refuses unscoped calls in multi-account mode. Commands resolve the account and pass
`{name, email}` to workflows, which prefix every agent task with a TEAM block and scope
every memory command. A PreToolUse hook blocks the single-account hosted connectors.

**Tech Stack:** Python 3.8+ stdlib (store.py), workflow DSL (JS), bash hooks, Node for tests.

**Spec:** `docs/superpowers/specs/2026-11-27-multi-account-teams-design.md`

## Global Constraints

- Registry `~/.rahu/accounts.json` (`{"<name>": "<email>"}`); account DB `~/.rahu/accounts/<name>/memory.db`.
- Account name `^[a-z0-9-]{1,32}$`; `all` reserved.
- Multi-account mode ⇔ registry file exists; deleted when the last account is removed.
- Fail-closed: registry present + data command without `--account` → exit 2.
- Credentials file: `<creds dir>/` + `quote(email, safe="@._-")` + `.json`; creds dir =
  `$WORKSPACE_MCP_CREDENTIALS_DIR` → `$GOOGLE_MCP_CREDENTIALS_DIR` → `~/.google_workspace_mcp/credentials`.
- Google tool names only from `TOOLNAMES.md`. Hooks: bash builtins only; JS-RegExp matchers, no `(?i)`.
- No registry → every file behaves exactly as before.

## Review Focus

- First token of `$ARGUMENTS` is a window (`1d`) not an account, with one account registered → use that account, keep `1d` as the window (`resolve` returns `consumed:false`).
- Email entered with different case than registered → resolves to the same account.
- `--account` placed before or after the subcommand → both work (agents will do both).
- `--adopt` while the legacy DB is mid-WAL → copy must include WAL contents (sqlite backup API, not file copy).
- Removing an account → its learned DB stays on disk; re-adding the same name picks it back up.

---

### Task 1: Account registry, scoped memory, doctor (`store.py`)

**Files:** Modify `.claude/memory/store.py`; Create `tests/test_accounts.py`

**Interfaces — Produces:**
- `python3 .claude/memory/store.py [--account A] <add|recall|list|forget|stats|reindex> [--account A] …`
- `accounts add NAME EMAIL [--adopt]` → `{"ok":true,"name","email","db"}`
- `accounts list` → `{"accounts":[{"name","email","facts","signed_in"}]}`
- `accounts remove NAME` → `{"ok":true,"kept_db": "<path>"}`
- `accounts resolve [TOKEN]` → `{"mode":"single"|"multi","accounts":[{"name","email","team"}],"consumed":bool}`;
  exit 2 when multi and TOKEN matches nothing and 2+ accounts exist. `all` → every account.
  `team` = the TEAM block text (spec §3) for direct-agent commands.
- `doctor [--account A]` — Accounts section.

- [ ] Step 1: write `tests/test_accounts.py` (temp `HOME`, `RAHU_MEMORY_DB` unset, runs store.py via subprocess):
  `test_isolation` (add in work, recall in personal → 0 facts), `test_fail_closed` (registry + no `--account` → rc 2, stderr names accounts),
  `test_single_mode_unchanged` (no registry → add/recall work), `test_account_flag_either_position`,
  `test_resolve` (name, email case-insensitive, `all`, window token with 1 account → consumed false, unknown with 2 → rc 2),
  `test_adopt_copies` (legacy fact visible in account, legacy file still present), `test_remove_keeps_db`
  (last remove deletes registry), `test_bad_names` (`All`, `all`, `a b`, duplicate email → rc 2), `test_signed_in` (creds file present → true).
- [ ] Step 2: run `python3 tests/test_accounts.py` → FAIL.
- [ ] Step 3: implement. `_default_db_path()` = old `_db_path` logic; `_ACTIVE_DB` global wins in `_db_path()`; `_migrate_legacy` uses `_default_db_path()`. `--account` on top-level parser and on each data subparser with `default=argparse.SUPPRESS`.
- [ ] Step 4: run → PASS. Step 5: commit.

### Task 2: Google side + hosted-connector guard

**Files:** Modify `.mcp.json`, `TOOLNAMES.md`, `.claude/settings.example.json`; Create `.claude/hooks/account-guard.sh`; Test: `tests/test_accounts.py`, `tests/test_team_workflows.py` (matcher).

- [ ] Step 1: tests — `test_guard_denies_in_multi` (registry → stdout has `"permissionDecision":"deny"`), `test_guard_silent_in_single` (→ `{}`); mjs: settings matcher compiles as `new RegExp`, matches `mcp__claude_ai_Gmail__search_threads`, `mcp__claude_ai_Google_Calendar__list_events`, `mcp__claude_ai_Google_Drive__create_file`; not `mcp__google-workspace__search_gmail_messages`.
- [ ] Step 2: implement: guard (deny reason: `RAHU multi-account mode: the claude.ai Google connectors are tied to one account. Use mcp__google-workspace__ tools with user_google_email.`); matcher `^mcp__claude_ai_(Gmail|Google_Calendar|Google_Drive)__`; `.mcp.json` → `${USER_GOOGLE_EMAIL:-}`; TOOLNAMES row for `start_google_auth`.
- [ ] Step 3: tests PASS; commit.

### Task 3: Workflow team binding

**Files:** Modify all 5 `.claude/workflows/*.js`; Create `tests/test_team_workflows.py` (static checks; the JS DSL can't run in Python).

**Interfaces — Consumes:** `args.account = {name, email}`. **Produces:** `teamAgent(prompt, opts)`, `MEM`, `say(msg)`, `ACC`.

- [ ] Step 1: test — for each workflow, with `args.account={name:'work',email:'me@work.example'}` and a label-keyed fake that drives every branch (messages needing reply+task, one flagged draft): every prompt starts `TEAM work — Google account me@work.example`, every `store.py` mention is `store.py --account work`, no prompt contains `other@personal.example`, `result.account === 'work'`, every log starts `[work] `. Without `args.account`: no prompt contains `TEAM `, no `--account`, `result.account` undefined. Plus lint: no `.claude/agents/*.md` `tools:` line contains `Agent` or `SendMessage`.
- [ ] Step 2: FAIL. Step 3: implement — preamble block after `meta` (throws if `args.account` lacks name/email); `agent(` → `teamAgent(`; literal `python3 .claude/memory/store.py` → `${MEM}`; `log(` → `say(`; top-level `return {` → `return { ...ACC,`.
- [ ] Step 4: PASS (and `python3 tests/test_workflow_behavior.py` (runs `tests/test_workflow_behavior.mjs` through `tests/mock-workflow-harness.mjs`) still PASS). Commit.

### Task 4: Commands, agents, skill, session hook

**Files:** Create `.claude/commands/accounts.md`; Modify the 10 existing commands, 8 agents, `skills/voice-memory/SKILL.md`, `hooks/session-start-inject-memory.sh`.

- [ ] Step 1: each command gets the account block (resolve → stop on rc 2 → single mode unchanged → else once per account, drop consumed token, pass `account:{name,email}` / prepend `team`, `[name]` report). Agents + skill: "If your prompt opens with a TEAM block, follow it exactly: put `--account <name>` right after `store.py` in every memory command and pass `user_google_email` on every Google call." Session hook: multi mode → account list only.
- [ ] Step 2: verify session hook output in both modes (temp HOME); lint test from Task 3 still PASS. Commit.

### Task 5: Docs

**Files:** `README.md`, `ROADMAP.md`, `.claude/commands/doctor.md`.

- [ ] Step 1: README "More than one Google account" section; fix Internal advice everywhere (README, doctor.md, doctor output). ROADMAP shipped entry. Commit.
