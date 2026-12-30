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

`.github/workflows/ci.yml` runs with read-only permissions and no secrets; it never runs Claude or the eval. It runs on pull requests, on the branches `main` and `release`, on the tags `v*` and by hand (**Run workflow** in GitHub's Actions tab). A push to another branch runs nothing until it has a pull request, and a new push to a pull request stops its earlier run.

A pull request into `main` runs only what its changes need. `ci/changes.py` has the rules:

| Changed | Runs |
|---|---|
| `docs/`, `odd/`, `design/`, other `.md` files of the root, `LICENSE`, `.gitignore`, issue forms, `FUNDING.yml` | Nothing (Bandit for a `.py`) |
| `CHANGELOG.md`, `package.xml` | Host suite |
| `tests/host/` | Host suite, Bandit |
| `tests/freecad/` | FreeCAD suite, Bandit |
| Anything else: the addon, `mcp/`, `ci/`, `tools/`, the workflow, a new kind of file | Everything |

`main`, `release`, the tags and a run by hand always run everything. So does a pull request into another branch: its checks stay when its base changes to `main`, so they must cover the other branch too.

- **Host 1/3 to 3/3**: the host suite on Python 3.11, with FreeCAD extracted (end-to-end over MCP included).
- **Host on windows-latest** and **Host on macos-latest**: the host suite on Python 3.11, without FreeCAD, so the tests that need it skip, and so do those of what only Linux has (the sandbox, the tools with `flock`). It does not prove the window, the sign-in of an agent or the addon inside FreeCAD. `main` does not require these two: a failure shows in red, and whoever merges looks at it.
- **FreeCAD 1/4 to 4/4**: `tests/freecad/run_tests.py` with the extracted `freecadcmd` and MaxProFrame at a pinned commit, installed as a FreeCAD user Mod (so the MaxProFrame pilot and P4 checker tests run).
- **Bandit**: the Bandit check above, on Python 3.11.
- **Host suite** and **FreeCAD 26.3 suite**, the checks `main` requires, pass when all their parts passed or the change does not need them.

A skipped test fails its part, except on Windows and macOS. The parts run at the same time: `ci/shard.py` deals the test classes out between them, so a new test needs nothing else. To run one part here: `python3 ci/shard.py 2/3`, or `TEST_SHARD=2/4 tools/freecadcmd-locked tests/freecad/run_tests.py`.

`.github/actions/setup-freecad` downloads the official FreeCAD 26.3 Linux x86_64 AppImage pinned in `ci/targets.json` (cached by its sha256), checks the sha256, extracts it to `.freecad-test/26.3/` with `--appimage-extract` (no FUSE) and checks the FreeCAD and Python versions (`ci/check_runtime.py`).

The pinned sha256 is the digest GitHub publishes for the release asset. To move to another FreeCAD, update all four fields of `ci/targets.json`.

## Plans

`odd/tasks/` has the plan, the decisions and the evidence of each piece of work; `odd/tasks/workbench-coverage.md` says which workbenches the tools cover. The contract of the tools is [ADR 0001](adr/0001-agent-api-v1.md).
