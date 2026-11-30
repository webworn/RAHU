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
    return subprocess.run(cmd, env=env, capture_output=True, text=True, input=stdin, cwd=ROOT)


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
