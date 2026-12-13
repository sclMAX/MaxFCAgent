#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-3.0-only
"""Phase 0 evaluation (T5, S2): one Claude Code run that builds one S9 reference part through MCP only.

    python3 tools/run_eval.py P1    # run Claude Code, check the part, write .eval/<run-id>/summary.json

Each run gets a fresh .eval/<run-id>/ (gitignored) as cwd, an MCP config with only the headless maxfcagent
server, no built-in Claude Code tools, and the prompt from tools/eval_prompts.json. FreeCAD only starts
through tools/freecadcmd-locked (S10); the run waits for the shared lock to be free first, because the
MCP headless start timeout (90 s) includes the lock wait. Host python3, stdlib only.
"""

import argparse
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lock_path(environ):
    """The shared FreeCAD lock (S10), as in tools/freecadcmd-locked."""
    if environ.get("XDG_RUNTIME_DIR"):
        return os.path.join(environ["XDG_RUNTIME_DIR"], "freecad-agents.lock")
    return "/tmp/freecad-agents-%d/freecad-agents.lock" % os.getuid()


LOCK = lock_path(os.environ)
LOCK_BUSY = 75  # flock -E: exit code when the lock is held by someone else
LOCKED = os.path.join(REPO, "tools", "freecadcmd-locked")
CLAUDE_TIMEOUT = 1500
PARTS = ("P1", "P2", "P3")


def our_freecad_processes():
    """(pid, cmdline) of FreeCAD processes started from this checkout."""
    marker = os.path.join(REPO, ".freecad-test")
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        if marker in cmd and "freecadcmd" in cmd and not cmd.startswith("flock"):
            found.append((int(pid), cmd))
    return found


def wait_for_lock():
    """Block until the shared FreeCAD lock is free (it is released at once: never held while idle)."""
    try:
        os.makedirs(os.path.dirname(LOCK), mode=0o700, exist_ok=True)
    except OSError as exc:
        raise SystemExit("cannot open the shared FreeCAD lock %s: %s; not starting the run" % (LOCK, exc))

    def flock(*args):
        proc = subprocess.run(["flock", *args, "-E", str(LOCK_BUSY), LOCK, "true"], capture_output=True, text=True)
        if proc.returncode not in (0, LOCK_BUSY):
            raise SystemExit("cannot open the shared FreeCAD lock %s (flock exit %d: %s); not starting the run"
                             % (LOCK, proc.returncode, proc.stderr.strip()))
        return proc.returncode == 0

    if flock("-n"):
        return 0.0
    print("lock busy, waiting (flock -w 1800)...", flush=True)
    start = time.time()
    if not flock("-w", "1800"):
        raise SystemExit("FreeCAD lock still busy after 1800 s; not starting the run")
    return time.time() - start


def write_config(run_dir):
    config = {
        "mcpServers": {
            "maxfcagent": {
                "command": "python3",
                "args": [os.path.join(REPO, "mcp", "maxfcagent_mcp.py"), "--headless", LOCKED],
            }
        }
    }
    path = os.path.join(run_dir, "mcp.json")
    with open(path, "w") as fh:
        json.dump(config, fh, indent=2)
    return path


def prompt_for(part, run_dir):
    with open(os.path.join(REPO, "tools", "eval_prompts.json"), encoding="utf-8") as fh:
        prompts = json.load(fh)
    return prompts["template"].format(description=prompts["parts"][part], path=os.path.join(run_dir, "part.FCStd"))


def run_claude(run_dir, prompt, config):
    cmd = [
        "timeout", str(CLAUDE_TIMEOUT), "claude", "-p", prompt,
        "--mcp-config", config, "--strict-mcp-config",
        "--tools", "",  # no built-in tools (Bash, Edit, Write, Read, ...)
        "--allowedTools", "mcp__maxfcagent",
        "--output-format", "stream-json", "--verbose",
    ]
    with open(os.path.join(run_dir, "command.json"), "w") as fh:
        json.dump(cmd, fh, indent=2)
    start = time.time()
    with open(os.path.join(run_dir, "transcript.jsonl"), "wb") as out, open(os.path.join(run_dir, "stderr.log"), "wb") as err:
        code = subprocess.run(cmd, cwd=run_dir, stdout=out, stderr=err, stdin=subprocess.DEVNULL).returncode
    return code, time.time() - start


def run_checker(part, run_dir):
    path = os.path.join(run_dir, "part.FCStd")
    if not os.path.exists(path):
        verdict = {"part": part, "pass": False, "checks": [
            {"name": "file", "expected": "part.FCStd saved", "actual": "no file", "pass": False}]}
        return None, verdict
    proc = subprocess.run([LOCKED, os.path.join(REPO, "tools", "check_part.py"), part, path],
                          capture_output=True, text=True, timeout=1900)
    lines = [l for l in proc.stdout.splitlines() if l.startswith('{"part"')]
    verdict = json.loads(lines[-1]) if lines else {
        "part": part, "pass": False, "checks": [], "checker_output": (proc.stdout + proc.stderr)[-2000:]}
    return proc.returncode, verdict


def _result_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")


def _error_code(text):
    try:
        payload = json.loads(text)
        if isinstance(payload, dict) and "code" in payload:
            return payload["code"]
    except ValueError:
        pass
    if "bridge" in text.lower() and "start" in text.lower():
        return "bridge_unavailable"
    return "other: " + text[:80]


def collect(run_dir):
    """Metrics from transcript.jsonl: model, tool calls, errors by code, cost, final message."""
    summary = {"model": None, "tools_available": None, "tool_calls": 0, "calls_by_tool": {},
               "commands": {}, "errors": 0, "errors_by_code": {}, "error_samples": [],
               "result": None, "final_message": None}
    calls = {}
    with open(os.path.join(run_dir, "transcript.jsonl"), encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "system" and event.get("subtype") == "init":
                summary["model"] = event.get("model")
                summary["tools_available"] = event.get("tools")
                summary["mcp_servers"] = event.get("mcp_servers")
            elif kind == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        summary["tool_calls"] += 1
                        name = block.get("name")
                        summary["calls_by_tool"][name] = summary["calls_by_tool"].get(name, 0) + 1
                        command = (block.get("input") or {}).get("command")
                        if command:
                            summary["commands"][command] = summary["commands"].get(command, 0) + 1
                        calls[block.get("id")] = (name, command)
                    elif block.get("type") == "text" and block.get("text", "").strip():
                        summary["final_message"] = block["text"]
            elif kind == "user":
                content = event.get("message", {}).get("content", [])
                for block in content if isinstance(content, list) else []:
                    if block.get("type") == "tool_result" and block.get("is_error"):
                        text = _result_text(block.get("content"))
                        code = _error_code(text)
                        summary["errors"] += 1
                        summary["errors_by_code"][code] = summary["errors_by_code"].get(code, 0) + 1
                        name, command = calls.get(block.get("tool_use_id"), (None, None))
                        summary["error_samples"].append({"tool": name, "command": command, "error": text[:400]})
            elif kind == "result":
                summary["result"] = {k: event.get(k) for k in (
                    "subtype", "is_error", "duration_ms", "duration_api_ms", "num_turns",
                    "total_cost_usd", "usage", "modelUsage")}
                if event.get("result"):
                    summary["final_message"] = event["result"]
    return summary


def run(part):
    run_id = "%s-%s" % (part, time.strftime("%Y%m%d-%H%M%S"))
    run_dir = os.path.join(REPO, ".eval", run_id)
    os.makedirs(run_dir)
    stray = our_freecad_processes()
    if stray:
        raise SystemExit("FreeCAD processes from this checkout are still running: %s" % stray)
    lock_wait = wait_for_lock()
    config = write_config(run_dir)
    prompt = prompt_for(part, run_dir)
    print("run %s: claude started" % run_id, flush=True)
    claude_exit, wall = run_claude(run_dir, prompt, config)
    time.sleep(5)  # the MCP server's headless child exits on stdin EOF / parent death
    leftover = our_freecad_processes()
    checker_exit, verdict = run_checker(part, run_dir)
    summary = {"run_id": run_id, "part": part, "prompt": prompt, "lock_wait_s": round(lock_wait, 1),
               "claude_exit": claude_exit, "wall_s": round(wall, 1), "leftover_freecad": leftover,
               "checker_exit": checker_exit, "verdict": verdict}
    summary.update(collect(run_dir))
    with open(os.path.join(run_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    return run_dir, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("part", choices=PARTS)
    args = parser.parse_args()
    run_dir, summary = run(args.part)
    failing = [c["name"] for c in summary["verdict"].get("checks", []) if not c["pass"]]
    print(json.dumps({
        "run_dir": run_dir, "pass": summary["verdict"]["pass"], "failing": failing,
        "tool_calls": summary["tool_calls"], "errors": summary["errors_by_code"], "wall_s": summary["wall_s"],
        "model": summary["model"], "claude_exit": summary["claude_exit"],
        "leftover_freecad": summary["leftover_freecad"],
        "cost_usd": (summary["result"] or {}).get("total_cost_usd"),
    }, indent=2))
    return 0 if summary["verdict"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
