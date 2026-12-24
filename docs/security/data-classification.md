---
title: Data classification
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/tools/fem_common.py
  - freecad/maxfcagent/tools/fem_run.py
  - freecad/maxfcagent/tools/gui.py
verified: 578f314
status: current
---

# Data classification

MaxFCAgent has no server of its own and collects nothing. The data is on the user's computer, and part of it goes to the service of the agent or model the user chose.

> Inferred: the classes below. The project has not defined any.

- **public**: anyone may have it.
- **internal**: of no use to others, but not meant for them.
- **personal**: the user's work or words, which may be confidential.
- **restricted**: a secret that gives access to something.

## What each kind is and where it lives

| Data | Class | Where it lives | Who can read it |
|---|---|---|---|
| Conversation | personal | Memory: `ChatController.transcript`, and `ApiAgent._messages` for the API agent | FreeCAD; the agent in use |
| Attachments (images, PDFs) | personal | Memory, until sent; then in the conversation | As the conversation |
| Model data | personal | The user's FreeCAD documents | Any agent, through the tools |
| Selection | personal | FreeCAD's memory | Any agent: with each message, or with `selection.get` |
| Bridge token | restricted | Memory and the bridge file | Programs of the same user, sandboxed agents included |
| HTTP secret | restricted | Memory | FreeCAD, and the agent of that session |
| API keys | restricted | System keyring; memory after the first use | Programs that can ask the unlocked keyring |
| Agent sign-ins | restricted | Each agent's own folder, for example `~/.claude`; the keyring for Antigravity | Programs of the user |
| Preferences | internal | FreeCAD's preferences, group `Mod/MaxFCAgent` | Programs of the user |
| Session folder | personal | The document's folder, or `~/MaxFCAgent/<date-time>` | Programs of the user |
| Installed agents | public | `<FreeCAD user data dir>/MaxFCAgent/agents` | Programs of the user |
| FEM working folders | personal | `maxfcagent-fem-*` in the system's temporary folder | This user |

Preferences hold no key, but they do hold folder paths, server addresses and the user's own agent commands. A command may contain whatever the user wrote in it.

## Where it goes, how it is protected and until when

| Data | Sent to | Protection | Kept until |
|---|---|---|---|
| Conversation | The agent's service, or the model server with every request | HTTPS to a model server. What an agent program uses is its own matter | FreeCAD quits (transcript); the chat ends (API agent) |
| Attachments | As the conversation | As the conversation | As the conversation. Unsent ones, until they are removed |
| Model data | What the agent reads through the tools goes to its service | None added by MaxFCAgent | The user decides |
| Selection | With each message | As the conversation | Its short text stays in the transcript |
| Bridge token | Nowhere outside this computer | File 0600, on Unix | The bridge stops. After a crash the file stays, with a token that no longer works |
| HTTP secret | The agent, through its standard input | Never logged or written by MaxFCAgent | The chat session ends |
| API keys | Only the provider's own origin | The system keyring; TLS, except on this computer | The user removes the provider. The copy in memory, until FreeCAD closes |
| Agent sign-ins | The agent's service | The agent's own | The agent decides. An uninstall keeps them |
| Preferences | Nowhere | None added by MaxFCAgent | The user changes them |
| Session folder | Nowhere by itself | The user's default file permissions | No code deletes it, except an empty one when the start is refused |
| Installed agents | Nowhere | sha256 of a binary checked at install | The user uninstalls or updates |
| FEM working folders | Nowhere | Folder 0700, on Unix | See below |

What an agent's service or a model provider keeps depends on its own terms. MaxFCAgent encrypts nothing on disk by itself.

### Details worth knowing

- **Attached PDF.** An ACP agent gets its full path (`ChatController._attachment`). A model server gets only the file name (`api_agent.py:_part`).
- **Selection.** It holds the document's name, each object's name and label, and the selected subelements (`controller.py:selection_blocks`).
- **Pictures of the model** go to a model server only if the user checked **This model accepts images**.
- **Captures.** A 3D view goes through a temporary PNG that is deleted as soon as it is read (`tools/gui.py:_save_png`).
- **FEM working folders.** They hold the input, results and log of a run. A new run or input of the same solver removes the old folder (`fem_run.py:release`). The folder of a run whose document is gone goes with a later `fem.*` call. No code removes them when FreeCAD exits, so the last ones stay in the temporary folder.
- **API keys to remove.** `ApiKeysToRemove` holds only provider ids, never keys.

More detail: [chat](../features/chat/data.md), [API agent](../features/api-agent/data.md), [bridge](../features/bridge-mcp/data.md), [agent providers](../features/agent-providers/data.md). The user's view is in [Data and environment](../security.md#data-and-environment).

## Open questions

- Are these the right classes? TBD (owner: sclMAX)
- How long should old session folders and FEM working folders stay? TBD (owner: sclMAX)
