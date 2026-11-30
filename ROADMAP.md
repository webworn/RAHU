# RAHU — Roadmap

## ⚠️ Correction (2026-07-22 batch)

The biggest finding of this batch outranks everything below: **every Google tool name in
the repo was fictional.** All 11 names (`gmail_list_messages`, `gmail_create_draft`,
`docs_create`, `tasks_insert`, `drive_search`, …) matched *neither* the self-hosted
`workspace-mcp` server (real: `search_gmail_messages`, `draft_gmail_message`,
`create_doc`, `manage_task`, `search_drive_files`, …) *nor* the claude.ai-hosted
connectors — so every agent had **zero working Google tools on both paths**, and the
send-guard matcher, fixed twice before, was dead a **third** time (it didn't match the
real `send_gmail_message`). Root cause: names were guessed instead of verified.

Fixed by: source-verifying the workspace names from the `workspace-mcp==1.22.0` wheel
(now version-pinned in `.mcp.json`), discovering the hosted names post-OAuth, recording
both families in **`TOOLNAMES.md`** (the standing rule: never reference a Google tool
that isn't in that file), rewriting every agent grant, permission entry, skill mention,
and the guard matcher (matcher unit-tested against real positives *and* negatives).

Silver lining: the real server *has* the tools three "impossible" features needed —
`list_gmail_labels` (dynamic labeling), `manage_event` (/prep can write the Calendar
event), `search_docs`/`modify_doc_text` (real briefing-Doc dedup). All now granted.
Also discovered: hosted Gmail was believed to lack a send tool — wrong (it has `send_message`, `reply`,
`forward`; corrected in the full check, the latch now covers them) — and no
Tasks connector (action items fall back to a Doc checklist or draft on that path).

## ✅ Shipped (2026-11-27) — multi-account teams

- **One RAHU, many Google accounts** — personal Gmail and business, any domain, one
  External + Published OAuth client, no Workspace needed. `/accounts add|list|remove|signin`.
- **A team per account** — own memory file per account; `store.py` refuses unscoped calls
  once accounts exist; commands take the account first (`all` = each in turn, never mixed).
- **Team protocol** — workflows open every agent task with a TEAM block (account email +
  `--account`), tag logs/results `[name]`; agents still never message each other.
- **Guards** — `USER_GOOGLE_EMAIL` optional (unset = no silent default account); the
  account-guard hook denies the single-account claude.ai connectors in multi-account mode.
- Tests: `tests/test_accounts.py`, `tests/test_team_workflows.py` (static checks of the
  workflow source) and `tests/test_workflow_behavior.py` (Node mock harness: cursor
  advance, poison cap, stale-failcount cleanup, failure isolation for catchup + autopilot;
  mutation-checked). Two accounts have since
  signed in and learned (`/learn`); `/label`, `/catchup`, `/briefing` still need a live
  run — fold into the live end-to-end item below.

## ✅ Shipped (2026-07-22 performance batch, 13 units)

- **Dual-connector rewire** — all agents, permissions, and skills wired for both the
  pinned workspace-mcp and the hosted connectors; send-guard matcher fixed + tested.
- **Query-side cursors** — /autopilot and /catchup push their watermark into the Gmail
  query (`after:<epoch>`), so a looped run stops re-reading the whole window every pass.
- **Poison-message cap** — a message that fails drafting 3× is skipped and logged instead
  of blocking the cursor forever (with stale-failcount eviction on later success).
- **Voice hoist** — voice facts are recalled once per pass and injected into every draft
  prompt instead of N identical per-drafter recalls.
- **Briefing hardened** — settle() isolation (one failed draft no longer kills the tasks,
  preps, and the Doc), whole-message truncation (no more mid-JSON slicing), a
  `briefing:lastrun` cursor, search-then-update Doc dedup, and a real Opus re-draft pass
  for flagged high-stakes drafts (`voice-drafter-opus`).
- **learn-voice settle** — one failed learner no longer discards the other's work.
- **store.py** — `PRAGMA user_version` schema migrations; embeddings moved out of `add`
  into an offline `reindex` subcommand (no more per-invocation model cold-loads, NULL
  embeddings repairable); cosine normalized before blending; `semantic` reported honestly;
  `--key` filter pushed into SQL; `--weight` clamped; DB path honored at call time.
- **Correction loop** — `/recalibrate` diffs applied-vs-current labels and refines the
  learned `tagging` rules; **audit trail** — every applied label writes a distilled
  `audit` fact; **/stats** reads it back as a 7-day report.
- **Session hook** — injects the (actually-written) `labelmap` instead of the dead `pref`
  kind; **preflights** — /learn runs doctor automatically, /label warns when
  `settings.json` (allowlist + send-latch) is missing.
- **Mock workflow harness** (`tests/mock-workflow-harness.mjs`) — dry-runs workflows with
  scripted fake agents. `tests/test_workflow_behavior.py` uses it to assert the control flow
  of catchup and autopilot. Not yet covered: morning-briefing, learn-voice, recalibrate
  (team binding for all five is checked statically in `tests/test_team_workflows.py`).

(Earlier shipped batches and their corrections are preserved in git history — see the
2026-07-09 and 2026-07-17 entries in prior revisions of this file.)

## 🟠 High
- **Live end-to-end validation.** This batch was verified with CLI + mock-harness tests
  only (no Google account on the dev machine). First session on a real inbox:
  `/doctor` → `/learn` → `/label dry-run` → `/label`, then `/catchup` twice (assert no
  duplicate drafts) and `/briefing` twice (assert one Doc). Real hosted tool *behavior*
  (arg shapes, thread vs message granularity) may still surprise where names no longer can.
- **Confidence threshold / review queue.** Hold low-confidence labels under a
  `RAHU/needs-review` label instead of applying, so trust builds gradually.

## 🟡 Medium
- **Undo.** The audit trail now exists; add "undo last labeling run" on top of it.
- **Evening briefing** is threaded through (`mode`) but the workflow is still named
  `rahu-morning-briefing` and the evening content ordering (what shipped / what's open)
  isn't specialized. Finish + rename.
- **Hosted draft-dedup.** Hosted Gmail exposes `list_drafts` (the workspace server has no
  equivalent granted); voice-drafter could skip threads that already carry a RAHU draft
  on that path.

## 🟢 Low
- **Windows-native portability.** Hooks are `.sh` and run under Git Bash (`bash` must be on
  PATH; `.gitattributes` pins them to LF, hook paths use `$CLAUDE_PROJECT_DIR`, and the
  guards check both `$HOME` and `$USERPROFILE`). Verified on Windows 11 + Git Bash. Native
  `.cmd` equivalents are still not shipped; WSL's `bash.exe` would see a different `$HOME`.
- **Prune stale Dimension references** — Dimension.dev wound down 2026-05-20; the
  comparisons in skills/workflows still read as if it were live.
