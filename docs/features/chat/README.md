---
title: Chat
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
  - freecad/maxfcagent/chat/consent.py
  - freecad/maxfcagent/chat/composer.py
  - freecad/maxfcagent/chat/topbar.py
  - freecad/maxfcagent/chat/transcript.py
  - freecad/maxfcagent/chat/markup.py
  - freecad/maxfcagent/chat/markup_editor.py
  - freecad/maxfcagent/chat/theme.py
  - freecad/maxfcagent/chat/config_dialog.py
  - freecad/maxfcagent/chat/settings_widgets.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/turns.py
  - freecad/maxfcagent/commands.py
  - freecad/maxfcagent/init_gui.py
  - freecad/maxfcagent/i18n.py
  - freecad/maxfcagent/tools/gui.py
verified: 578f314
status: current
---

# Chat

The chat is a dock inside FreeCAD where the user talks to an agent that drives the open documents. MaxFCAgent is the client side of the Agent Client Protocol (ACP) version 1: it starts the agent, sends it the user's messages and shows what it answers. The agent changes the model through the MaxFCAgent tools, not through ACP.

This page is for developers. The user guide is [docs/chat.md](../../chat.md).

Main use cases:

- Connect to an agent, after accepting what its service gets. Nothing starts before that.
- Talk to an agent, with the current FreeCAD selection sent as context.
- Attach a capture of the view, a marked-up capture, an image or a PDF.
- Answer the agent's permission requests.
- Stop a turn, or undo everything the last turn did.
- Give the chat one more folder, until it ends.

## Components (C4 level 3)

```mermaid
flowchart TB
    user["User"]
    subgraph freecad["FreeCAD process, Qt main thread"]
        cmd["OpenChat command"]
        dock["ChatDock"]
        views["TopBar, Transcript, Composer"]
        markup["MarkupEditor and Markup"]
        settings["ConfigDialog"]
        consent["consent"]
        ctl["ChatController"]
        acp["AcpClient"]
        proc["QProcessTransport"]
        poll["PollTransport"]
        turns["turns"]
        capture["capture_current_view"]
        own["ApiAgent (api-agent)"]
        providers["Providers, sandbox (agent-providers)"]
        bridge["Bridge and MCP server (bridge-mcp)"]
    end
    agent["ACP agent process"]
    user --> cmd --> dock
    dock --> views
    dock --> markup
    dock --> settings
    dock --> consent
    dock <-->|"actions, view interface"| ctl
    ctl --> acp -->|"JSON-RPC lines"| proc <-->|"stdin, stdout"| agent
    ctl --> own
    poll -->|"poll()"| own
    ctl --> turns
    ctl --> capture
    ctl --> providers
    ctl -->|"starts"| bridge
    agent -->|"tool calls, MCP"| bridge
```

| Component | Responsibility | Code |
|---|---|---|
| `OpenChat` | The **Agent chat** command. Imports the dock only when it runs, so PySide widgets load late | `freecad/maxfcagent/commands.py` |
| `OpenSettings`, `open_settings` | The **Settings…** command: the same dialog as the ⚙ button, over the dock, which is made hidden if there is none | `freecad/maxfcagent/commands.py`, `freecad/maxfcagent/chat/dock.py` |
| `init_gui` | Loads the translations, registers the commands and the preferences page, and adds the toolbar and the **Tools > MaxFCAgent** submenu to every workbench ([ADR 0006](../../adr/0006-no-workbench.md)). Once, retires the global toolbar of earlier versions | `freecad/maxfcagent/init_gui.py` |
| `open_chat`, `ChatDock` | One dock per FreeCAD. Wires widget callbacks to the controller and implements the view interface; opens the dialogs | `freecad/maxfcagent/chat/dock.py` |
| `consent` | What the user accepts before the first connection to each service, and the memory of it (`Consents`), without Qt | `freecad/maxfcagent/chat/consent.py` |
| `QProcessTransport` | Runs one agent process, with exactly the environment it is given | `freecad/maxfcagent/chat/dock.py` |
| `PollTransport` | Polls MaxFCAgent's own agent from a timer: every 40 ms while it works, 250 ms while idle | `freecad/maxfcagent/chat/dock.py` |
| `ChatController` | All the logic, without Qt: session, turn, permissions, attachments, config picks and transcript | `freecad/maxfcagent/chat/controller.py` |
| `AcpClient`, `AcpListener` | ACP v1 over newline-delimited JSON-RPC 2.0, without I/O, threads or Qt | `freecad/maxfcagent/acp/client.py` |
| `turns` | Counts the undo steps of a turn and undoes them together | `freecad/maxfcagent/turns.py` |
| `TopBar` | Provider, model and effort selectors, state dot, folders, Connect, Disconnect and New chat | `freecad/maxfcagent/chat/topbar.py` |
| `Transcript` | Message bubbles, tool groups, permission cards and the working indicator | `freecad/maxfcagent/chat/transcript.py` |
| `Composer` | Command bar, selection chip, pending attachments, input and the Send/Stop button | `freecad/maxfcagent/chat/composer.py` |
| `Markup` | The marks on a capture and their undo history, without Qt | `freecad/maxfcagent/chat/markup.py` |
| `MarkupEditor` | The window over `Markup`; renders the marked PNG | `freecad/maxfcagent/chat/markup_editor.py` |
| `ConfigDialog` | The settings window; the agents and API providers it lists belong to `agent-providers` | `freecad/maxfcagent/chat/config_dialog.py` |
| `theme`, `settings_widgets` | Color tokens read from the FreeCAD theme, and the widgets that paint themselves | `freecad/maxfcagent/chat/theme.py`, `freecad/maxfcagent/chat/settings_widgets.py` |
| `capture_current_view` | PNG of the active 3D view or TechDraw page as the user sees it | `freecad/maxfcagent/tools/gui.py` |
| `translate`, `QT_TRANSLATE_NOOP` | UI text through FreeCAD's translator; English without it | `freecad/maxfcagent/i18n.py` |

## Design rules in the code

- **Connect starts it.** `ChatDock._connect` is behind Connect, New chat and a message sent without a connection. `ChatController.start` also asks `may_start`, so no path reaches a service the user has not accepted.
- **One thread.** The controller, the client and the widgets run on the Qt main thread. The transport calls back on that thread (`controller.py`, module docstring).
- **Logic without Qt.** `ChatController`, `AcpClient` and `Markup` import no Qt. The widget modules keep their decisions in plain functions, so the host tests cover them without FreeCAD.
- **The view interface.** The controller only says what changed: `transcript_changed`, `permissions_changed`, `attachments_changed`, `config_changed` and `state_changed`. The dock then reads the controller again. Transcript redraws are grouped, at most one every 50 ms (`REDRAW_DELAY_MS`).
- **Dropped sessions stay silent.** Each callback of a transport carries the `_generation` it was made for. `_drop_process` raises the number, so late output of an old agent is ignored.
- **Minimal client.** `CLIENT_CAPABILITIES` offers no file system and no terminal to the agent. The only agent request that is answered is `session/request_permission`; any other gets error -32601.
- **Same interface for both agents.** `ApiAgent` has the methods of `AcpClient` that the controller uses, so a model behind an API needs no second controller.

## Depends on / used by

- Uses:
  - [agent-providers](../agent-providers/README.md): which agent to run, its environment, install, sandbox and web switch.
  - [api-agent](../api-agent/README.md): MaxFCAgent's own agent.
  - [bridge-mcp](../bridge-mcp/README.md): the bridge started by the chat, and the MCP server (HTTP or stdio) given to the agent.
  - [tool-registry](../tool-registry/README.md): `turns` counts the transactions made inside a registry call (`context.in_registry_call`).
  - [annotations](../annotations/README.md): the composer's **Add note** button runs `MaxFCAgent_AddNote`.
  - `freecad/maxfcagent/path_policy.py`: the session folder and the folders given to one chat. See [Security](../../security.md#folders-the-tools-may-use).
- Used by: the user. `theme` and `settings_widgets` are also used by the dialogs of `agent-providers` and by the preferences page (`freecad/maxfcagent/preferences.py`).

## Tests

| What | Where |
|---|---|
| Controller and an end-to-end run against a fake agent | `tests/host/test_chat_controller.py` |
| Dock and transports, with Qt stand-ins | `tests/host/test_chat_dock.py` |
| Consent | `tests/host/test_consent.py` |
| ACP client | `tests/host/test_acp_client.py` |
| Widgets' decisions | `tests/host/test_composer.py`, `tests/host/test_topbar.py`, `tests/host/test_transcript.py`, `tests/host/test_markup.py`, `tests/host/test_markup_editor.py`, `tests/host/test_theme.py` |
| Undo per turn and captures, inside FreeCAD | `tests/freecad/test_turns.py`, `tests/freecad/test_gui_capture.py` |

## See also

[Data](data.md) · [States](states.md) · [Flows](flows.md) · ADRs: [0002 MCP over HTTP](../../adr/0002-mcp-over-http-inside-freecad.md), [0003 Sandbox](../../adr/0003-sandbox-the-agent-process.md)
