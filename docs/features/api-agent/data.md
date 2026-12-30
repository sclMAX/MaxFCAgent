---
title: API agent, data model
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_client.py
verified: 6479ff1
status: current
---

# Data model

```mermaid
erDiagram
    PROVIDER ||--o| KEY : "has"
    PROVIDER ||--o{ CONVERSATION : "answers"
    CONVERSATION ||--o{ MESSAGE : "holds"
    MESSAGE ||--o{ TOOL_CALL : "asks for"
    PROVIDER {
        string id
        string name
        string url
        list models
        bool images
    }
    KEY {
        string provider_id
        string origin
        string key
    }
    MESSAGE {
        string role
        string content
    }
    TOOL_CALL {
        string id
        string name
        string arguments
    }
```

| Data | Where it lives | Until |
|---|---|---|
| Provider record | FreeCAD's preferences | The user removes it |
| Key | The system keyring, and memory | The user removes the provider. The copy in memory goes when FreeCAD closes |
| Conversation | Memory only | The chat ends |

## Provider record

`ApiProviders`, in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, is a JSON list. `api_providers.checked` validates each entry.

| Field | Type | Meaning | Valid values |
|---|---|---|---|
| `id` | string | Names the provider and its key | `api:` and 1 to 64 letters, digits, `.`, `_` or `-`. A new one is `api:<uuid>` |
| `name` | string | Shown in the chat | One line, not empty, cut at 60 characters |
| `url` | string | The base address, without `/chat/completions` | At most 500 characters. `https://`, or `http://` for `localhost`, `127.0.0.1` and `::1`. No user, query or fragment |
| `models` | list of strings | The models offered. The first is the default | At least one, each of at most 200 characters |
| `images` | bool | Whether pictures may be sent | `true` or `false`, for every model of the provider |

The record never holds a key, and `checked` drops any field that is not in this table.

Damaged data is not lost. An entry that is not valid is not offered and stays as it was written. If the text is not a JSON list, a copy goes to `ApiProvidersDamaged` before the next write, and an earlier copy is not replaced.

### Other preferences

| Name | Type | Meaning | Written by |
|---|---|---|---|
| `ApiProvidersDamaged` | string | The first text of `ApiProviders` that was not a list | `api_providers._write` |
| `ApiKeysToRemove` | JSON list of ids | Providers removed whose key the keyring has not answered about | `api_providers.set_removal` |

The model pick is in `ConfigPicks` and the chosen provider in `Provider`: see [the preferences of agent-providers](../agent-providers/README.md).

## Key

The keyring has one entry per provider id. Its secret is `<origin> <key>`, where the origin is `scheme://host:port` (`keyring_store.url_origin`). A key is given only for the origin it was saved for.

| System | Entry | Size limit |
|---|---|---|
| Linux | Attributes `application maxfcagent` and `provider <id>`, label `MaxFCAgent API key` | None in the code |
| macOS | A generic password with service `MaxFCAgent` and account `<id>` | The whole command: 4095 bytes |
| Windows | A generic credential `MaxFCAgent/<id>`, kept on this machine for this user | 2560 bytes, origin included |

A key must be printable ASCII. White space around it is dropped.

Two stores in memory keep it, both in objects that do not show the key when printed (`_SessionKey`). The client of a running chat also holds the one it uses.

- `keyring_store._SESSION_KEYS`: a key the keyring did not take. It wins over an older one in the keyring.
- `Keys._held`: a key already read, by provider and origin, so that the keyring is not asked again.

A key is never written to a preference, a file or an environment variable. `ApiClient.shown` removes it from every error, in the other spellings a server may use too.

## Conversation

`ApiAgent._messages` is a list of Chat Completions messages. The whole list goes with every request.

| Role | Content |
|---|---|
| `system` | The chat's instructions, once, at the start of the session |
| `user` | The text, then the attachments as `image_url` or `file` parts. Also the pictures of a round of tools, after its results |
| `assistant` | The model's text, its tool calls, and other text fields it sent, for example its reasoning |
| `tool` | The result of one call, by its id |

The list is always one the server accepts again:

- Every tool call has exactly one result, also after a cancel or an error.
- Arguments that are not a JSON object become `{}`, and the result says what was wrong.
- An id used twice, or a name the API does not accept, is replaced.

### Limits

| What | Limit | Constant |
|---|---|---|
| Rounds of tool calls in one prompt | 50 | `MAX_ROUNDS` |
| Characters of a tool result | 50,000, then it is cut and the model is told | `MAX_RESULT` |
| Tool calls in one answer | 128 | `MAX_TOOL_CALLS` |
| Characters of tool arguments in one answer | 1,048,576 | `MAX_ARGUMENTS` |
| Bytes of one stream event | 4 MiB | `MAX_EVENT` |
| Bytes of one answer | 64 MiB | `MAX_ANSWER` |
| Bytes of the model list | 4 MiB | `MAX_MODELS_BODY` |
| Characters of a server's error shown | 300 | `DETAIL_LENGTH` in `api_client.py` |

There is no limit on the length of the conversation. The server refuses it when it no longer fits, and the chat then suggests a new one.

## Retention

- The conversation is not saved. `ApiAgent.close` drops it.
- What the provider keeps of each request depends on its own terms.
- After a failed removal the key may stay in the keyring: see [Remove a key](flows.md#remove-a-provider-and-its-key).
