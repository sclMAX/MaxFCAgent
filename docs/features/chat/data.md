---
title: Chat — data model
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
  - freecad/maxfcagent/chat/transcript.py
  - freecad/maxfcagent/chat/markup.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/turns.py
  - freecad/maxfcagent/tools/gui.py
  - freecad/maxfcagent/init_gui.py
verified: 176e049
status: current
---

# Data model

The chat has no database and no schema on disk. Its records are Python dicts and small objects in memory. The names below are the ones in the code.

```mermaid
erDiagram
    CHAT_CONTROLLER ||--o{ TRANSCRIPT_ENTRY : transcript
    CHAT_CONTROLLER ||--o{ PENDING_ATTACHMENT : attachments
    CHAT_CONTROLLER ||--o{ PERMISSION_REQUEST : permissions
    CHAT_CONTROLLER ||--o| LAST_TURN : "undoes through turns"
    TRANSCRIPT_ENTRY ||--o{ SENT_ATTACHMENT : "user entry only"
    PERMISSION_REQUEST ||--o{ PERMISSION_OPTION : options
    LAST_TURN ||--o{ TURN_DOCUMENT : "one per document"
    TRANSCRIPT_ENTRY {
        string kind
        string text
    }
    PENDING_ATTACHMENT {
        string name
        string mimeType
        string capability
        dict block
    }
    PERMISSION_REQUEST {
        any request_id PK
        string title
    }
    PERMISSION_OPTION {
        string optionId
        string name
        string kind
    }
    TURN_DOCUMENT {
        string document PK
        list steps
        bool user_edited
        bool undid_earlier
        int revision
    }
```

## Transcript entries

`ChatController.transcript` is a list, oldest first. `render_items` (`transcript.py`) turns it into bubbles and folds consecutive tool entries into one group.

| Field | In kinds | Meaning | Written by |
|---|---|---|---|
| `kind` | all | `user`, `agent`, `tool`, `info` or `error` | `_add`, `_tool_call` |
| `text` | all but `tool` | The message. Agent chunks are joined to the last entry while it is an `agent` one | `_add`, `_add_agent_text` |
| `selection` | `user` | Short text of the selection that was sent, `""` for none | `send`, `summarize_selection` |
| `attachments` | `user` | `name`, `mimeType` and `data` of each one sent; `data` is base64 for an image and `None` for a PDF | `send` |
| `id` | `tool` | The agent's `toolCallId` | `_tool_call` |
| `title` | `tool` | The agent's title, `tool call` until it sends one | `_tool_call` |
| `status` | `tool` | What the agent reports, `pending` at first; see [States](states.md#tool-call) | `_tool_call` |
| `toolKind` | `tool` | The ACP tool kind, or `None` | `_tool_call` |
| `command` | `tool` | The FreeCAD command, when the call is MaxFCAgent's `call_command`; else `None` | `_call_command_arguments` |

Only `agent_message_chunk`, `tool_call` and `tool_call_update` reach the transcript. `on_session_update` ignores any other update kind, and updates of another session id.

## Pending attachments

`ChatController.attachments` holds what goes with the next message.

| Field | Meaning | Valid values |
|---|---|---|
| `name` | Shown name | The file name, `Screenshot` (translated), `markup-N.png` or `pasted-N.png` |
| `mimeType` | Type found from the content for images | `image/png`, `image/jpeg`, `application/pdf` |
| `capability` | The `promptCapabilities` flag the agent must have set to true | `image`, `embeddedContext` |
| `block` | The ACP content block that is sent | An `image` block, or a `resource` block with a `file://` URI and the PDF in base64 |

| Limit | Value | Why | Code |
|---|---|---|---|
| Image | 3.75 MB (`5 * MB * 3 // 4`) | Its base64 stays under 5 MB | `IMAGE_MAX_BYTES` |
| PDF | 20 MB | About 28 MB in base64, under a 32 MB request | `PDF_MAX_BYTES` |

The capability is checked when the attachment is added (`_accepts`) and again in `send`, because a New chat can bring an agent that takes less.

## Permission requests

A request is kept twice, under the agent's JSON-RPC request id:

- `AcpClient.pending_permissions`: the raw `params`, until it is answered.
- `ChatController.permissions`: `title` and `options`, while the user can choose. Options that are not objects with a string `optionId` are dropped.

The title is the one of the request, else that of the known tool call, else "a tool call". The option's `kind` only picks the look of its button (`permission_role`).

## Turn and undo records

`turns.py` keeps at most two records, in the module: the running turn (`_running`) and the last finished one (`_last`).

| Record | Field | Meaning | Written by |
|---|---|---|---|
| `_Turn` | `user_edits` | User edits of each open document when the turn began | `begin` |
| `_Turn` | `steps` | Document name → titles of the undo steps left, oldest first | `_committed`, `_undone` |
| `_Turn` | `undid_earlier` | Documents where the agent undid a step made before the turn | `_undone` |
| `_Turn` | `opening` | Document name → title of the registry transaction being filled | `_opened` |
| `_Turn` | `limits` | Document name → its undo limit before the turn raised it | `_opened` |
| `_last` entry | `steps`, `user_edited`, `undid_earlier`, `revision` | What `_check` needs to decide if the turn can be undone | `end` |

An entry of a document closed during the turn has only `steps`. The controller keeps its own flag, `_finished_turn`, for the undo link.

## Session data

These fields of `ChatController` last as long as one agent, except where noted.

| Field | Meaning |
|---|---|
| `_generation` | Number that tells this session from a replaced one; read through `session` |
| `session_folder` | The new folder made for this session, or `None` when the document's folder is used |
| `prompt_capabilities` | What the agent accepts, from `initialize` |
| `config_options` | The agent's session options (model, effort...), as last sent |
| `_picks` | The user's picks per provider. Lasts as long as the dock |
| `_unsaved` | Model and effort picks to save once the agent confirms them |
| `_untold_grants` | Folders given to the chat that no prompt has told the agent of yet |
| `_stderr` | Last 2000 characters of the agent's stderr; at most 20 lines are shown on exit |

## Markup

`Markup.items` is both the drawing order and the undo history. It holds `Stroke`, `Arrow`, `Text` and `Crop`, and the changes `Move`, `Delete` and `Restyle`. All coordinates are image pixels, whatever the window's scale. The items are lost when the editor closes: only the flattened PNG goes to the controller.

## What is written to disk

| Data | Where | Code |
|---|---|---|
| Session folder | `~/MaxFCAgent/<YYYY-MM-DD_HH-MM-SS>` in local time, with `-2`, `-3`... when taken; only when the active document has no saved file | `new_session_folder` |
| Capture of a 3D view | A `maxfcagent-*.png` file in the system's temporary folder | `_save_png` in `tools/gui.py` |
| Mark of the toolbar of versions before 0.3.0 | `ToolbarSetUp` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent` | `_retire_global_toolbar` |
| Accepted services | `Consents`, a JSON list in the same preference group. A custom command is kept as a digest, since it may hold a key | `consent.give` |
| Provider choice, model and effort picks | The same preference group; see [agent-providers](../agent-providers/README.md) | `providers.save`, `providers.save_pick` |

The transcript, the attachments and the permission answers are never written to disk by the chat. The session folder is empty when it is made: what appears in it comes from the agent or from the tools.

## Retention

| Data | Kept until |
|---|---|
| Transcript | FreeCAD quits. New chat, Disconnect, another provider and closing the dock keep it: no code clears the list |
| Pending attachments | They are sent or removed. They survive New chat and closing the dock |
| Permission requests | They are answered, or the turn or the agent ends |
| Last finished turn | It is undone, another turn begins and ends, or FreeCAD quits |
| Folders given to the chat | The session ends (`path_policy.set_session_folder`) |
| Session folder | No code deletes it. The one exception is a start that is refused: `ChatController.start` removes the folder if it is empty |
| Temporary capture | Removed as soon as it is read |

What the agent itself stores (its sign-in, its own logs) is outside the chat. The chat never asks an agent to reload an old session: `AcpClient` sends only `session/new`.

## Open questions

- Should old session folders in `~/MaxFCAgent` be cleaned up, and after how long? `TBD (owner: sclMAX)`
