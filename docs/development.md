---
title: Development
owner: sclMAX
sources:
  - tools/freecad-dev.py
  - tools/freecadcmd-locked
  - ci/**
  - .github/workflows/ci.yml
  - bandit.yaml
verified: 6479ff1
status: current
---

# Development

How to run MaxFCAgent from a checkout, its tests and its CI. The steps from a fresh clone are in [Local setup](operations/local-setup.md). To use it, see the [README](../README.md) and [the chat](chat.md).

## Run a checkout

`python3 tools/freecad-dev.py` starts the FreeCAD 26.3 extracted in `.freecad-test/26.3/` with an isolated profile and this checkout linked as an addon.

## Without a GUI

Without a GUI, the MCP server can start its own private headless FreeCAD (no screenshots or selection):

```sh
claude mcp add maxfcagent -- python3 <repo>/mcp/maxfcagent_mcp.py --headless <repo>/tools/freecadcmd-locked
```

`tools/freecadcmd-locked` runs `.freecad-test/26.3/squashfs-root/usr/bin/freecadcmd` under the shared FreeCAD lock (`flock -w 1800 $XDG_RUNTIME_DIR/freecad-agents.lock nice -n 10 ...`; without `XDG_RUNTIME_DIR` the lock is `/tmp/freecad-agents-<uid>/freecad-agents.lock`, and nothing starts if that folder is a link or belongs to another user); any other `FreeCADCmd` path works too.

## Tests

`python3 -m unittest discover -s tests/host` (host side, including an end-to-end MCP run against headless FreeCAD 26.3) and `tools/freecadcmd-locked tests/freecad/run_tests.py` (inside FreeCAD).

`uvx bandit==1.9.4 -c bandit.yaml -r .` is the security check of the public FreeCAD Addon Report, with its version and settings; it must give no findings. Fix a real problem. Mark a false positive or a safe use with `# nosec <IDs>` on the reported line, never without the IDs, and say why in a comment, `# Audited: <reason> (added nosec <IDs>)`, as the [FreeCAD security guide](https://www.freecad.org/dev/academy/guides/security/) asks. In a test file one such comment near the top may cover them all.

## CI

`.github/workflows/ci.yml` runs on every push and pull request, with read-only permissions and no secrets; it never runs Claude or the eval.

- **host**: `python3 -m unittest discover -s tests/host` on Python 3.11. The tests that need FreeCAD skip there.
- **bandit**: the Bandit check above, on Python 3.11.
- **freecad**: downloads the official FreeCAD 26.3 Linux x86_64 AppImage pinned in `ci/targets.json` (cached by its sha256), checks the sha256 and extracts it to `.freecad-test/26.3/` with `--appimage-extract` (no FUSE). It then checks the FreeCAD and Python versions (`ci/check_runtime.py`), installs MaxProFrame at a pinned commit as a FreeCAD user Mod (so the MaxProFrame pilot and P4 checker tests run), runs `tests/freecad/run_tests.py` with the extracted `freecadcmd` with no skips allowed, and runs the host suite again with no skips allowed (end-to-end over MCP included).

The pinned sha256 is the digest GitHub publishes for the release asset. To move to another FreeCAD, update all four fields of `ci/targets.json`.

## Plans

`odd/tasks/` has the plan, the decisions and the evidence of each piece of work; `odd/tasks/workbench-coverage.md` says which workbenches the tools cover. The contract of the tools is [ADR 0001](adr/0001-agent-api-v1.md).
