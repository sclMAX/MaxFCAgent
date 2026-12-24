---
title: API agent, flows
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_tools.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_dialog.py
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
verified: 176e049
status: current
---

# Flows

## A turn with tool calls

```mermaid
sequenceDiagram
    autonumber
    participant C as ChatController
    participant A as ApiAgent (main thread)
    participant K as KeyedClient (worker thread)
    participant S as Model server
    participant T as Tools (main thread)
    C->>A: prompt(text, attachments)
    loop until an answer without calls, at most 50 rounds
        A->>K: chat(messages, tools)
        K->>K: take the key, from memory or the keyring
        K->>S: POST /chat/completions (stream)
        S-->>K: pieces of text and tool calls
        K-->>A: text, through the queue
        A-->>C: agent_message_chunk
        K-->>A: the whole answer
        opt it has tool calls
            loop each call, one per poll
                A->>T: run_tool(name, arguments)
                T-->>A: result or error
                A-->>C: tool_call_update
            end
        end
    end
    A-->>C: on_prompt_finished
```

- The calls run in the order the model gave. A tool's error is a result the model reads, and does not end the turn.
- A call with an unknown name, or with arguments that are not a JSON object, runs nothing. The model is told why.
- The pictures of a round go in one `user` message after all its results.
- An answer cut by its length or by a filter runs none of its calls.
- After an error the user's message stays in the conversation, so the next message goes on from there. The text of the broken answer stays only in the transcript.

## Retries and time limits

`ApiClient._open` repeats a request at most twice, and only before any of the answer was given:

| What happened | Tried again |
|---|---|
| Status 429, 500, 502 or 503 | Yes, after 1 and 3 seconds, or the time in `Retry-After` |
| Connection refused | Yes, after 1 and 3 seconds |
| `Retry-After` over 30 seconds | No: the error is shown at once |
| Status 504 | No: the server may have handled the request, and charged for it |
| Any other status, a time-out, a TLS error or a redirect | No |
| The stream breaks in the middle | No |

| Limit | Value | Constant |
|---|---|---|
| To connect, for each address and step | 15 s | `CONNECT_TIMEOUT` |
| Without a byte from the server | 300 s | `READ_TIMEOUT` |

A stream that breaks after its finish reason counts as whole. **Fetch list** follows the same rules.

## Cancel

Esc or the stop button calls `ApiAgent.cancel`. It is safe at any moment, and nothing waits for it.

| When | What happens |
|---|---|
| Waiting for the key | The request ends at once. The keyring's prompt stays open, and the next request takes its result |
| Connecting | The connection is left behind and closed when it comes |
| Sending, waiting or reading | The socket is shut down. The text that came is kept in the conversation, its tool calls are not |
| Waiting before another try | The wait ends |
| A tool is running | The tool finishes. The other calls get "Cancelled by the user: this call did not run." |

The turn ends as `cancelled`. Every call has a result, so the conversation can go on.

## Attachments

What can be attached depends on the provider:

| Attachment | Taken when |
|---|---|
| PNG or JPEG | **This model accepts images** is on |
| PDF | The server is `openrouter.ai` or `api.openai.com` (`PDF_SERVERS`) |

`ApiAgent.initialize` advertises only what holds. The chat refuses anything else before it is attached, and nothing is sent.

### Attachments the server refuses

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant A as ApiAgent
    participant S as Model server
    U->>A: message with an image
    A->>S: POST
    S-->>A: 400, no images
    A->>A: replace every attachment with a note
    A-->>U: the error, and that they were left out
    U->>A: next message
    A->>S: POST without attachments
    S-->>A: answer
```

Without this, every later request would be refused too, since the whole conversation goes each time.

- It happens on status 400, 404, 413, 415 or 422, or when the error's text speaks of images or files.
- All the pictures and files go, those of the tools included: servers rarely say which one it was.
- Those statuses have other causes too. The attachments go also when they were not the reason.
- Picking another model drops them as well, without a message in the chat.

## Errors shown to the user

| Error | Added advice |
|---|---|
| 401 or 403 | Check the provider's API key. After a 401 the key is read from the keyring again with the next message |
| 413, or a text about the context length | The conversation may be too long: start a new chat |
| No key for a server that needs one | Where to enter it |
| The provider was moved to another server | Start a New chat |
| The keyring failed | The next message asks it again |

## Save a key

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant D as ApiDialog
    participant K as Keys (worker thread)
    participant R as System keyring
    U->>D: Add or Save
    D->>D: check the entry
    D->>K: save(id, url, key)
    K->>R: write
    K->>R: read back
    alt the same key comes back
        K-->>D: saved
        D-->>U: the dialog closes
    else missing, locked, refused or too long
        K->>K: keep the key in memory
        K-->>D: saved only until FreeCAD closes, and why
        D-->>U: the message, then Close
    end
```

- The provider's record is written after the key, so a provider without its key is never offered by a failed save.
- The key is read back because the exit code of the program does not prove that it was saved.
- A key with a character that is not printable ASCII is refused, and nothing changes. The dialog stays open.
- Each run of the keyring program has 120 seconds, the unlock prompt included (`TIMEOUT`).
- The key goes to `secret-tool` and `security` through standard input, never in their arguments. The Windows call is in the same process.

**Cancel while it saves.** If the key was saved all the same, a new provider's key is deleted. An edit is finished instead, since the old key is already gone.

**Edit without typing a key** keeps the saved one. It is refused when the address moved to another server that needs a key.

## Read a key

`Keys.read` looks in memory first, then in the keyring, and remembers what it finds.

| The keyring | A server that needs a key | A server on this computer |
|---|---|---|
| Has the key | It is used | It is used |
| Has no key | The turn ends with an error. The chat does not ask again until the provider is saved or a **New chat** starts | The request goes without a key |
| Fails or stays locked | The turn ends with an error, and the next message asks again | The request goes without a key, and the chat does not ask again |

## Remove a provider and its key

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant D as ChatDock
    participant P as Preferences
    participant K as Keys (worker thread)
    participant R as System keyring
    U->>D: Remove, and confirm
    D->>P: remove the record, its picks and the choice
    D->>P: add the id to ApiKeysToRemove
    D->>K: delete(id)
    K->>R: clear, then look for it
    alt it is gone
        K-->>D: done
    else the keyring failed, or still has it
        K-->>D: the reason
        D-->>U: a warning
    end
    D->>P: take the id out of ApiKeysToRemove
```

- The provider goes even if the keyring fails. MaxFCAgent does not try again after it has told the failure: the user removes the entry with the keyring's own program.
- If FreeCAD closes before the keyring answers, the id stays in `ApiKeysToRemove`. The next time the chat dock is made, `ChatDock.retry_removals` tries once more.
- `KeyStore.delete` clears and looks twice, since `secret-tool` leaves a locked entry without saying so.
