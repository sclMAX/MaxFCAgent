# MaxFCAgent

[![CI](https://github.com/sclMAX/MaxFCAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/sclMAX/MaxFCAgent/actions/workflows/ci.yml)

AI agent for FreeCAD. Any agent (Claude Code, Codex, Gemini, ...) drives FreeCAD through one typed tool registry, exposed over MCP.

Status: Phases 0-4 (spike, core with AGENT_API v1, MaxProFrame pilot, chat inside FreeCAD over ACP, annotations, PDFs and markups) are done and merged. Phase 5's first pass, MCP over HTTP from inside FreeCAD and installing the agent from the panel, is merged; see `odd/tasks/phase5-install.md`. Workbench coverage: waves 1-10 are merged (PartDesign and Sketcher, Spreadsheet, Part, CAM, Measure, Material, Import/Export and Mesh, Assembly, Draft, Surface, BIM, FEM). See `odd/tasks/workbench-coverage.md`.

- Requires FreeCAD 26.3 or later.

## Try it

To use MaxFCAgent from an agent you run outside FreeCAD (Claude Code, Codex, ...), register the MCP server `mcp/maxfcagent_mcp.py`. It needs host `python3` >= 3.10; the chat inside FreeCAD usually does not (see below). It talks to a bridge that runs inside FreeCAD on 127.0.0.1, found through a bridge file (`$XDG_RUNTIME_DIR/maxfcagent/bridge.json`, or `MAXFCAGENT_BRIDGE_FILE`).

With the FreeCAD GUI:

1. Install the addon (or run `python3 tools/freecad-dev.py`, which starts FreeCAD 26.3 from `.freecad-test/26.3/` in an isolated profile with this checkout linked as an addon).
2. Choose **MaxFCAgent > Start agent bridge** in the **MaxFCAgent** workbench. The bridge never starts on its own; the report view prints the bridge file path. **Stop agent bridge** stops it.
3. Register the MCP server in Claude Code:

   ```sh
   claude mcp add maxfcagent -- python3 <repo>/mcp/maxfcagent_mcp.py
   ```

Without a GUI, the MCP server can start its own private headless FreeCAD (no screenshots or selection):

```sh
claude mcp add maxfcagent -- python3 <repo>/mcp/maxfcagent_mcp.py --headless <repo>/tools/freecadcmd-locked
```

`tools/freecadcmd-locked` runs `.freecad-test/26.3/squashfs-root/usr/bin/freecadcmd` under the shared FreeCAD lock (`flock -w 1800 $XDG_RUNTIME_DIR/freecad-agents.lock nice -n 10 ...`; without `XDG_RUNTIME_DIR` the lock is `/tmp/freecad-agents-<uid>/freecad-agents.lock`); any other `FreeCADCmd` path works too.

Tests: `python3 -m unittest discover -s tests/host` (host side, including an end-to-end MCP run against headless FreeCAD 26.3) and `tools/freecadcmd-locked tests/freecad/run_tests.py` (inside FreeCAD).
- License: LGPL-3.0-only (see `LICENSE`).

## Chat inside FreeCAD

**MaxFCAgent > Agent chat** opens a dock where you talk to an ACP agent (Claude through `claude-agent-acp` by default) that drives this FreeCAD through the same tools. Its top bar picks the provider (Claude, Codex, Gemini, Antigravity or your own command) and the model and effort the agent offers. An agent that is not found can be installed from the panel through the official ACP registry (https://agentclientprotocol.com): the dialog shows what, from where, its size and where it goes, and downloads nothing until you click **Install**; Codex and Gemini need Node.js. For agents that advertise MCP over HTTP, the chat serves the tools from inside FreeCAD on 127.0.0.1 with a per-session secret, so it needs no host `python3`; that is only the fallback for other agents. It starts the bridge itself, attaches your selection to every message, asks for your click on each permission request, and can undo a whole agent turn, however long, with the **↶ undo** link under its last reply. You can attach screenshots, marked-up captures, PDFs and images to a message, also by pasting or dropping them. The chat and the commands are in English, Spanish and Portuguese, following FreeCAD's language. See [docs/chat.md](docs/chat.md).

Notes saved in the document, which you and the agent leave on objects and faces: see [docs/notes.md](docs/notes.md).

The tools read and write files only in the active document's folder, the chat session folder and the folders listed in **Edit > Preferences > MaxFCAgent**: see [docs/security.md](docs/security.md).

## CI

`.github/workflows/ci.yml` runs on every push and pull request, with read-only permissions and no secrets; it never runs Claude or the eval.

- **host**: `python3 -m unittest discover -s tests/host` on Python 3.11. The tests that need FreeCAD skip there.
- **freecad**: downloads the official FreeCAD 26.3 Linux x86_64 AppImage pinned in `ci/targets.json` (cached by its sha256), checks the sha256 and extracts it to `.freecad-test/26.3/` with `--appimage-extract` (no FUSE). It then checks the FreeCAD and Python versions (`ci/check_runtime.py`), installs MaxProFrame at a pinned commit as a FreeCAD user Mod (so the MaxProFrame pilot and P4 checker tests run), runs `tests/freecad/run_tests.py` with the extracted `freecadcmd` with no skips allowed, and runs the host suite again with no skips allowed (end-to-end over MCP included).

The pinned sha256 is the digest GitHub publishes for the release asset. To move to another FreeCAD, update all four fields of `ci/targets.json`.
