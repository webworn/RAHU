#!/usr/bin/env python3
"""Team-binding checks for every workflow (design §3-4). Run: python3 tests/test_team_workflows.py

The workflows in .claude/workflows/*.js are a small DSL run by Claude Code's own workflow
engine, so Python cannot execute them. These are STATIC checks on the source instead:
every agent task goes through the TEAM-binding wrapper, every memory command is built from
the account-scoped MEM prefix, logs are tagged, and a half-specified account throws.
They also check the hook matcher and the agent tool grants (no agent-to-agent messaging).
To dry-run a workflow for real, use the mock harness idea in a JS runtime, or run
/label <account> dry-run inside Claude Code.
"""
import json
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".claude" / "workflows").glob("*.js"))
failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)


def code_lines(src):
    """Source lines with // comments dropped (not inside a string, good enough here)."""
    out = []
    for line in src.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("//") or stripped.startswith("*") or stripped.startswith("/*"):
            continue
        out.append(re.sub(r"(?<![:\w'\"`])//.*$", "", line))
    return out


check(len(WORKFLOWS) >= 5, f"expected >=5 workflows, found {len(WORKFLOWS)}")

for wf in WORKFLOWS:
    name = wf.name
    src = wf.read_text(encoding="utf8")
    lines = code_lines(src)
    code = "\n".join(lines)

    # 1. Account is read from args and validated: a half-specified account must throw.
    check(re.search(r"const ACCOUNT = \(args && args\.account\) \|\| null", code),
          f"{name}: ACCOUNT is not read from args.account")
    check(re.search(r"if \(ACCOUNT && !\(ACCOUNT\.name && ACCOUNT\.email\)\) throw", code),
          f"{name}: half-specified account does not throw")

    # 2. TEAM block content.
    check("TEAM ${ACCOUNT.name} — Google account ${ACCOUNT.email}" in code, f"{name}: TEAM header missing")
    check('user_google_email="${ACCOUNT.email}"' in code, f"{name}: TEAM block lacks user_google_email")
    check("--account ${ACCOUNT.name}" in code, f"{name}: TEAM/MEM lacks --account")
    check("Never the claude_ai Gmail" in code, f"{name}: TEAM block does not forbid the claude.ai connectors")

    # 3. MEM prefix is account-scoped when an account is bound, plain otherwise.
    m = re.search(r"const MEM = ACCOUNT \? `python3 \.claude/memory/store\.py --account \$\{ACCOUNT\.name\}` : 'python3 \.claude/memory/store\.py'", code)
    check(m, f"{name}: MEM is not 'scoped if ACCOUNT else plain'")

    # 4. Every agent task goes through teamAgent: the only bare agent( is inside its definition.
    check(re.search(r"const teamAgent = \(prompt, opts\) => agent\(TEAM \+ prompt, opts\)", code),
          f"{name}: teamAgent wrapper missing or changed")
    bare = [l for l in lines if re.search(r"(?<![\w.])agent\(", l) and "const teamAgent" not in l]
    check(not bare, f"{name}: bare agent() call bypasses the TEAM block: {bare[:1]}")

    # 5. No hand-written store.py commands: only MEM may name the script.
    stray = [l.strip() for l in lines
             if "store.py" in l and not l.lstrip().startswith("const MEM")
             and "store.py --account ${ACCOUNT.name}" not in l]  # the TEAM block's own instruction
    check(not stray, f"{name}: unscoped store.py command: {stray[:1]}")

    # 6. Logs go through say() (tags [account]); the result carries the account.
    bare_log = [l.strip() for l in lines if re.search(r"(?<![\w.])log\(", l) and "const say" not in l]
    check(not bare_log, f"{name}: untagged log() call: {bare_log[:1]}")
    check("const say = (msg) => log(ACCOUNT ? `[${ACCOUNT.name}] ${msg}` : msg)" in code, f"{name}: say() does not tag logs")
    check("...ACC" in code, f"{name}: result does not carry the account (...ACC)")
    check(re.search(r"const ACC = ACCOUNT \? \{ account: ACCOUNT\.name \} : \{\}", code),
          f"{name}: ACC is not account-or-empty")

# Guard matcher (settings.example.json) compiles and hits only hosted Google tools.
# (JS RegExp rejects a leading (?i); Python would accept it, so ban it explicitly.)
settings = json.loads((ROOT / ".claude" / "settings.example.json").read_text(encoding="utf8"))
guard = next((h for h in settings["hooks"]["PreToolUse"]
              if any("account-guard.sh" in x["command"] for x in h["hooks"])), None)
check(guard, "account-guard hook not registered in settings.example.json")
if guard:
    check("(?i)" not in guard["matcher"], "guard matcher uses (?i): a compile error in Claude Code's JS RegExp")
    rx = re.compile(guard["matcher"])
    for n in ["mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Google_Calendar__list_events",
              "mcp__claude_ai_Google_Drive__create_file"]:
        check(rx.search(n), f"guard matcher misses {n}")
    for n in ["mcp__google-workspace__search_gmail_messages", "mcp__claude_ai_ClickUp__clickup_search"]:
        check(not rx.search(n), f"guard matcher wrongly hits {n}")

# Send-latch matcher: hits the real send tool, never the draft tool.
latch = next((h for h in settings["hooks"]["PreToolUse"]
              if any("pre-send-guard.sh" in x["command"] for x in h["hooks"])), None)
check(latch, "send-guard hook not registered in settings.example.json")
if latch:
    check("(?i)" not in latch["matcher"], "send matcher uses (?i)")
    rx = re.compile(latch["matcher"])
    for n in ["mcp__google-workspace__send_gmail_message", "mcp__claude_ai_Gmail__send_message",
              "mcp__claude_ai_Gmail__reply", "mcp__claude_ai_Gmail__forward"]:
        check(rx.search(n), f"send matcher misses {n}")
    for n in ["mcp__google-workspace__draft_gmail_message", "mcp__claude_ai_Gmail__create_draft",
              "mcp__claude_ai_Gmail__list_drafts", "mcp__claude_ai_Gmail__update_draft",
              "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__reply_all_not_a_tool"]:
        check(not rx.search(n), f"send matcher wrongly hits {n}")

# The live settings.json (if present) must carry the same latch as the example.
live = ROOT / ".claude" / "settings.json"
if live.exists():
    check(json.loads(live.read_text(encoding="utf8"))["hooks"]["PreToolUse"][0]["matcher"] == latch["matcher"],
          ".claude/settings.json send matcher differs from settings.example.json — re-copy it")

# Docs must not claim hosted Gmail has no send tool (it has send_message / reply / forward).
for doc in ["README.md", "ROADMAP.md", "TOOLNAMES.md", ".claude/skills/draft-in-voice/SKILL.md"]:
    text = (ROOT / doc).read_text(encoding="utf8").replace("*", "")
    for bad in (r"[Hh]osted[^.\n]*\b(has|have) no send tool", r"hosted Gmail has NO send tool",
                r"literally has no send tool", r"sending is impossible", r"inherently safe"):
        check(not re.search(bad, text), f"{doc}: stale claim that hosted Gmail cannot send ({bad})")

# Tool-name lint: TOOLNAMES.md rule "never reference a Google tool that isn't listed". Every
# mcp__ tool an agent is granted, or settings allow/ask, must have its bare name documented.
toolnames = (ROOT / "TOOLNAMES.md").read_text(encoding="utf8")
documented = set(re.findall(r"`([a-z][a-z0-9_]+)`", toolnames))


def bare(tool):
    return tool.split("__", 2)[2] if tool.count("__") >= 2 else tool


def check_known(tool, where):
    if tool.startswith("mcp__google-workspace__") or tool.startswith("mcp__claude_ai_"):
        check(bare(tool) in documented, f"{where}: {tool} is not documented in TOOLNAMES.md")


for f in sorted((ROOT / ".claude" / "agents").glob("*.md")):
    m = re.search(r"^tools:(.*)$", f.read_text(encoding="utf8"), re.M)
    for t in [x.strip() for x in (m.group(1) if m else "").split(",") if x.strip()]:
        check_known(t, f.name)
for t in settings["permissions"]["allow"] + settings["permissions"]["ask"]:
    check_known(t, "settings.example.json permissions")

# Capability lint: an agent's prompt must not rely on tools it was not granted.
def tools_of(name):
    m = re.search(r"^tools:(.*)$", (ROOT / ".claude" / "agents" / f"{name}.md").read_text(encoding="utf8"), re.M)
    return {x.strip() for x in m.group(1).split(",")}


W = "mcp__google-workspace__"
for name in ("voice-drafter", "voice-drafter-opus", "memory-curator", "deal-analyst"):
    check(W + "get_gmail_thread_content" in tools_of(name), f"{name} cannot read a thread in team (workspace) mode")
check({W + "list_tasks", W + "get_task"} <= tools_of("meeting-prep"), "meeting-prep cannot read Tasks (its skill asks for open follow-ups)")
check(W + "manage_gmail_label" in tools_of("inbox-triage"), "inbox-triage cannot create the processed-marker label in team mode")
check("create_label" in " ".join(tools_of("inbox-triage")), "inbox-triage cannot create the processed-marker label on the hosted path")
for name in ("voice-drafter", "voice-drafter-opus"):
    check(not any(("delete_draft" in t or "update_draft" in t) for t in tools_of(name)), f"{name} unexpectedly has draft delete/update")
opus_prompt = (ROOT / ".claude" / "agents" / "voice-drafter-opus.md").read_text(encoding="utf8")
check("replacing the sonnet-tier draft" not in opus_prompt, "voice-drafter-opus is told to replace a draft but has no tool to")
check("replace the existing Gmail draft" not in (ROOT / ".claude" / "workflows" / "morning-briefing.js").read_text(encoding="utf8"),
      "morning-briefing tells the Opus drafter to replace a draft it cannot replace")

# Protocol lint (§4.1): no team agent may start or message another agent.
for f in sorted((ROOT / ".claude" / "agents").glob("*.md")):
    m = re.search(r"^tools:(.*)$", f.read_text(encoding="utf8"), re.M)
    tools = m.group(1) if m else ""
    check(not re.search(r"\b(Agent|SendMessage|Task)\b", tools), f"{f.name} grants an agent-messaging tool: {tools}")

# Hygiene: settings.json is a local opt-in copy; /loop takes a positional interval; no $comment
# key inside `hooks` (it must hold only event -> matcher lists); /stats must see the full audit line.
gi = (ROOT / ".gitignore").read_text(encoding="utf8")
for needed in (".env", ".claude/settings.json", ".claude/settings.local.json"):
    check(needed in gi.splitlines(), f".gitignore lacks {needed}")
check(not [k for k in settings["hooks"] if k.startswith("$")], "settings.example.json: $comment key inside hooks")
for doc in ["README.md", *(f".claude/commands/{c}.md" for c in ("label", "autopilot", "catchup", "briefing", "recalibrate"))]:
    check("--interval" not in (ROOT / doc).read_text(encoding="utf8"), f"{doc}: /loop --interval is not the documented form (use /loop 10m /cmd)")
check("--full" in (ROOT / ".claude" / "commands" / "stats.md").read_text(encoding="utf8"),
      "stats.md lists the audit trail without --full, so list cuts the ts: off")

if failures:
    print(f"FAIL — {len(failures)} problem(s)")
    for f in dict.fromkeys(failures):
        print(f"  - {f}")
    sys.exit(1)
print(f"PASS — team binding across {len(WORKFLOWS)} workflows (static), hook matchers, agent lint")
