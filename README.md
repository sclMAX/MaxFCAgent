# MaxFCAgent

![MaxFCAgent: design by chatting, in real parametric CAD](https://raw.githubusercontent.com/sclMAX/MaxFCAgent/main/docs/images/banner.png)

[![CI](https://github.com/sclMAX/MaxFCAgent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sclMAX/MaxFCAgent/actions/workflows/ci.yml)
[![FreeCAD](https://img.shields.io/badge/FreeCAD-%E2%89%A5%2026.3-blue)](https://www.freecad.org)
[![Status: stable on Linux](https://img.shields.io/badge/status-stable%20on%20Linux-brightgreen)](#status)
[![License: LGPL-3.0](https://img.shields.io/badge/license-LGPL--3.0-green)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-support-ff5e5b?logo=kofi&logoColor=white)](https://ko-fi.com/sclmax)
[![Cafecito](https://img.shields.io/badge/Cafecito-invitame%20uno-00b5e2)](https://cafecito.app/sclmax)

**Say what you need, and watch it get built.** MaxFCAgent puts an AI agent in a panel inside FreeCAD. It builds with the same sketches, pads, holes and fillets you would use, so what you get is an editable model, not a frozen mesh.

![A real session: the agent builds a bearing housing from one message](https://raw.githubusercontent.com/sclMAX/MaxFCAgent/main/docs/images/demo.gif)

*A real session with Claude, sped up. One message, one parametric body.*

## What you can ask for

- **Parts**: "a flanged housing for a 62 mm bearing, six bolts, with ribs". Sketches, features and patterns, driven by a VarSet or a spreadsheet.
- **Changes**: select a face and say "make this 5 mm thicker". Your selection goes with the message.
- **Checks**: "will it hold 40 kN?". It sets up the FEM analysis, solves it and tells you where it is weakest.
- **Drawings**: "an A3 drawing with a section and the main dimensions".
- **The rest of the job**: assemblies and joints, CAM operations and G-code, BIM, meshes, materials, measuring, STEP and other exports.

Behind it are more than 380 typed tools. The agent calls them one by one; none of them runs code the model writes.

![The housing under 40 kN, solved from the chat and coloured by deflection](https://raw.githubusercontent.com/sclMAX/MaxFCAgent/main/docs/images/fem.png)

![The technical drawing of the same part, made from the chat](https://raw.githubusercontent.com/sclMAX/MaxFCAgent/main/docs/images/drawing.png)

## Why it feels safe to use

- **Undo a whole request** with one click, however many steps it took.
- **Only your folders, and only if you say so**: the tools read and write in the document's folder, the chat's folder and the ones you allow, and FreeCAD asks before the first use of each. A folder can be read-only.
- **A sandbox on Linux**: the agent's process can write only in those folders and its own settings.
- **Nothing starts by itself**: no agent and no server runs until you click **Connect** or start the bridge.
- **You know what is sent**: before the first connection to each service, the chat names it, lists the data it gets and asks.
- **Your keys in the system keyring**, not in a file.

What is protected, and what is not, is in [Security](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/security.md).

## Pick your agent

| | |
| --- | --- |
| **Claude, Codex, Gemini, Antigravity** | With the sign-in you already have. The ones missing can be installed from the settings. |
| **Any other ACP agent** | Add it with a name and its command. |
| **A model behind an API key** | DeepSeek, OpenRouter, Ollama on your computer, or any OpenAI-compatible server. |

![The settings: agents, their state and their web switch](https://raw.githubusercontent.com/sclMAX/MaxFCAgent/main/docs/images/settings-agents.png)

## Get started

1. In FreeCAD 26.3 or later, open **Edit > Preferences > Addon Manager** and add the custom repository `https://github.com/sclMAX/MaxFCAgent` with the branch `release`.
2. Install **MaxFCAgent** from **Tools > Addon manager** and restart FreeCAD.
3. Click the chat button in the toolbar, or choose **Tools > MaxFCAgent > Agent chat**, pick your agent and click **Connect**. If none is found, **Add…** installs one.

Save your document first, so the agent works in its folder. Then try:

> Make a 100 x 60 x 8 mounting plate with four 6 mm holes, 10 mm from the edges, and rounded corners.

More in [the chat's guide](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/chat.md): attachments, screenshots you can draw on, permissions, models and undo. The panel speaks English, Spanish and Portuguese.

## Your data and your account

The agents and models are third-party services. Your messages, your selection, what the tools read of your model and what you attach go to the provider you choose, under its terms. Check that they, and your account, allow this use: you are responsible for it and for its costs. MaxFCAgent is an independent project, not affiliated with those providers or with FreeCAD.

## Use it from outside FreeCAD

The same tools are an MCP server for the agent you already run in a terminal. Choose **Tools > MaxFCAgent > Start agent bridge**, then, for example:

```sh
claude mcp add maxfcagent -- python3 <repo>/mcp/maxfcagent_mcp.py
```

It needs Python 3.10 or later. It can also start its own FreeCAD without a window: see [Development](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/development.md).

## Status

Stable on **Linux**, where it is developed and tested with FreeCAD 26.3. **Experimental on Windows and macOS**: it has not been tried on real machines, and there is no sandbox there. An agent can misunderstand you: check dimensions, and check any FEM result, before you make a part.

Found a problem or have an idea? [Open an issue](https://github.com/sclMAX/MaxFCAgent/issues) with your FreeCAD version, your system and the agent you used.

## Documentation

- [The chat](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/chat.md) and [notes on objects and faces](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/notes.md)
- [Security](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/security.md)
- [Changes in each version](https://github.com/sclMAX/MaxFCAgent/blob/main/CHANGELOG.md)
- [Development, tests and CI](https://github.com/sclMAX/MaxFCAgent/blob/main/docs/development.md)

## Support the project

If MaxFCAgent saves you time, you can buy me a coffee on [Ko-fi](https://ko-fi.com/sclmax) or, from Argentina, on [Cafecito](https://cafecito.app/sclmax).

## License

[LGPL-3.0-only](LICENSE).
