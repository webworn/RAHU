#!/usr/bin/env python3
"""Multi-account checks for store.py + account-guard.sh. Plain asserts, no framework.

Every test gets a fresh temp HOME, so ~/.rahu and ~/.google_workspace_mcp are sandboxed.
Run: python3 tests/test_accounts.py
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / ".claude" / "memory" / "store.py"
GUARD = ROOT / ".claude" / "hooks" / "account-guard.sh"


def run(home, *args, stdin=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("RAHU_MEMORY_DB", "WORKSPACE_MCP_CREDENTIALS_DIR",
                        "GOOGLE_MCP_CREDENTIALS_DIR", "USER_GOOGLE_EMAIL")}
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)  # Windows: Path.home() ignores HOME, which would leak into the real ~/.rahu
    cmd = ["bash", str(GUARD)] if args and args[0] == "GUARD" else [sys.executable, str(STORE), *args]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          input=stdin, cwd=ROOT)  # store.py emits UTF-8; the default would be cp1252 on Windows


def ok(p):
    assert p.returncode == 0, f"rc={p.returncode}\nstdout={p.stdout}\nstderr={p.stderr}"
    return p


def two_accounts(home):
    ok(run(home, "accounts", "add", "work", "me@work.example"))
    ok(run(home, "accounts", "add", "personal", "Me@Personal.example"))


def test_isolation(home):
    two_accounts(home)
    ok(run(home, "--account", "work", "add", "--kind", "voice", "--key", "k", "--text", "work voice"))
    got = json.loads(ok(run(home, "--account", "personal", "recall", "--kind", "voice")).stdout)
    assert got["facts"] == [], got
    got = json.loads(ok(run(home, "--account", "work", "recall", "--kind", "voice")).stdout)
    assert [f["text"] for f in got["facts"]] == ["work voice"], got
    assert (home / ".rahu" / "accounts" / "work" / "memory.db").exists()


def test_fail_closed(home):
    two_accounts(home)
    for sub in (["add", "--kind", "voice", "--key", "k", "--text", "x"], ["recall", "--kind", "voice"],
                ["list"], ["forget", "--id", "1"], ["stats"], ["reindex"]):
        p = run(home, *sub)
        assert p.returncode == 2, (sub, p.returncode, p.stderr)
        assert "--account" in p.stderr and "work" in p.stderr and "personal" in p.stderr, p.stderr
    p = run(home, "--account", "nobody", "stats")
    assert p.returncode == 2 and "nobody" in p.stderr, p.stderr


def test_single_mode_unchanged(home):
    ok(run(home, "add", "--kind", "voice", "--key", "k", "--text", "solo"))
    got = json.loads(ok(run(home, "recall", "--kind", "voice")).stdout)
    assert [f["text"] for f in got["facts"]] == ["solo"]
    assert (home / ".rahu" / "memory.db").exists()
    assert not (home / ".rahu" / "accounts.json").exists()
    p = run(home, "--account", "work", "stats")
    assert p.returncode == 2 and "no accounts" in p.stderr.lower(), p.stderr


def test_account_flag_either_position(home):
    two_accounts(home)
    ok(run(home, "add", "--account", "work", "--kind", "pref", "--key", "a", "--text", "after"))
    ok(run(home, "--account", "work", "add", "--kind", "pref", "--key", "b", "--text", "before"))
    got = json.loads(ok(run(home, "recall", "--account", "work", "--kind", "pref")).stdout)
    assert sorted(f["text"] for f in got["facts"]) == ["after", "before"], got
    # by email, any case
    got = json.loads(ok(run(home, "--account", "ME@WORK.EXAMPLE", "stats")).stdout)
    assert got["total"] == 2, got


def test_resolve(home):
    p = json.loads(ok(run(home, "accounts", "resolve", "1d")).stdout)
    assert p == {"mode": "single", "accounts": [], "consumed": False}, p
    p = json.loads(ok(run(home, "accounts", "resolve", "all")).stdout)
    assert p == {"mode": "single", "accounts": [], "consumed": True}, p

    ok(run(home, "accounts", "add", "work", "me@work.example"))
    p = json.loads(ok(run(home, "accounts", "resolve", "1d")).stdout)
    assert p["mode"] == "multi" and p["consumed"] is False and [a["name"] for a in p["accounts"]] == ["work"]
    p = json.loads(ok(run(home, "accounts", "resolve")).stdout)
    assert [a["name"] for a in p["accounts"]] == ["work"] and p["consumed"] is False

    ok(run(home, "accounts", "add", "personal", "Me@Personal.example"))
    p = json.loads(ok(run(home, "accounts", "resolve", "me@personal.EXAMPLE")).stdout)
    a = p["accounts"]
    assert p["consumed"] is True and [x["name"] for x in a] == ["personal"], p
    team = a[0]["team"]
    assert team.startswith("TEAM personal — Google account Me@Personal.example"), team
    assert 'user_google_email="Me@Personal.example"' in team and "--account personal" in team, team

    p = json.loads(ok(run(home, "accounts", "resolve", "all")).stdout)
    assert [x["name"] for x in p["accounts"]] == ["work", "personal"] and p["consumed"] is True

    for token in ("1d", ""):
        p = run(home, "accounts", "resolve", token)
        assert p.returncode == 2 and "work" in p.stderr and "personal" in p.stderr, (token, p.stderr)


def test_adopt_copies(home):
    ok(run(home, "add", "--kind", "voice", "--key", "k", "--text", "old profile"))
    legacy = home / ".rahu" / "memory.db"
    # leave an un-checkpointed WAL write behind, the way a live session would
    c = sqlite3.connect(legacy)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("INSERT INTO facts(kind,key,text,updated) VALUES('voice','wal','in wal',0)")
    c.commit()
    ok(run(home, "accounts", "add", "work", "me@work.example", "--adopt"))
    c.close()
    got = json.loads(ok(run(home, "--account", "work", "recall", "--kind", "voice")).stdout)
    assert sorted(f["text"] for f in got["facts"]) == ["in wal", "old profile"], got
    assert legacy.exists()
    # adopting onto an account that already has a DB (removed, then re-added) is refused
    ok(run(home, "accounts", "remove", "work"))
    p = run(home, "accounts", "add", "work", "me@work.example", "--adopt")
    assert p.returncode == 2 and "already" in p.stderr.lower(), p.stderr


def test_adopt_nothing(home):
    p = run(home, "accounts", "add", "work", "me@work.example", "--adopt")
    assert p.returncode == 2 and "nothing to adopt" in p.stderr.lower(), p.stderr
    assert not (home / ".rahu" / "accounts.json").exists()


def test_remove_keeps_db(home):
    two_accounts(home)
    ok(run(home, "--account", "work", "add", "--kind", "pref", "--key", "k", "--text", "keep me"))
    out = json.loads(ok(run(home, "accounts", "remove", "work")).stdout)
    assert Path(out["kept_db"]).exists(), out
    names = [a["name"] for a in json.loads(ok(run(home, "accounts", "list")).stdout)["accounts"]]
    assert names == ["personal"], names
    ok(run(home, "accounts", "add", "work", "me@work.example"))  # re-add picks the DB back up
    got = json.loads(ok(run(home, "--account", "work", "recall", "--kind", "pref")).stdout)
    assert [f["text"] for f in got["facts"]] == ["keep me"]
    ok(run(home, "accounts", "remove", "work"))
    ok(run(home, "accounts", "remove", "personal"))
    assert not (home / ".rahu" / "accounts.json").exists()
    assert run(home, "accounts", "remove", "ghost").returncode == 2


def test_bad_input(home):
    for name, email in (("All", "a@a.example"), ("all", "a@a.example"), ("a b", "a@a.example"),
                        ("x" * 33, "a@a.example"), ("ok", "not-an-email"), ("ok", "a@b")):
        p = run(home, "accounts", "add", name, email)
        assert p.returncode == 2, (name, email, p.stderr)
    ok(run(home, "accounts", "add", "work", "me@work.example"))
    assert run(home, "accounts", "add", "work", "other@x.example").returncode == 2
    assert run(home, "accounts", "add", "dup", "ME@work.example").returncode == 2


def test_signed_in(home):
    two_accounts(home)
    creds = home / ".google_workspace_mcp" / "credentials"
    creds.mkdir(parents=True)
    (creds / "me@work.example.json").write_text("{}")
    got = {a["name"]: a["signed_in"] for a in json.loads(ok(run(home, "accounts", "list")).stdout)["accounts"]}
    assert got == {"work": True, "personal": False}, got


def test_doctor_lists_accounts(home):
    two_accounts(home)
    p = run(home, "doctor")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "Accounts" in p.stdout and "work" in p.stdout and "personal" in p.stdout, p.stdout
    assert "not signed in" in p.stdout, p.stdout


def test_guard_denies_in_multi(home):
    two_accounts(home)
    out = ok(run(home, "GUARD", stdin='{"tool_name":"mcp__claude_ai_Gmail__search_threads"}')).stdout
    assert '"permissionDecision":"deny"' in out, out


def test_guard_silent_in_single(home):
    out = ok(run(home, "GUARD", stdin='{"tool_name":"mcp__claude_ai_Gmail__search_threads"}')).stdout
    assert out.strip() == "{}", out


def _guard(env_home, env_profile, home_dir):
    """Run account-guard.sh with HOME / USERPROFILE pointed (or unset) independently."""
    env = {k: v for k, v in os.environ.items() if k not in ("HOME", "USERPROFILE")}
    if env_home is not None:
        env["HOME"] = str(env_home)
    if env_profile is not None:
        env["USERPROFILE"] = str(env_profile)
    return subprocess.run(["bash", str(GUARD)], env=env, capture_output=True, text=True, input="{}", cwd=ROOT).stdout.strip()


def test_guard_silent_on_empty_registry(home):
    # store.py treats {} as single-account mode, so the guard must not deny either.
    (home / ".rahu").mkdir()
    (home / ".rahu" / "accounts.json").write_text("{}")
    assert _guard(home, home, home) == "{}"


def test_guard_finds_registry_via_userprofile_only(home):
    # Git Bash $HOME can differ from the Windows profile dir that store.py (Python) uses.
    two_accounts(home)
    assert '"permissionDecision":"deny"' in _guard(home / "elsewhere", home, home)
    assert '"permissionDecision":"deny"' in _guard(None, home, home)


def test_guard_always_prints_a_decision(home):
    # With HOME/USERPROFILE unset Git Bash rebuilds $HOME from HOMEDRIVE/HOMEPATH (so on a real
    # machine it may find the real registry); either way the hook must print valid JSON.
    out = _guard(None, None, home)
    assert out.startswith("{") and json.loads(out) is not None, repr(out)


def test_hooks_are_lf_and_location_independent(home):
    # CRLF breaks bash ("set -uo pipefail\r"); a relative hook path breaks when cwd != repo root.
    for sh in (ROOT / ".claude" / "hooks").glob("*.sh"):
        assert b"\r" not in sh.read_bytes(), f"{sh.name} has CRLF line endings"
    assert "*.sh text eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf8")
    settings = json.loads((ROOT / ".claude" / "settings.example.json").read_text(encoding="utf8"))
    cmds = [h["command"] for entries in settings["hooks"].values() if isinstance(entries, list)
            for e in entries for h in e["hooks"]]
    assert cmds and all("CLAUDE_PROJECT_DIR" in c for c in cmds), cmds


def test_session_start_hook_survives_without_python(home):
    env = {k: v for k, v in os.environ.items() if k not in ("HOME", "USERPROFILE")}
    env.update(HOME=str(home), USERPROFILE=str(home), PATH="/usr/bin:/bin")  # no python3 here
    hook = ROOT / ".claude" / "hooks" / "session-start-inject-memory.sh"
    p = subprocess.run(["bash", str(hook)], env=env, capture_output=True, text=True, input="", cwd=ROOT)
    assert p.returncode == 0 and p.stdout.strip() == "{}", (p.returncode, p.stdout, p.stderr)


def test_reserved_and_malformed_names(home):
    for name in ("-lead", "all", "1d", "15m", "morning", "dry-run", "nul", "com1", "lpt9", "today", "ok\n"):
        p = run(home, "accounts", "add", name, "a@a.example")
        assert p.returncode == 2, (name, p.stdout, p.stderr)
    assert not (home / ".rahu" / "accounts.json").exists()
    ok(run(home, "accounts", "add", "work-2", "a@a.example"))


def test_corrupt_registry_is_a_clean_error(home):
    (home / ".rahu").mkdir()
    for bad in ("{not json", "[1,2]", '{"work": 5}', '"str"'):
        (home / ".rahu" / "accounts.json").write_text(bad)
        for args in (("accounts", "list"), ("--account", "x", "stats"), ("doctor",)):
            p = run(home, *args)
            assert p.returncode == 2 and "Traceback" not in p.stderr, (bad, args, p.returncode, p.stderr)
            assert "unreadable" in p.stderr, p.stderr


def test_corrupt_db_is_reported_not_a_crash(home):
    two_accounts(home)
    db = home / ".rahu" / "accounts" / "work" / "memory.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"this is not a sqlite database" * 20)
    p = ok(run(home, "accounts", "list"))
    row = next(a for a in json.loads(p.stdout)["accounts"] if a["name"] == "work")
    assert "db_error" in row and row["facts"] == 0, row
    assert "Traceback" not in run(home, "doctor").stderr


def _weight(home, key):
    with sqlite3.connect(home / ".rahu" / "memory.db") as c:
        w = c.execute("SELECT weight FROM facts WHERE key=?", (key,)).fetchone()[0]
    c.close()
    return w


def test_add_keeps_weight_unless_given(home):
    ok(run(home, "add", "--kind", "pref", "--key", "k", "--text", "v1", "--weight", "2.5"))
    ok(run(home, "add", "--kind", "pref", "--key", "k", "--text", "v2"))  # no --weight: keep 2.5
    assert json.loads(ok(run(home, "recall", "--kind", "pref")).stdout)["facts"][0]["text"] == "v2"
    assert _weight(home, "k") == 2.5
    ok(run(home, "add", "--kind", "pref", "--key", "k", "--text", "v3", "--weight", "0.5"))
    assert _weight(home, "k") == 0.5
    ok(run(home, "add", "--kind", "pref", "--key", "fresh", "--text", "new"))
    assert _weight(home, "fresh") == 1.0


def test_recall_max_chars_is_a_real_cap(home):
    nasty = 'He said "hi"\n' * 60  # quotes and newlines escape to longer JSON
    ok(run(home, "add", "--kind", "voice", "--key", "a", "--text", nasty))
    ok(run(home, "add", "--kind", "voice", "--key", "b", "--text", "plain " * 80))
    for cap in (150, 300, 600):
        out = ok(run(home, "recall", "--kind", "voice", "--max-chars", str(cap))).stdout
        facts_json = json.dumps(json.loads(out)["facts"], ensure_ascii=False)
        assert len(facts_json) <= cap, (cap, len(facts_json))
        assert json.loads(out)["chars"] == len(facts_json), (json.loads(out)["chars"], len(facts_json))


def test_forget_semantics(home):
    ok(run(home, "add", "--kind", "pref", "--key", "k", "--text", "v"))
    p = ok(run(home, "forget", "--kind", "pref", "--key", "nope"))  # idempotent: workflows forget stale keys
    assert json.loads(p.stdout)["deleted"] == 0 and "no matching fact" in p.stderr
    assert json.loads(ok(run(home, "forget", "--kind", "pref", "--key", "k")).stdout)["deleted"] == 1
    assert run(home, "forget").returncode != 0
    p = ok(run(home, "forget", "--id", "0"))  # --id 0 is "given", not "missing"
    assert json.loads(p.stdout)["deleted"] == 0


def test_connections_are_closed(home):
    # In-process on purpose: a child process exiting would close the handle for us. A leaked
    # handle keeps the file locked on Windows, so the delete below would fail there.
    from importlib.machinery import SourceFileLoader
    mod = SourceFileLoader("store_conn", str(STORE)).load_module()
    os.environ["RAHU_MEMORY_DB"] = str(home / "conn.db")
    try:
        with mod._conn() as c:
            c.execute("INSERT INTO facts(kind,key,text,updated) VALUES('pref','k','v',1)")
        try:
            c.execute("SELECT 1")
            raise AssertionError("connection still open after the with-block")
        except Exception as e:  # sqlite3.ProgrammingError: Cannot operate on a closed database.
            assert "closed" in str(e), e
        with mod._conn() as c2:  # and the write was committed
            assert c2.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 1
    finally:
        os.environ.pop("RAHU_MEMORY_DB", None)


def test_legacy_migration_moves_the_profile(home):
    import shutil
    legacy = ROOT / ".claude" / "memory" / "memory.db"
    assert not legacy.exists(), "unexpected real legacy db in the repo"
    src = home / "seed.db"
    c = sqlite3.connect(src)
    c.execute("CREATE TABLE facts(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, key TEXT NOT NULL, "
              "text TEXT NOT NULL, source TEXT, weight REAL DEFAULT 1.0, updated REAL NOT NULL, embedding TEXT, UNIQUE(kind,key))")
    c.execute("INSERT INTO facts(kind,key,text,updated) VALUES('voice','k','legacy fact',1)")
    c.commit()
    c.close()
    try:
        shutil.copy2(src, legacy)
        out = json.loads(ok(run(home, "recall", "--kind", "voice")).stdout)
        assert [f["text"] for f in out["facts"]] == ["legacy fact"], out
        assert not legacy.exists() and (home / ".rahu" / "memory.db").exists()
    finally:
        legacy.unlink(missing_ok=True)


def test_doctor_requires_hooks_to_be_registered(home):
    two_accounts(home)
    out = run(home, "doctor").stdout
    live = ROOT / ".claude" / "settings.json"
    assert ("✓ send-guard registered" in out) == live.exists(), out
    # a settings.json with no hooks must NOT count as registered
    from importlib.machinery import SourceFileLoader
    mod = SourceFileLoader("store_mod", str(STORE)).load_module()
    empty = home / "settings.json"
    empty.write_text('{"hooks": {}}')
    assert not mod._hook_registered(empty, "pre-send-guard")
    empty.write_text("not json")
    assert not mod._hook_registered(empty, "pre-send-guard")
    assert mod._hook_registered(ROOT / ".claude" / "settings.example.json", "pre-send-guard")


def test_list_full_keeps_the_audit_timestamp(home):
    text = "+Finance/Invoices; from:a-long-supplier-domain.example.com; to:someone-else; ts:1790000000"
    ok(run(home, "add", "--kind", "audit", "--key", "m1", "--text", text))
    assert "ts:1790000000" not in ok(run(home, "list", "--kind", "audit")).stdout  # truncated at 80
    assert "ts:1790000000" in ok(run(home, "list", "--kind", "audit", "--full")).stdout


def test_launcher_sh_loads_env(home):
    # run-rahu.sh must PARSE .env (never execute it) with the same rules as run-rahu.ps1.
    import shutil
    repo = home / "repo"
    repo.mkdir()
    shutil.copy2(ROOT / "run-rahu.sh", repo / "run-rahu.sh")
    env_lines = [
        "# comment",
        "T_A=plain",
        'T_B="quoted value"',
        "T_C='single quoted'",
        "export T_D=exported",
        "T_E=trailing # inline comment",
        'T_F="has # hash"   # and comment',
        "T_G=$(touch pwned)",
        "",
        "BROKEN LINE",
        "T_H=crlf",
    ]
    (repo / ".env").write_bytes("\r\n".join(env_lines).encode("utf-8") + b"\r\n")  # CRLF on purpose
    fake = home / "bin"
    fake.mkdir()
    (fake / "claude").write_bytes(
        b'#!/usr/bin/env bash\n'
        b'echo "A=[$T_A] B=[$T_B] C=[$T_C] D=[$T_D] E=[$T_E] F=[$T_F] H=[$T_H] ARGS=[$*] DIR=[$(basename "$PWD")]"\n')
    env = dict(os.environ)
    env["PATH"] = str(fake) + os.pathsep + env["PATH"]
    p = subprocess.run(["bash", str(repo / "run-rahu.sh"), "/doctor", "x"], env=env, capture_output=True,
                       text=True, encoding="utf-8", cwd=home)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == ("A=[plain] B=[quoted value] C=[single quoted] D=[exported] E=[trailing] "
                                "F=[has # hash] H=[crlf] ARGS=[/doctor x] DIR=[repo]"), p.stdout
    assert not (repo / "pwned").exists() and not (home / "pwned").exists(), ".env content was executed"
    assert b"\r" not in (ROOT / "run-rahu.sh").read_bytes(), "run-rahu.sh has CRLF"


if __name__ == "__main__":
    tests =[(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        with tempfile.TemporaryDirectory() as h:
            try:
                fn(Path(h))
                print(f"PASS {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
