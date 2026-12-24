---
title: Local setup
owner: sclMAX
sources:
  - README.md
  - tools/freecad-dev.py
  - tools/freecadcmd-locked
  - ci/targets.json
  - ci/check_runtime.py
  - .github/workflows/ci.yml
  - tests/freecad/run_tests.py
  - tests/freecad/_frame_support.py
  - tests/host/test_e2e_headless.py
  - tests/host/test_headless_serve.py
  - tests/host/test_sandbox.py
verified: 10550bf
status: current
---

# Local setup

From a fresh clone to a running FreeCAD with the addon and passing tests. These steps are for **Linux x86_64**: the launchers use `flock` and `nice`, and `ci/targets.json` pins the Linux x86_64 AppImage. There is no written setup for Windows or macOS: see [Open questions](#open-questions).

## Prerequisites

| What | Version | Needed for |
|---|---|---|
| `git`, `curl`, `sha256sum` | Any | Getting the code and FreeCAD |
| Host `python3` | 3.10 or later (`mcp/maxfcagent_mcp.py`). CI uses 3.11 | The launcher, the MCP server and the host tests |
| `flock`, `nice` | Any | `tools/freecad-dev.py` and `tools/freecadcmd-locked` |
| FreeCAD | 26.3.0 with Python 3.13, from `ci/targets.json` | Everything that runs inside FreeCAD. Step 2 gets it |
| `bwrap`, `xdg-dbus-proxy`, `busctl` and a session D-Bus | Any | Only the sandbox tests, which skip without them, and the sandbox of the chat |

There are no Python packages to install and nothing to build. The compiled translations are in the repository.

## Steps

Run every command from the root of the repository.

### 1. Clone

```sh
git clone https://github.com/sclMAX/MaxFCAgent.git
cd MaxFCAgent
```

### 2. Get the pinned FreeCAD

No script does this. These commands follow the `freecad` job of `.github/workflows/ci.yml`. The folder `.freecad-test/` is ignored by Git.

```sh
mkdir -p .freecad-test/26.3
url=$(python3 -c 'import json; print(json.load(open("ci/targets.json"))["url"])')
sha=$(python3 -c 'import json; print(json.load(open("ci/targets.json"))["sha256"])')
curl -fL -o .freecad-test/FreeCAD.AppImage "$url"
echo "$sha  .freecad-test/FreeCAD.AppImage" | sha256sum -c -
```

Go on only if the last command says `OK`. Then extract it. This needs no FUSE:

```sh
chmod +x .freecad-test/FreeCAD.AppImage
(cd .freecad-test/26.3 && ../FreeCAD.AppImage --appimage-extract > /dev/null)
```

The launchers expect the result in `.freecad-test/26.3/squashfs-root/`.

### 3. Check the version

```sh
tools/freecadcmd-locked ci/check_runtime.py
```

It prints the versions found and expected, and ends in `-> OK`.

### 4. Start FreeCAD with the addon

```sh
python3 tools/freecad-dev.py
```

This opens FreeCAD in a profile of its own, `.freecad-test/26.3-profile/`, where this checkout is linked as an addon. Your normal FreeCAD profile is not touched. The output goes to `FreeCAD.log` in that profile.

- To open files, add their paths. To link another workbench, add `--mod PATH`, once for each one.
- The addon is a link to the checkout: restart FreeCAD to load a change.
- **The home folder is another one too.** The launcher sets `HOME` to a folder of the profile, so an agent does not find the sign-in of your real home there.
- **The bridge file is not separate.** `XDG_RUNTIME_DIR` stays as it is, so this FreeCAD and your normal one use the same [bridge file](../features/bridge-mcp/data.md#bridge-file). The last bridge to start gets the new clients.

### 5. Run the tests

```sh
python3 -m unittest discover -s tests/host
tools/freecadcmd-locked tests/freecad/run_tests.py
```

Close the FreeCAD of step 4 first. It holds the shared lock while it is open, and anything that starts FreeCAD through the lock waits for it, up to 1800 seconds.

| Suite | What it needs | What may skip |
|---|---|---|
| Host | Host `python3`. With FreeCAD extracted it also runs end to end over MCP | `test_e2e_headless.py` and `test_headless_serve.py` without FreeCAD. The real `bwrap` and keyring proxy tests without their programs |
| FreeCAD | The extracted FreeCAD | The MaxProFrame tests, unless that workbench is installed |

`tools/freecadcmd-locked` does not isolate the profile, unlike step 4: that FreeCAD uses your user's FreeCAD folders. The `--mod` option does not reach it either. CI links MaxProFrame into the user's `Mod` folder (the step "Install MaxProFrame as a FreeCAD user Mod" in `.github/workflows/ci.yml`) and lets no test skip.

## Verify

1. The host suite ends in `OK`.
2. The FreeCAD suite prints `MAXFCAGENT TESTS: ran=N failures=0 errors=0 skipped=N -> OK`.
3. In the window of step 4, choose **MaxFCAgent > Start agent bridge** in the **MaxFCAgent** workbench. The report view prints `MaxFCAgent bridge listening on 127.0.0.1:<port>. Bridge file: <path>`.

Next:

- To connect an agent from outside FreeCAD, see [Use it from outside FreeCAD](../../README.md#use-it-from-outside-freecad).
- To use the chat, see [Open the chat](../chat.md#open-the-chat).
- After you add or change a tool, regenerate the [catalog](../api/tools.md) with `tools/freecadcmd-locked tools/dump_tools.py`.
- After you change a text of the interface, see [Language](../chat.md#language).

## Common problems

| Symptom | Cause | Fix |
|---|---|---|
| `FreeCAD 26.3 not extracted: <path>` | `freecad-dev.py` does not find `AppRun` | Do step 2. The message points to `odd/tasks/phase0-spike.md`, which says where the files go but not how to get them |
| `nice` says that `freecadcmd` does not exist, and the exit code is 127 | The same, from `tools/freecadcmd-locked` | Do step 2 |
| Tests skip with `FreeCAD 26.3 not extracted at <path>` | The same, from the host suite | Do step 2, if you need those tests |
| `sha256sum` reports a mismatch | The download is incomplete or is not the pinned file | Delete it and download it again. Do not extract it |
| `... -> MISMATCH` from `check_runtime.py` | The extracted FreeCAD is not the pinned one | Extract the pinned one in an empty `.freecad-test/26.3/` |
| `Waiting for the shared FreeCAD lock <path> (another FreeCAD session holds it; up to 1800 s)...` | Another FreeCAD started with these tools is running | Close it, or wait |
| A command of `tools/freecadcmd-locked` seems stuck, with no output | The same. This launcher waits without saying so | The same |
| `FreeCAD exited with code <N>; see the log: <path>` | FreeCAD failed, or the wait for the lock ran out | Read the end of that log |
| `Refusing to replace existing module path: <path>` | The profile already has another workbench with that name | Use another folder name, or remove the old link from the profile's `Mod` folder yourself |
| `Refusing to link <folder> twice, as <name> and as <name>` | One folder given under two names | Give it once |
| `--mod <path> is not an existing directory` | A wrong path | Correct it |
| `MaxProFrame is not installed (optional adapter)` in skipped tests | An optional workbench is missing | Nothing, unless you work on adapters |
| `bwrap cannot create a user namespace here: ...` in skipped tests | The system forbids unprivileged user namespaces | See [the sandbox refuses to start](runbooks/agent-does-not-start.md#the-sandbox-refuses-to-start) |
| `... Authentication required (-32000)` in the chat of step 4, while the agent works in a terminal | The profile's own `HOME` has no sign-in (`odd/tasks/phase3-acp-chat.md`) | Sign in again inside that profile, or test with a normal FreeCAD |
| The agent answers `FreeCAD bridge is not reachable: ...` | No bridge at the bridge file | [Runbook](runbooks/bridge-unreachable.md) |

## Open questions

- How is a development copy set up on Windows and macOS, which are supported platforms? TBD (owner: sclMAX)
- Should a script do step 2, so that CI and developers share it? TBD (owner: sclMAX)
