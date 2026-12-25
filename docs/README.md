# MaxFCAgent documentation

MaxFCAgent is a FreeCAD addon that lets an AI agent inspect and change CAD models through typed tools. The agent works from a chat inside FreeCAD, or from outside it over MCP.

## Start here

| You want to | Read |
|---|---|
| Use the chat | [Chat inside FreeCAD](chat.md), [Notes in the document](notes.md) |
| Know what is protected and what is not | [Security](security.md) |
| Run the project from a checkout | [Local setup](operations/local-setup.md), then [Development](development.md) for tests and CI |
| Understand how it is built | [System context](architecture/c4-context.md), then [Containers](architecture/c4-containers.md) |
| Look up a word | [Glossary](glossary.md) |
| Look up a tool | [Tool catalog](api/tools.md) (generated) |
| Add tools from your own workbench | [ADR 0001](adr/0001-agent-api-v1.md) |

## Features

| Feature | What it does |
|---|---|
| [tool-registry](features/tool-registry/README.md) | Finds, validates, runs and verifies the tools |
| [bridge-mcp](features/bridge-mcp/README.md) | Carries tool calls from an agent to FreeCAD |
| [chat](features/chat/README.md) | The dock: conversation, attachments, permissions, undo of a turn |
| [agent-providers](features/agent-providers/README.md) | Finds, installs and starts the agents, in a sandbox on Linux |
| [api-agent](features/api-agent/README.md) | MaxFCAgent's own agent for models behind an API key |
| [workbench-tools](features/workbench-tools/README.md) | The tools of each FreeCAD workbench and their guides |
| [workbench-adapters](features/workbench-adapters/README.md) | Tools that other workbenches add |
| [annotations](features/annotations/README.md) | Notes that the user and the agent leave in the document |

## Architecture

- [System context](architecture/c4-context.md): users, external systems and supported platforms.
- [Containers](architecture/c4-containers.md): the processes, how they talk and where data lives.
- [Deployment](architecture/deployment.md): CI and distribution.
- [Non-functional requirements](architecture/nfr.md): the limits in the code, and the targets nobody has set.

## Decisions

| ADR | Status | Decision |
|---|---|---|
| [0001](adr/0001-agent-api-v1.md) | accepted | AGENT_API v1, the contract for workbench adapters |
| [0002](adr/0002-mcp-over-http-inside-freecad.md) | accepted | Serve MCP over HTTP from inside FreeCAD |
| [0003](adr/0003-sandbox-the-agent-process.md) | accepted | Run the agent process in a sandbox |
| [0004](adr/0004-api-keys-in-the-system-keyring.md) | accepted | Keep API keys in the system keyring |
| [0005](adr/0005-own-agent-for-api-models.md) | accepted | Use an agent of our own for models behind an API |
| [0006](adr/0006-no-workbench.md) | accepted | Add a toolbar and a menu instead of a workbench |

The plan, decisions and evidence of each piece of work are in `odd/tasks/`.

## Security

- [Security](security.md): the guide for users, with the known limits.
- [Authentication and authorization](security/auth.md): who proves what to whom, and who may do what.
- [Data classification](security/data-classification.md): which data exists, where it lives and where it goes.
- [Threat model](security/threat-model.md): trust boundaries, mitigations and gaps.

## Operations

- [Local setup](operations/local-setup.md): from a clone to passing tests.
- [Configuration](operations/config.md): preferences, environment variables and options.
- [Error catalog](operations/errors.md): codes, causes and what to do.
- [Deploy and rollback](operations/deploy-and-rollback.md): draft, waiting for decisions.
- Runbooks: [the bridge cannot be reached](operations/runbooks/bridge-unreachable.md), [the agent does not start](operations/runbooks/agent-does-not-start.md).

## Past evaluations

[Phase 0](phase0-eval.md) and [phase 2](phase2-eval.md): agents building reference parts over MCP. They describe the project as it was then.

## Keeping this current

Each document lists the code it describes (`sources`) and the commit it was last checked at (`verified`). Run `/skill:architecture-docs check` to see what changed since, and `/skill:architecture-docs update` to bring it up to date. The tool catalog is generated: run `tools/freecadcmd-locked tools/dump_tools.py` after adding or changing a tool.
