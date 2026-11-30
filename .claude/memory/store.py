#!/usr/bin/env python3
"""
Local, open-source, token-efficient memory store  ("supermemory"-style).
=========================================================================

Why this exists
---------------
Agents must know the *user's* context — writing voice, tagging conventions,
contacts, deals — WITHOUT re-reading whole email threads every run (expensive,
token-heavy). This store keeps a small set of *distilled facts* and returns only
the few relevant to the current task. That is the whole token-efficiency trick:
retrieve K compact facts, not N raw emails.

Design
------
* Pure local. One SQLite file, kept OUTSIDE the repo clone at `~/.rahu/memory.db`
  (override: `RAHU_MEMORY_DB`) so a re-clone or `git clean` can't wipe a profile that
  took real mail to build. No server, no SaaS, no API key.
* Inspired by the open-source `supermemory` project (supermemoryai/supermemory)
  but reduced to a single file so it runs anywhere `python3` exists.
* Semantic recall via `sentence-transformers` IF installed; otherwise a
  deterministic keyword/recency fallback. Either way the CLI contract is stable.
* Facts are namespaced by `kind` so each agent pulls only its slice:
      voice      - the user's writing-style profile (greetings, sign-offs, tone)
      tagging    - learned Gmail-label rules ("invoices -> Finance/Invoices")
      contact    - per-person facts (role, relationship, last topic)
      deal       - CRM / pipeline / IC-memo context
      pref       - standing user preferences ("never auto-send to investors").
                   USER-FACING: injected into every session as "Standing prefs" by
                   session-start-inject-memory.sh, so keep machine bookkeeping OUT of it.
      thread     - durable summary of a long email thread (so we don't re-read it)
      labelmap   - the user's learned label STRUCTURE (which group is pick-one)
      cursor     - internal bookkeeping (e.g. autopilot:watermark). Deliberately its own
                   kind: it used to squat in `pref`, where it was surfaced to every agent
                   as if it were a standing user preference.

CLI (stable contract — agents call these via Bash)
--------------------------------------------------
  add      --kind K --key NAME --text "FACT" [--source URL] [--weight 1.0]
  recall   --kind K [--query "..."] [--key NAME] [--k 6] [--max-chars 1200]
  list     [--kind K] [--limit 50]
  forget   --id N            |  --kind K --key NAME
  stats
  reindex                    - compute embeddings for rows still missing one
  doctor                    - first-run preflight: checks python3/uvx/OAuth env/store
  accounts add NAME EMAIL [--adopt] | list | remove NAME | resolve [TOKEN]

Multi-account mode (on once any account is registered in ~/.rahu/accounts.json): each
Google account gets its own profile at ~/.rahu/accounts/<name>/memory.db, and every data
command above MUST say which one with `--account NAME|EMAIL` (before or after the
subcommand). Without it the call is refused (exit 2) — never guessed — so one account's
team can't read or write another's profile.

`recall` is the hot path: returns compact JSON the agent drops straight into
context. `--max-chars` hard-caps the payload so a recall can never blow a budget.

Embeddings are NOT computed at `add` time on purpose: loading the
sentence-transformers model costs ~2-5s and hundreds of MB, and the workflow
fan-out does many `add`s at once — paying that per write would be brutal. So
`add` stays model-free and leaves `embedding` NULL; a single `reindex` run loads
the model once and back-fills every NULL row. Until then (or with the lib
absent) `recall` transparently uses the keyword/recency fallback.

All writes are idempotent on (kind,key): re-adding the same key UPDATES the fact
(so the "dynamic, learned-from-email-trails" profile stays fresh, not duplicated).
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import quote

def _default_db_path():
    """Where the single-account learned profile lives.

    NOT inside the repo clone: the profile is expensive to build (/learn reads your
    real mail) and must survive a re-clone, a moved folder, or `git clean -xdf`.
    Override with RAHU_MEMORY_DB to relocate or to share one profile across clones.
    """
    env = os.environ.get("RAHU_MEMORY_DB")
    return Path(env).expanduser() if env else Path.home() / ".rahu" / "memory.db"


# Set by main() from --account; wins over RAHU_MEMORY_DB so one account can never read
# another's (or the single-account) profile.
_ACTIVE_DB = None


def _db_path():
    return _ACTIVE_DB or _default_db_path()


# --------------------------------------------------------------------------- #
# accounts (multi-account mode) — one isolated profile per Google account.
# Mode is "multi" exactly when the registry file exists; the account-guard hook keys
# off that file too, so it is deleted when the last account is removed.
# --------------------------------------------------------------------------- #

ACCOUNT_NAME_RE = re.compile(r"^[a-z0-9-]{1,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATA_CMDS = ("add", "recall", "list", "forget", "stats", "reindex")


def _rahu_home():
    return Path.home() / ".rahu"


def _registry_path():
    return _rahu_home() / "accounts.json"


def _account_db(name):
    return _rahu_home() / "accounts" / name / "memory.db"


def _load_accounts():
    p = _registry_path()
    return json.loads(p.read_text()) if p.exists() else {}


def _save_accounts(accts):
    p = _registry_path()
    if not accts:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(accts, indent=2))
    os.replace(tmp, p)  # atomic: a crash never leaves a half-written registry


def _find_account(token, accts):
    """name exact, or email case-insensitive → (name, email) | None."""
    if token in accts:
        return token, accts[token]
    for n, e in accts.items():
        if e.lower() == (token or "").lower():
            return n, e
    return None


def _die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def _creds_dir():
    for v in ("WORKSPACE_MCP_CREDENTIALS_DIR", "GOOGLE_MCP_CREDENTIALS_DIR"):
        if os.environ.get(v):
            return Path(os.environ[v]).expanduser()
    return Path.home() / ".google_workspace_mcp" / "credentials"


def _signed_in(email):
    # Same filename rule as workspace-mcp 1.22.0 auth/credential_store.py.
    return (_creds_dir() / f"{quote(email, safe='@._-')}.json").exists()


def _fact_count(db):
    if not db.exists():
        return 0
    with sqlite3.connect(db) as c:
        try:
            return c.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        except sqlite3.OperationalError:
            return 0


def _team_block(name, email):
    """The TEAM header every agent task in this account's run starts with (spec §3).
    Workflows build the same text in JS; keep the two in step."""
    return "\n".join([
        f"TEAM {name} — Google account {email}",
        f'- Pass user_google_email="{email}" on EVERY mcp__google-workspace__ call.',
        "- Use ONLY mcp__google-workspace__ tools. Never the claude_ai Gmail / Google_Calendar / "
        "Google_Drive tools — they are connected to a different account.",
        f"- Every memory call: python3 .claude/memory/store.py --account {name} <cmd> …",
        "- Never read, label, draft, or write anything in another account.",
    ])


def cmd_accounts(a):
    accts = _load_accounts()
    names = ", ".join(accts) or "none"

    if a.action == "add":
        name, email = a.name, a.email
        if name == "all" or not ACCOUNT_NAME_RE.match(name):
            _die(f"bad account name {name!r}: use 1-32 of a-z 0-9 - ('all' is reserved)")
        if not EMAIL_RE.match(email):
            _die(f"bad email {email!r}")
        if name in accts:
            _die(f"account {name!r} already registered ({accts[name]})")
        if _find_account(email, accts):
            _die(f"{email} is already registered as {_find_account(email, accts)[0]!r}")
        db = _account_db(name)
        if a.adopt:
            src = _default_db_path()
            if not src.exists():
                _die(f"nothing to adopt: no single-account profile at {src}")
            if db.exists():
                _die(f"account {name!r} already has a profile at {db}; refusing to overwrite it")
            db.parent.mkdir(parents=True, exist_ok=True)
            # sqlite backup, not a file copy: it carries un-checkpointed WAL writes too.
            with sqlite3.connect(src) as s, sqlite3.connect(db) as d:
                s.backup(d)
        accts[name] = email
        _save_accounts(accts)
        print(json.dumps({"ok": True, "name": name, "email": email, "db": str(db),
                          "adopted": bool(a.adopt)}))

    elif a.action == "list":
        print(json.dumps({"accounts": [
            {"name": n, "email": e, "facts": _fact_count(_account_db(n)), "signed_in": _signed_in(e)}
            for n, e in accts.items()]}))

    elif a.action == "remove":
        if a.name not in accts:
            _die(f"no account {a.name!r} (registered: {names})")
        del accts[a.name]
        _save_accounts(accts)
        print(json.dumps({"ok": True, "kept_db": str(_account_db(a.name))}))

    elif a.action == "resolve":
        # Commands pass the first token of their arguments. It may be an account, 'all',
        # or just the command's own argument (a window like '1d') — `consumed` says which.
        tok = (a.token or "").strip()
        if not accts:
            # 'all' still means "every account" — here that's the one single profile.
            print(json.dumps({"mode": "single", "accounts": [], "consumed": tok == "all"}))
            return
        def entry(n):
            return {"name": n, "email": accts[n], "team": _team_block(n, accts[n])}
        if tok == "all":
            picked, consumed = list(accts), True
        elif _find_account(tok, accts):
            picked, consumed = [_find_account(tok, accts)[0]], True
        elif len(accts) == 1:
            picked, consumed = list(accts), False
        else:
            _die(f"which account? Start the command with one of: {names} (or 'all')")
        print(json.dumps({"mode": "multi", "accounts": [entry(n) for n in picked],
                          "consumed": consumed}))


# Resolved LAZILY (via _db_path()) on every _conn()/main() call, NOT frozen at import:
# a caller that sets RAHU_MEMORY_DB after this module loads (tests, embedded use) must
# still be honored, and the same process may target different DBs across calls.
_LEGACY_DB = Path(__file__).with_name("memory.db")  # pre-2026-07 location, inside the clone


def _migrate_legacy():
    """One-time lift of a profile from the old in-clone location. Sidecars included —
    WAL's -wal/-shm hold real data, so moving only the .db can lose recent writes."""
    db = _default_db_path()
    if db.exists() or not _LEGACY_DB.exists():
        return
    import shutil
    db.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        src = Path(str(_LEGACY_DB) + suffix)
        if src.exists():
            shutil.move(str(src), str(Path(str(db) + suffix)))  # shutil: may cross devices
    print(f"[rahu] moved your learned profile out of the repo → {db}", file=sys.stderr)

# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #

# Bump this when the schema changes AND add a matching `if v < N:` block in
# _migrate_schema(). The DB lives at ~/.rahu/memory.db and outlives repo clones, so
# every migration must be safe to run against a DB that already holds real facts.
SCHEMA_VERSION = 1


def _migrate_schema(c):
    """`PRAGMA user_version` migration scaffold.

    user_version 0 = an *unversioned* DB: either brand-new, or one written before this
    versioning existed (which already has the `facts` table from the old
    CREATE-on-connect). Migrations run in order from the DB's current version up to
    SCHEMA_VERSION; each step is guarded by IF NOT EXISTS so it's idempotent and never
    clobbers existing data. To evolve the schema later: bump SCHEMA_VERSION and append a
    new `if v < N:` block — do NOT edit a migration that has already shipped.
    """
    v = c.execute("PRAGMA user_version").fetchone()[0]
    if v >= SCHEMA_VERSION:
        return
    if v < 1:
        # v0 -> v1: baseline schema. IF NOT EXISTS makes this a no-op DDL on legacy DBs
        # that already carry the table, so their rows survive the version bump untouched.
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                kind      TEXT NOT NULL,
                key       TEXT NOT NULL,
                text      TEXT NOT NULL,
                source    TEXT,
                weight    REAL DEFAULT 1.0,
                updated   REAL NOT NULL,
                embedding TEXT,                      -- json float list, or NULL
                UNIQUE(kind, key)
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_kind ON facts(kind)")
    # (future) if v < 2: c.execute("ALTER TABLE facts ADD COLUMN ...")
    c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")  # PRAGMA can't bind params; int is ours
    c.commit()  # persist the bump + DDL even for otherwise read-only callers


def _conn():
    db = _db_path()  # resolved per call so a late-set RAHU_MEMORY_DB is honored
    db.parent.mkdir(parents=True, exist_ok=True)
    # busy_timeout + WAL so the workflow fan-out (parallel()/pipeline() spawns many
    # agents that each `store.py add` at once) doesn't hit "database is locked".
    c = sqlite3.connect(db, timeout=5.0)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    _migrate_schema(c)
    return c


# --------------------------------------------------------------------------- #
# optional semantic layer (graceful fallback to keyword scoring)
# --------------------------------------------------------------------------- #

# Kinds worth embedding for semantic recall. Bookkeeping kinds (cursor), standing
# prefs, and label STRUCTURE are excluded — they're matched by kind/key, not by meaning.
EMBED_KINDS = ("voice", "tagging", "contact", "deal", "thread")

_MODEL = None

def _embed(text):
    """Return a list[float] embedding, or None if sentence-transformers is absent.

    Guarded by _semantic_available() FIRST so the (~2-5s, hundreds-of-MB) model is never
    even reached for on a machine without the lib. The model is memoised in _MODEL, but
    that memo is per-process: only paths that genuinely need it (recall --query, reindex)
    call this — everything else stays model-free."""
    if not _semantic_available():
        return None
    global _MODEL
    try:
        if _MODEL is None:
            from sentence_transformers import SentenceTransformer  # type: ignore
            _MODEL = SentenceTransformer("all-MiniLM-L6-v2")
        return [float(x) for x in _MODEL.encode(text, normalize_embeddings=True)]
    except Exception:
        return None


def _semantic_available():
    """Is sentence-transformers importable? Checked WITHOUT loading the model."""
    import importlib.util
    return importlib.util.find_spec("sentence_transformers") is not None


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def _keyword_score(query, text):
    """Deterministic fallback: token overlap, lightly length-normalised."""
    q = {w for w in query.lower().split() if len(w) > 2}
    if not q:
        return 0.0
    t = text.lower()
    hits = sum(1 for w in q if w in t)
    return hits / len(q)


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #

MAX_FACT_CHARS = 2000  # facts are DISTILLED patterns, not raw email bodies — enforce it.
WEIGHT_MAX = 3.0        # --weight is blended (s*2 + weight*0.3 + ...); unbounded weight
                        # lets one fact bury relevance, so clamp it to [0, WEIGHT_MAX].


def cmd_add(a):
    if len(a.text) > MAX_FACT_CHARS:
        a.text = a.text[: MAX_FACT_CHARS - 1].rstrip() + "…"
    if not (0.0 <= a.weight <= WEIGHT_MAX):
        clamped = min(WEIGHT_MAX, max(0.0, a.weight))
        print(f"[rahu] --weight {a.weight} out of [0, {WEIGHT_MAX}] — clamped to {clamped}",
              file=sys.stderr)
        a.weight = clamped
    # NOTE: no embedding computed here on purpose — `add` stays model-free (see module
    # docstring). Insert embedding NULL; `reindex` back-fills it. On an UPDATE we keep the
    # existing embedding only if the text is unchanged, else NULL it so it gets recomputed.
    with _conn() as c:
        c.execute(
            """
            INSERT INTO facts(kind,key,text,source,weight,updated,embedding)
            VALUES(?,?,?,?,?,?,NULL)
            ON CONFLICT(kind,key) DO UPDATE SET
                text=excluded.text, source=excluded.source,
                weight=excluded.weight, updated=excluded.updated,
                embedding=CASE WHEN facts.text=excluded.text THEN facts.embedding ELSE NULL END
            """,
            (a.kind, a.key, a.text, a.source, a.weight, time.time()),
        )
    print(json.dumps({"ok": True, "kind": a.kind, "key": a.key}))


def cmd_recall(a):
    # Filter in SQL (kind AND/OR key), not in Python: no reason to SELECT the whole table
    # and drop rows afterwards — the WHERE does it in one pass and returns only what we need.
    where, params = [], []
    if a.kind:
        where.append("kind=?"); params.append(a.kind)
    if a.key:
        where.append("key=?"); params.append(a.key)
    q = "SELECT id,kind,key,text,source,weight,updated,embedding FROM facts"
    if where:
        q += " WHERE " + " AND ".join(where)
    with _conn() as c:
        rows = c.execute(q, params).fetchall()

    scored = []
    # Only reach for the model when there's a query AND the lib is present; otherwise
    # qemb stays None and every row falls through to the keyword/recency fallback.
    qemb = _embed(a.query) if a.query else None
    semantic_used = False  # true ONLY if cosine actually scored against a stored embedding
    for r in rows:
        _id, kind, key, text, source, weight, updated, emb = r
        if a.query:
            if qemb and emb:
                # cosine ∈ [-1,1] but _keyword_score ∈ [0,1]; they're ranked together, so
                # map cosine to [0,1] via (c+1)/2 before blending — else negatives skew it.
                s = (_cosine(qemb, json.loads(emb)) + 1.0) / 2.0
                semantic_used = True
            else:
                s = _keyword_score(a.query, text)
        else:
            s = 0.0
        # blend relevance with the fact's own weight + a gentle recency nudge
        recency = 1.0 / (1.0 + (time.time() - updated) / 86400.0 / 30.0)  # ~month half-life
        scored.append((s * 2 + weight * 0.3 + recency * 0.2, r))

    scored.sort(key=lambda x: x[0], reverse=True)

    out, used = [], 2  # 2 = the enclosing [] of the facts array, so `used` == its real length
    for _, r in scored[: a.k]:
        _id, kind, key, text, source, weight, updated, _ = r
        # Budget against the SERIALIZED size, envelope included. Counting only
        # text+key under-reported every chunk by the id/kind/source JSON around it,
        # so --max-chars was a soft cap wearing a "hard cap" comment.
        chunk = {"id": _id, "kind": kind, "key": key, "text": ""}
        if source:
            chunk["source"] = source
        overhead = len(json.dumps(chunk, ensure_ascii=False))
        sep = 2 if out else 0  # json.dumps joins list items with ", " — two chars, not one
        budget = a.max_chars - used - overhead - sep
        if budget <= 0:
            break
        if len(text) > budget:  # truncate an oversized fact to fit rather than skip it
            text = text[: max(0, budget - 1)].rstrip() + "…"
        chunk["text"] = text
        used += sep + overhead + len(text)
        out.append(chunk)
    print(json.dumps({"facts": out, "chars": used, "semantic": semantic_used}, ensure_ascii=False))


def cmd_list(a):
    with _conn() as c:
        q = "SELECT id,kind,key,substr(text,1,80),updated FROM facts"
        args = ()
        if a.kind:
            q += " WHERE kind=?"
            args = (a.kind,)
        q += " ORDER BY updated DESC LIMIT ?"
        rows = c.execute(q, args + (a.limit,)).fetchall()
    for r in rows:
        print(f"[{r[0]:>4}] {r[1]:<8} {r[2]:<28} {r[3]}")


def cmd_forget(a):
    with _conn() as c:
        if a.id:
            c.execute("DELETE FROM facts WHERE id=?", (a.id,))
        elif a.kind and a.key:
            c.execute("DELETE FROM facts WHERE kind=? AND key=?", (a.kind, a.key))
        else:
            sys.exit("forget needs --id OR (--kind AND --key)")
    print(json.dumps({"ok": True}))


def cmd_stats(a):
    with _conn() as c:
        rows = c.execute("SELECT kind,COUNT(*) FROM facts GROUP BY kind").fetchall()
        total = c.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    print(json.dumps({"total": total, "by_kind": dict(rows),
                      "semantic_available": _semantic_available()}))


def cmd_reindex(a):
    """Back-fill embeddings for embeddable rows that don't have one yet.

    Two jobs in one: (1) the primary indexing pass — `add` leaves `embedding` NULL, so
    this is what actually makes semantic recall work; (2) the repair path — before this
    existed, a transient embed failure left a row NULL forever with no way to retry.
    Loads the model ONCE for the whole batch. Degrades gracefully (clear message, exit 0)
    when sentence-transformers isn't installed — keyword recall needs no embeddings."""
    if not _semantic_available():
        print("reindex: sentence-transformers not installed — nothing to do. "
              "Recall uses the keyword/recency fallback, which needs no embeddings.")
        sys.exit(0)
    placeholders = ",".join("?" * len(EMBED_KINDS))
    fixed, skipped = 0, 0
    with _conn() as c:
        rows = c.execute(
            f"SELECT id,text FROM facts WHERE embedding IS NULL AND kind IN ({placeholders})",
            EMBED_KINDS,
        ).fetchall()
        for _id, text in rows:
            emb = _embed(text)
            if emb:
                c.execute("UPDATE facts SET embedding=? WHERE id=?", (json.dumps(emb), _id))
                fixed += 1
            else:
                skipped += 1  # embed returned None (e.g. model load failed) — retryable later
    print(json.dumps({"ok": True, "fixed": fixed, "skipped": skipped,
                      "candidates": fixed + skipped}))


def cmd_doctor(a):
    """First-run preflight. Catches the confusing failures BEFORE the user hits them:
    a missing `uvx` (the .mcp.json server can't start), unset OAuth vars (it starts but
    can't authenticate), an unwritable store, or an un-learned profile."""
    import shutil

    core_blockers, workspace_gaps = [], []

    def chk(passed, label, hint=None, bucket=None):
        if not passed and bucket is not None:
            bucket.append(label)
        print(f"  {'✓' if passed else '✗'} {label}")
        if not passed and hint:
            print(f"      → {hint}")

    print("RAHU doctor\n")

    accts = _load_accounts()
    multi = bool(accts)
    db = _db_path()
    print("Core (always required)")
    chk(sys.version_info >= (3, 8), f"python3 {sys.version.split()[0]}",
        "RAHU needs Python 3.8+", core_blockers)
    if multi and not a.account:
        # Don't open (and so create) a single-account DB in multi-account mode.
        home = _rahu_home()
        chk(os.access(home, os.W_OK), f"memory home writable ({home})",
            f"check permissions on {home}", core_blockers)
        n = sum(_fact_count(_account_db(x)) for x in accts)
    else:
        try:
            with _conn() as c:
                c.execute("SELECT 1")
                n = c.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            store_ok = True
        except Exception as e:
            store_ok, n = False, 0
            chk(False, "memory store writable", f"{e} — check permissions on {db.parent}",
                core_blockers)
        if store_ok:
            chk(True, f"memory store writable ({db})")
        if not multi:
            chk(n > 0, f"learned profile ({n} facts)",
                "run /learn first — it builds your profile from your OWN Gmail")

    if multi:
        print("\nAccounts (multi-account mode — one isolated team per account)")
        for name in ([a.account] if a.account else list(accts)):
            email = accts[name]
            signed = _signed_in(email)
            facts = _fact_count(_account_db(name))
            chk(signed, f"{name} <{email}> — {'signed in' if signed else 'not signed in'}",
                f"run /accounts signin {name} — and sign in as {email} in the browser",
                workspace_gaps)
            chk(facts > 0, f"{name} learned profile ({facts} facts)", f"run /learn {name}")

    print("\nFull Google Workspace path (.mcp.json — Gmail+Calendar+Tasks+Drive+Docs)")
    # Two ways to connect Google — this section only checks the self-hosted one:
    print("  There are two ways to connect Google; this section checks the self-hosted path:")
    print("    · self-hosted workspace-mcp   — FULL: Gmail+Calendar+Tasks+Drive+Docs;")
    print("                                    needs uvx + OAuth env (checked below).")
    print("    · claude.ai-hosted connectors — zero-setup via /mcp, but Gmail/Calendar/Drive")
    print("                                    only (no Tasks). Skip this section if you use it.")
    uvx = shutil.which("uvx")
    chk(bool(uvx), f"uvx {'→ ' + uvx if uvx else 'NOT FOUND'}",
        "install uv (it provides uvx):  curl -LsSf https://astral.sh/uv/install.sh | sh",
        workspace_gaps)
    env_vars = ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET") + (() if multi else ("USER_GOOGLE_EMAIL",))
    for v in env_vars:
        chk(bool(os.environ.get(v)), f"${v}",
            f"export {v}=...   (Google Cloud Console → Credentials → OAuth desktop client)",
            workspace_gaps)
    if multi:
        chk(not os.environ.get("USER_GOOGLE_EMAIL"), "$USER_GOOGLE_EMAIL unset (multi-account)",
            "unset it — it is a silent default account, so a Google call that forgets "
            "user_google_email would land in that inbox instead of failing",
            workspace_gaps)
    # Can't be checked locally — Google exposes no API for a client's publishing status —
    # so warn unconditionally: a Testing-status client expires tokens every 7 days.
    print("  · consent screen must be PUBLISHED (Production) — a client left in Testing status")
    print("    expires its tokens 7 days after consent (weekly re-login, surfaces as")
    print("    `invalid_grant`). Unverified Production is fine for a personal client.")
    print("  · user type: External lets ANY Google account sign in (personal Gmail or any")
    print("    company domain). Internal admits only accounts on that one Workspace domain.")

    print("\nSafety")
    settings = Path(__file__).resolve().parents[1] / "settings.json"
    chk(settings.exists(), f"send-guard registered ({settings.name})",
        "the send-latch lives in settings.example.json and is INERT until you copy it:\n"
        "        cp .claude/settings.example.json .claude/settings.json\n"
        "      Until then nothing in RAHU blocks a send — only Claude Code's own prompting.")
    if multi:
        guarded = settings.exists() and "account-guard" in settings.read_text()
        chk(guarded, "account-guard registered (blocks the single-account claude.ai connectors)",
            "copy settings.example.json again (or merge its account-guard hook) into settings.json")

    print("\nOptional")
    print(f"  · semantic recall: {'available' if _semantic_available() else 'off — keyword fallback (fine, and faster per call)'}")
    tz = os.environ.get("WORKSPACE_MCP_DEFAULT_TIMEZONE")
    print(f"  · timezone: {tz or 'unset → server defaults to UTC (export WORKSPACE_MCP_DEFAULT_TIMEZONE=Asia/Kolkata to change)'}")

    print()
    if core_blockers:
        print("NOT READY — fix the ✗ items under Core above, then re-run this.")
    elif workspace_gaps:
        print("Core is fine, but the .mcp.json Google server is INCOMPLETE:")
        print(f"  missing: {', '.join(workspace_gaps)}")
        print("  → finish those for the full experience (Tasks/Docs, /briefing, /memo), OR")
        print("  → run /mcp and pick the hosted Gmail connector — zero setup, but")
        print("    labeling + drafting only (no Tasks/Docs).")
    elif n == 0:
        nxt = "/learn <account>, then /label <account>" if multi else "/learn, then /label"
        print(f"Environment is ready. Next: run {nxt}.")
    else:
        print("All good — you're ready. Try /label dry-run.")
    sys.exit(1 if core_blockers else 0)


def _force_utf8_output():
    # Windows consoles default to cp1252, which can't print the doctor's ✓/✗ marks
    # (UnicodeEncodeError). Output is JSON/text for humans and agents; make it UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main():
    _force_utf8_output()
    global _ACTIVE_DB
    # --account is accepted before OR after the subcommand (agents write both). The
    # subparser copy uses SUPPRESS so it can't overwrite a value given up front.
    acct = argparse.ArgumentParser(add_help=False)
    acct.add_argument("--account", default=argparse.SUPPRESS,
                      help="account name or email (required once accounts are registered)")

    p = argparse.ArgumentParser(prog="memory")
    p.add_argument("--account", help="account name or email (required once accounts are registered)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", parents=[acct]); a.add_argument("--kind", required=True)
    a.add_argument("--key", required=True); a.add_argument("--text", required=True)
    a.add_argument("--source"); a.add_argument("--weight", type=float, default=1.0)
    a.set_defaults(fn=cmd_add)

    r = sub.add_parser("recall", parents=[acct]); r.add_argument("--kind"); r.add_argument("--query")
    r.add_argument("--key"); r.add_argument("--k", type=int, default=6)
    r.add_argument("--max-chars", type=int, default=1200, dest="max_chars")
    r.set_defaults(fn=cmd_recall)

    l = sub.add_parser("list", parents=[acct]); l.add_argument("--kind")
    l.add_argument("--limit", type=int, default=50)
    l.set_defaults(fn=cmd_list)

    f = sub.add_parser("forget", parents=[acct]); f.add_argument("--id", type=int)
    f.add_argument("--kind"); f.add_argument("--key"); f.set_defaults(fn=cmd_forget)

    s = sub.add_parser("stats", parents=[acct]); s.set_defaults(fn=cmd_stats)

    ri = sub.add_parser("reindex", parents=[acct]); ri.set_defaults(fn=cmd_reindex)

    d = sub.add_parser("doctor", parents=[acct]); d.set_defaults(fn=cmd_doctor)

    ac = sub.add_parser("accounts", help="register / list / remove / resolve Google accounts")
    acs = ac.add_subparsers(dest="action", required=True)
    x = acs.add_parser("add"); x.add_argument("name"); x.add_argument("email")
    x.add_argument("--adopt", action="store_true",
                   help="copy the existing single-account profile into this account")
    x = acs.add_parser("list")
    x = acs.add_parser("remove"); x.add_argument("name")
    x = acs.add_parser("resolve"); x.add_argument("token", nargs="?", default="")
    ac.set_defaults(fn=cmd_accounts)

    args = p.parse_args()
    _migrate_legacy()  # before any _conn(), or an empty new DB would mask the old one

    # Scope to one account. Fail closed: once any account is registered, a data command
    # that doesn't say which account it is for is refused rather than guessed.
    if args.cmd in DATA_CMDS or args.cmd == "doctor":
        accts = _load_accounts()
        if args.account:
            if not accts:
                _die(f"--account {args.account}: no accounts registered (single-account mode). "
                     "Add one with: store.py accounts add <name> <email>")
            hit = _find_account(args.account, accts)
            if not hit:
                _die(f"unknown account {args.account!r} (registered: {', '.join(accts)})")
            args.account = hit[0]
            _ACTIVE_DB = _account_db(hit[0])
        elif accts and args.cmd != "doctor":
            _die(f"multi-account mode: pass --account (one of: {', '.join(accts)})")
    args.fn(args)


if __name__ == "__main__":
    main()
