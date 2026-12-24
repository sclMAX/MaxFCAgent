---
title: Runbook — the agent does not start
owner: sclMAX
sources:
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/custom_agents.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/install_dialog.py
  - freecad/maxfcagent/chat/config_dialog.py
  - freecad/maxfcagent/chat/sandbox.py
verified: 176e049
status: current
---

# The agent does not start

After **Connect**, the chat never says "Session ready." and messages cannot be sent. The documents are not affected, and agents outside FreeCAD can go on using the bridge.

The messages below are in English. Most appear in FreeCAD's language when it is Spanish or Portuguese.

## Check

1. Read the last lines of the conversation, and find the text here:

| Text in the chat | Go to |
|---|---|
| `Cannot find the agent command ...`, `There is no agent to use. ...` | [Agent not found](#agent-not-found) |
| `<name> is not accepted yet: click Connect to see what it gets.` | Click **Connect**, read what its service gets, and accept it if you agree |
| `Cannot start the agent in its sandbox: ...` | [The sandbox refuses to start](#the-sandbox-refuses-to-start) |
| `Antigravity cannot reach your keyring in the sandbox ...` | [Antigravity and its keyring](#antigravity-and-its-keyring) |
| `The agent speaks ACP protocol version ...` | [Another protocol version](#another-protocol-version) |
| `session/new failed: ...`, `session/prompt failed: ...` | [Sign-in](#sign-in) |
| `could not start the agent ...`, `agent exited with code ...`, `the agent crashed`, `initialize failed: ...` | [The agent stops](#the-agent-stops) |
| `python3 was not found on PATH; the MaxFCAgent MCP server needs it` | [No python3](#no-python3) |
| `Cannot start the chat: <type>: <text>` | [The bridge does not start](bridge-unreachable.md#the-bridge-does-not-start) |

2. If there is no error, look at the dot in the top bar and its tooltip. While it says "Starting…", the agent has not answered. Nothing limits that wait. An `npx` agent downloads its package on the first start, so give it some minutes.
3. In the chat's settings (**⚙**), the **Agents** tab says where each agent comes from and whether it is ready.

After any fix, click **Connect**, or **New chat** if the agent still runs: only one of the two is shown. An error can leave the dot on "Starting…"; **New chat** starts another agent then. Opening the panel never starts one.

## Agent not found

The chat offers only the agents whose program it finds, on the `PATH` **of FreeCAD** or among those it installed.

1. Open **⚙** and look at the state of the agent:

| State | Fix |
|---|---|
| `Not installed` | **Install…**. See [Install an agent](../../chat.md#install-an-agent) |
| `Installed by MaxFCAgent, version <V>; needs npx (Node.js) on PATH` | [Node.js](#npx-or-nodejs-missing) |
| `Removed from the chat` | **Add back** |
| `The program <name> was not found.` (an agent you added) | **Edit…**, and write the program with its full path |

2. If the agent works in a terminal but not here, FreeCAD probably has another `PATH`. See it in FreeCAD's Python console:

   ```python
   import os; print(os.environ["PATH"])
   ```

   Start FreeCAD from that terminal, or add the agent with its full path.
   > Inferred: a FreeCAD opened from the desktop menu may not get what your shell's files add to `PATH`.
3. If the text names the preference `AgentCommand`, that command is wrong. Correct it in **⚙**, where it is listed as **Custom**.

### npx or Node.js missing

Codex and Gemini, when MaxFCAgent installs them, and Claude without its own program run through `npx`. MaxFCAgent never installs Node.js.

| Where | Text |
|---|---|
| The Install dialog | `Node.js is not installed: npx and node must be on PATH.` |
| The Install dialog | `Node.js <V> is too old: <agent> needs Node.js <V> or newer.` |

1. Check in a terminal: `node --version` and `npx --version`.
2. Install Node.js from your system's packages or from https://nodejs.org/, with at least the version the dialog names.
3. Restart FreeCAD, so that it sees the new `PATH`.

For Claude there is a way without Node.js where the registry has a build for your system: **Install…**.

## The sandbox refuses to start

Only on Linux. The agent is never started without the sandbox unless you turn it off. What it protects is in [The agent's sandbox](../../security.md#the-agents-sandbox-linux).

| Text after `Cannot start the agent in its sandbox:` | Fix |
|---|---|
| `its project folder is your home folder (or contains it), ...` | Save the document in a folder of its own, then **New chat** |
| `bwrap was not found. ...` | Install the package `bubblewrap` |
| `bwrap cannot create a sandbox on this system (<reason>). ...` | The steps below |
| `xdg-dbus-proxy, which gives Antigravity its keyring, did not start (<reason>). ...` | [Antigravity and its keyring](#antigravity-and-its-keyring) |

When `bwrap` cannot create its sandbox:

1. Repeat the chat's own check in a terminal. It prints the same reason, and `0` when it works:

   ```sh
   bwrap --ro-bind / / --unshare-user -- true; echo $?
   ```

2. The usual reason is a system that forbids unprivileged user namespaces, for example Ubuntu through AppArmor. Ask whoever administers the computer to allow them for `bwrap`. The CI of this project lifts the restriction for the whole system with `sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`. That is fine for a machine that is thrown away, but on your computer it removes a protection from every program.
3. The chat checks again at each start after a failure, so FreeCAD does not need a restart.

**Last resort: turn the sandbox off**, in **Edit > Preferences > MaxFCAgent**. The agent can then write wherever you can. Claude and Codex still have limits of their own, but Gemini, Antigravity and a custom command have none: see [The agent's own tools](../../security.md#the-agents-own-tools). Turn it on again when the cause is fixed.

## Antigravity and its keyring

Antigravity keeps its sign-in in the system keyring, which the sandbox reaches only through `xdg-dbus-proxy`. Without it, the agent starts but may fail with `session/new failed: Authentication required (-32000)`.

| Text | Fix |
|---|---|
| `... (xdg-dbus-proxy was not found), so it may not sign in. ...` | Install the package `xdg-dbus-proxy`, then **New chat** |
| `... (no session D-Bus was found), so it may not sign in. ...` | Start FreeCAD inside your desktop session. `echo $XDG_RUNTIME_DIR $DBUS_SESSION_BUS_ADDRESS` shows what the terminal has |
| `xdg-dbus-proxy, ..., did not start (<reason>). ...` | Read the reason. The proxy has 5 seconds. Try **New chat** once, then [escalate](#escalate) |
| `Its keyring is reachable through a filtered D-Bus proxy ...`, and it still does not sign in | Unlock the keyring, then see [Sign-in](#sign-in) |

## Sign-in

`<method> failed: <text> (<code>)` carries the agent's own text. For a missing sign-in it is usually `Authentication required (-32000)`. MaxFCAgent has no sign-in window: it does not send the ACP request for it (`AcpClient`).

1. Run the agent's own program in a terminal, sign in there, and check that it answers.
2. Click **New chat**.
3. If it works in the terminal and not in the chat, check what is different:
   - **The home folder.** `tools/freecad-dev.py` uses another one: see [Local setup](../local-setup.md#4-start-freecad-with-the-addon).
   - **The environment.** A sign-in through a variable works only if the variable has a name that passes: see [Open the chat](../../chat.md#open-the-chat). FreeCAD must have it too.
   - **The keyring**, for Antigravity: the section above.
   - **A credential in a place the sandbox hides**: see [the list](../../security.md#the-agents-sandbox-linux).

A model through an API key has other messages: see [the errors of a model's server](../errors.md#apierror-from-a-models-server).

## Another protocol version

`The agent speaks ACP protocol version <V>; MaxFCAgent needs version 1. The agent was stopped.`

1. Update the agent: **Update…** in **⚙** if MaxFCAgent installed it, or with your own tools if it is on `PATH`. A program on `PATH` is used before an installed one.
2. If `<V>` is `None`, the program did not answer with a version. Check that the command starts its ACP mode, for example `agy acp` and not `agy`.
3. If the newest version of the agent speaks only a later protocol, install an earlier one and [escalate](#escalate).

## The agent stops

1. Read `Agent stderr (last lines):` under the error. It is the agent's own explanation.
2. Find the line `Starting the agent: <command> (in <folder>)`, and run that command in a terminal, in that folder. A working agent waits for input without writing anything. Stop it with Ctrl+C.
   - If it fails there too, the problem is in the agent or in Node.js.
   - If it works there, the difference is the environment or the sandbox: compare as in [Sign-in](#sign-in).
3. If `malformed line from the agent: ...` appears, the program writes other text on its standard output. For a command of yours, take that output out.
4. If MaxFCAgent installed the agent, **Uninstall** and **Install…** give a clean copy. The sign-in is kept.

## No python3

Only an agent that does not take MCP over HTTP needs it, or any agent when that server cannot start. The line before says so: `The MCP server over HTTP could not start (<reason>); using the stdio MCP server, which needs python3.`

Install Python 3.10 or later, so that `python3` is on the `PATH` of FreeCAD, and restart FreeCAD.

## Meanwhile

Another agent of the selector, or a [model through an API key](../../chat.md#use-a-model-through-an-api-key), may work: the last one needs no program, sandbox or bridge.

## Escalate

If the agent also fails in a terminal, report it to its own project. Otherwise open an issue at https://github.com/sclMAX/MaxFCAgent/issues with:

- every line of the chat from `Starting the agent:` on, and the stderr lines;
- the FreeCAD version, the system, the agent and its version;
- whether the sandbox is on.

Read the lines before you publish them: they hold folder names, and the command of a custom agent as you wrote it.

## Open questions

- Should the chat offer the sign-in of ACP itself, and stop an agent whose session failed? TBD (owner: sclMAX)
- What should a user of Ubuntu do to allow `bwrap` without lifting the restriction for the whole system? TBD (owner: sclMAX)
