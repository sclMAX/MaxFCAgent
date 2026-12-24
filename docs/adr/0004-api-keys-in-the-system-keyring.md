---
title: 0004 — Keep API keys in the system keyring
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_client.py
verified: e2ad000
status: current
---

# 0004. Keep API keys in the system keyring

- **Status:** accepted
- **Date:** 2026-12-23
- **Deciders:** sclMAX, project owner
- **Affects:** [api-agent](../features/api-agent/README.md)
- **Records:** [agent-config.md](../../odd/tasks/agent-config.md) (S8, L2, L11, L25) and the research note [phase5-direct-api.md](../../odd/spikes/phase5-direct-api.md)

## Context

[MaxFCAgent's own agent](0005-own-agent-for-api-models.md) calls model servers with the user's API key, so the key has to be kept somewhere. FreeCAD's preferences are plain text. The addon should gain no dependency (L11), and the agents it starts must not get the key.

## Decision

The owner chose "Guardar en el keyring del sistema" (L2; keep them in the system keyring).

- Keys go to the Secret Service on Linux, the Keychain on macOS and the Credential Manager on Windows. They are never in a preference, a file or an environment variable (`keyring_store.py:KeyStore`).
- No new dependency: `secret-tool`, `security`, and Windows' `advapi32` through `ctypes` (L11).
- A key goes to those programs through standard input, never in their arguments.
- A key is saved with the origin (scheme, host and port) of its provider, and is given only for that origin.
- A save is read back, because the programs can report success with nothing kept (L25).
- Without a working keyring the key stays in memory until FreeCAD closes, and the user is told (L11).
- A saved key is never shown again (S8).

## Alternatives considered

| Option | Why not |
|---|---|
| The key as plain text in FreeCAD's preferences | The research note kept it as "the last resort"; S8 rules it out |
| `env:`, `file:` and `cmd:` sources, recommended by the note | The owner chose the keyring. The note warns that a `cmd:` text is itself executable |
| A keyring library for Python | It is not in the standard library (research note) |
| The origin as an attribute of the entry | Inside the secret, each provider has one entry and a save replaces it in one step on the three systems (L25) |

## Consequences

- **Good:** the key is protected from other users and from who reads the disk.
- **Good:** a provider moved to another server does not get the old key.
- **Bad:** Linux needs `secret-tool`. The keyring may ask to be unlocked, so it is read on a worker thread.
- **Bad:** a program the user runs can ask the unlocked keyring for a key, Antigravity in its sandbox included. This is an accepted limit (L11): see [Known limits](../security.md#known-limits).
- **Bad:** when a removal fails, the key can stay in the keyring. See [Remove a provider and its key](../features/api-agent/flows.md#remove-a-provider-and-its-key).

## Open questions

- Has the store been tried on a real macOS Keychain or Windows Credential Manager? The record says only fakes were (L25). TBD (owner: sclMAX)
