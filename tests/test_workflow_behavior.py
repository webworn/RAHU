#!/usr/bin/env python3
"""Run the workflow behavior tests (tests/test_workflow_behavior.mjs) with Node.

The workflows are JavaScript, so exercising them needs a JS runtime. This wrapper finds
Node (PATH, or the usual Windows install folders, since a fresh install is not on PATH
until a new terminal starts) and runs the test. Node is a dev-only dependency: RAHU itself
runs on Claude Code's own workflow engine.

If Node is missing this exits 0 with a loud SKIP, so a Node-less machine can still run the
other tests; set RAHU_REQUIRE_NODE=1 (e.g. in CI) to make a missing Node a failure instead.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    _s.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent


def find_node():
    found = shutil.which("node")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            cand = Path(base) / "nodejs" / "node.exe"
            if cand.is_file():
                return str(cand)
    return None


node = find_node()
if not node:
    msg = "node not found — workflow behavior tests (cursor advance, poison cap, failure isolation) did NOT run"
    if os.environ.get("RAHU_REQUIRE_NODE") == "1":
        print(f"FAIL — {msg}")
        sys.exit(1)
    print(f"SKIP — {msg}. Install Node.js LTS (winget install OpenJS.NodeJS.LTS) to run them.")
    sys.exit(0)

sys.exit(subprocess.run([node, str(HERE / "test_workflow_behavior.mjs")]).returncode)
