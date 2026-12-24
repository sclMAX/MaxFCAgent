---
title: 0003 — Sandbox the agent process
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/chat/providers.py
verified: e2ad000
status: current
---

# 0003. Sandbox the agent process

- **Status:** accepted
- **Date:** 2026-12-20
- **Deciders:** sclMAX, project owner
- **Affects:** [agent-providers](../features/agent-providers/README.md), [chat](../features/chat/README.md)
- **Records:** [security-hardening.md](../../odd/tasks/security-hardening.md) (S1, S1a, L4, L8, L12), [security-followups.md](../../odd/tasks/security-followups.md) (S1a, S4a), [antigravity-keyring.md](../../odd/tasks/antigravity-keyring.md) (S2, L3)

## Context

The chat starts third-party agents as programs of the user. They have tools of their own: a shell, files, the web. Before this decision nothing limited them, and they inherited FreeCAD's whole environment (security-hardening L1).

ACP gives the client no way to forbid an agent's own tools (L4). MaxFCAgent can restrict those of Claude and Codex, but not those of Gemini, Antigravity or a custom command.

## Decision

The owner chose "Sandbox del agente (bwrap, solo Linux)", with "escritura solo en la carpeta del proyecto; el resto en solo lectura" (S1; writing only in the project folder, the rest read-only), and "Activo por defecto, con opción de apagarlo" (S1a; on by default, with a way to turn it off).

- On Linux the chat runs every agent program inside bubblewrap (`sandbox.py:prepare`). The exact folders are in [The agent's sandbox](../security.md#the-agents-sandbox-linux).
- If the sandbox is on and cannot be made, the agent does not start. It never falls back to running without one.
- Only the user turns it off, with the `AgentSandbox` preference. The chat then says so.
- The settings, hooks and plugins inside an agent's state folders are read-only when they exist (security-followups S1a).
- Antigravity alone reaches the system keyring, through a D-Bus proxy that lets only `org.freedesktop.secrets` through (antigravity-keyring S2).

The same work also limits the agent's environment and own tools: see [The agent's own tools](../security.md#the-agents-own-tools).

## Alternatives considered

| Option | Why not |
|---|---|
| Claude Code's own sandbox | It wraps only Bash, and its documentation says that it "isn't a security boundary" (L4) |
| Gemini's own sandbox | It works only through docker or podman, and was not proven under ACP (L4) |
| For Antigravity, the whole session D-Bus | `systemd-run --user` would be a way out of the sandbox (antigravity-keyring L3) |
| A separate network | It would cut off what the agent uses: "the agent needs the host network" (security-followups S4a) |

The records discuss no sandbox for Windows or macOS.

## Consequences

- **Good:** an agent with a shell cannot write outside the listed folders, nor see the user's best-known credentials.
- **Bad:** Linux users need `bwrap`, and Antigravity's users also `xdg-dbus-proxy`.
- **Bad:** a document saved directly in the home folder cannot be used with the sandbox (L12).
- **Bad:** Antigravity can ask the unlocked keyring for any secret. The owner accepted it: "el agente podría leer cualquier secreto del keyring desbloqueado, no solo el suyo" (antigravity-keyring S2).
- **Bad:** Windows and macOS, both supported platforms, have no sandbox, and the chat does not say so. See the [threat model](../security/threat-model.md#agent-process-to-the-users-system).
- **Not covered:** reading and the network. See [Known limits](../security.md#known-limits).

## Open questions

- Is a sandbox planned for Windows and macOS? TBD (owner: sclMAX)
