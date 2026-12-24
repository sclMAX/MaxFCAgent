---
title: Runbook — the bridge cannot be reached
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/headless_serve.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
  - tools/freecad-dev.py
verified: e2ad000
status: current
---

# The bridge cannot be reached

The agent cannot run any FreeCAD tool. The open documents are not affected.

**Symptoms.** A tool of the agent fails with one of these texts:

| Text | Go to |
|---|---|
| `FreeCAD bridge is not reachable: <reason>. Bridge file: <path>. ...` | [A FreeCAD with a window](#a-freecad-with-a-window) |
| `The headless FreeCAD bridge is not reachable: <reason>. ...` | [With `--headless`](#with---headless) |
| `FreeCAD bridge did not answer within 120 s ...` | [FreeCAD does not answer](#freecad-does-not-answer) |
| `FreeCAD bridge sent a response for another request.` | [Too many connections](#too-many-connections) |
| `Internal error: module 'os' has no attribute 'getuid'` | [On Windows](#on-windows) |

How the parts connect is in [Bridge and MCP](../../features/bridge-mcp/README.md).

## A FreeCAD with a window

### Check

1. **Is the bridge running?** It never starts on its own. In the **MaxFCAgent** workbench, **MaxFCAgent > Start agent bridge** can be clicked only when it is stopped.
2. **Which file does it use?** When it starts, FreeCAD's report view prints:

   ```text
   MaxFCAgent bridge listening on 127.0.0.1:<port>. Bridge file: <path>
   ```

   Compare that path with the one in the agent's error. They must be the same.
3. **Why does the client refuse it?** Look up the `<reason>`:

| Reason | Cause | Fix |
|---|---|---|
| `no bridge file` | The bridge is stopped, or each side uses another path | 1, then 2 |
| `nothing answers on 127.0.0.1:<port> (...); the bridge file may be stale` | FreeCAD closed without removing its file, usually after a crash | 1 |
| `refusing to trust bridge file <path>: <problem>` | The file is in the temporary folder, and it or its folder belongs to another user or is open to others | 3 |
| `unreadable bridge file (...)`, `bridge file has no token` | The file is damaged, or is not a bridge file | 1 |
| `connection failed (...)`, `the bridge closed the connection without answering` | The bridge stopped during the call | 1. Then inspect the document before repeating the command |

On Linux, this shows whether the FreeCAD of the bridge file is alive, without showing the token. **Never share the file itself: its token gives control of FreeCAD.**

```sh
python3 - <<'EOF'
import json, os
path = os.environ.get("MAXFCAGENT_BRIDGE_FILE") or os.path.join(os.environ["XDG_RUNTIME_DIR"], "maxfcagent", "bridge.json")
info = json.load(open(path))
print(path, "port", info["port"], "pid", info["pid"], "alive", os.path.exists("/proc/%d" % info["pid"]))
EOF
```

### Fix

1. **Start the bridge**, or stop it and start it again: **MaxFCAgent > Stop agent bridge**, then **Start agent bridge**. This writes a new file. The MCP server reads the file on every call, so it does not need a restart. After a stop, a chat that is open also needs the bridge started again.
2. **Make both sides use the same path.** The path comes from `MAXFCAGENT_BRIDGE_FILE`, else `XDG_RUNTIME_DIR`, else the temporary folder ([the order](../../features/bridge-mcp/data.md#bridge-file)). The usual difference is an agent started without `XDG_RUNTIME_DIR`. Give the agent's MCP server the variable `MAXFCAGENT_BRIDGE_FILE` with the path of the report view.
3. **Do not trust a file that another user could have written.** Give both sides an `XDG_RUNTIME_DIR` of your own. If the reason is only `has mode ..., not 0700` and the folder is yours, `chmod 700 <folder>` is enough.

With two FreeCAD windows, the last bridge to start owns the file, and the tools act on that FreeCAD. Restart the bridge in the one you want.

### The bridge does not start

| In FreeCAD | Cause | Fix |
|---|---|---|
| `bridge directory <path> is not a directory owned by this user` | The folder of the bridge file belongs to another user, or is a symbolic link. For example, `MAXFCAGENT_BRIDGE_FILE` points directly into `/tmp` | Use a folder of your own |
| `MaxFCAgent bridge stopped after 100 consecutive poll failures (last: ...)` | Serving failed again and again | Start it again. If it repeats, [escalate](#escalate) with that line |
| `module 'os' has no attribute 'getuid'` | Windows | [On Windows](#on-windows) |

In the chat the same errors appear as `Cannot start the chat: <type>: <text>`.

## FreeCAD does not answer

The command may still be running, or may have finished. **Do not repeat it yet.**

1. Look at the FreeCAD window. If a dialog is open, close it: FreeCAD serves the bridge from the same thread.
2. If FreeCAD is calculating, wait. Nothing can stop a tool but closing FreeCAD, which loses what is not saved.
3. When it answers again, let the agent run `inspect_document`, and repeat the command only if its change is not there.

## Too many connections

The bridge takes 16 connections at once, and the message does not name the cause. Close agents or programs that use the bridge, wait a few seconds and try again. A connection that sends no token is closed after 5 seconds.

## With `--headless`

The MCP server starts its own FreeCAD and does not start another one if it fails. After every fix, **restart the MCP server**, which usually means the agent.

### Check

Read the reason, then the stderr of the MCP server, where FreeCAD's output goes.

| Reason | Cause | Fix |
|---|---|---|
| `the headless FreeCAD exited with code <N> before writing the bridge file` | FreeCAD could not start. With `tools/freecadcmd-locked`, 127 means that FreeCAD is not extracted | Check the path given to `--headless`. For a checkout, see [Local setup](../local-setup.md#2-get-the-pinned-freecad) |
| `the headless FreeCAD exited with code <N>` | It ended or crashed while working | Restart. What was not saved is lost |
| `the headless FreeCAD did not write the bridge file within 90 s of starting` | It started, but too slowly, or it is stuck | Read stderr, and restart |
| `the headless FreeCAD launcher exited with code <N> while waiting for the shared FreeCAD lock` | Another FreeCAD held the lock for 1800 seconds | The next section |
| `the headless FreeCAD launcher still waits for the shared FreeCAD lock after 1890 s` | The same, and the launcher did not give up | The next section |
| `the headless FreeCAD launcher could not write its lock state file <path> (exit code 3)` | The temporary folder is full or not writable | Free space, or set another `TMPDIR` |

If the MCP server itself does not start, its stderr says `cannot start headless FreeCAD ...` (a wrong path) or `python >= 3.10 is required`.

### The shared lock is busy

Only `tools/freecadcmd-locked` and `tools/freecad-dev.py` use it. The first tool call then seems to hang, and the stderr says `waiting for the shared FreeCAD lock`.

```sh
flock -n "$XDG_RUNTIME_DIR/freecad-agents.lock" true && echo free || echo busy
```

If it is busy, close the FreeCAD window opened with `tools/freecad-dev.py`, which holds the lock while it is open, or wait for the test run or the agent session that has it. **Do not delete the lock file**: two FreeCADs could then run at the same time.

## On Windows

The bridge cannot start on Windows with its default settings, and there is no complete workaround. The code calls `os.getuid()`, which Python does not have there:

- `bridge_file_path` in `freecad/maxfcagent/bridge.py`, to choose the default path;
- `write_bridge_file` in the same file, when the folder already exists;
- `fallback_bridge_file` in `mcp/maxfcagent_mcp.py`, on every call. So the MCP server fails also when `MAXFCAGENT_BRIDGE_FILE` lets the bridge start.

This affects the agents outside FreeCAD and those the chat starts as a program. It was checked by removing `os.getuid` from Python on Linux, not on a real Windows.

> Inferred: a [model through an API key](../../chat.md#use-a-model-through-an-api-key) is the way left, since that agent uses no bridge. Nobody has tried it on Windows.

## Escalate

Open an issue at https://github.com/sclMAX/MaxFCAgent/issues with:

- the exact text of the error, and the lines of the report view that start with `MaxFCAgent bridge`;
- with `--headless`, the stderr of the MCP server;
- the FreeCAD version, the system and the agent.

Leave out the contents of the bridge file.

## Open questions

- When will Windows, a supported platform, get a bridge that starts? TBD (owner: sclMAX)
