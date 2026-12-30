---
title: Chat inside FreeCAD
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/**
  - freecad/maxfcagent/acp/**
  - freecad/maxfcagent/turns.py
  - freecad/maxfcagent/translations/**
verified: 6479ff1
status: current
---

# Chat inside FreeCAD

The MaxFCAgent chat is a dock inside the FreeCAD GUI. It starts an external agent over the Agent Client Protocol (ACP) and the agent drives this FreeCAD through the MaxFCAgent tools. By default the agent is Claude, through `claude-agent-acp`. MaxFCAgent also has an agent of its own, for any model behind an OpenAI-compatible API: see [Use a model through an API key](#use-a-model-through-an-api-key).

## Prerequisites

- FreeCAD 26.3 or later, with the MaxFCAgent addon installed (or `python3 tools/freecad-dev.py`, see the README).
- An ACP agent, or a provider with an API key, which needs nothing installed (see [Use a model through an API key](#use-a-model-through-an-api-key)). The panel can install Claude, Codex, Gemini and Antigravity for you (see [Install an agent](#install-an-agent)), or you install one yourself, for example `npm install -g @agentclientprotocol/claude-agent-acp`.
- The agent signed in to its service. The chat has no sign-in window: run the agent's own program in a terminal and sign in there first.
- Host `python3` >= 3.10 on `PATH`, **only as a fallback**. The chat gives the agent the MaxFCAgent MCP tools. For agents that advertise MCP over HTTP (ACP `mcpCapabilities.http`; Claude, Codex and Antigravity do), MaxFCAgent serves them from inside FreeCAD on 127.0.0.1, an ephemeral port, with a secret made for that session, and no host Python is needed. Otherwise, or if that server cannot start, the chat registers the stdio MCP server (`mcp/maxfcagent_mcp.py`), which runs on the host `python3`, not on FreeCAD's interpreter; an info line in the chat says so: "The MCP server over HTTP could not start (...); using the stdio MCP server, which needs python3."

## Open the chat

- Click the **Agent chat** button of the MaxFCAgent toolbar, or choose **Tools > MaxFCAgent > Agent chat**. Both are in every workbench: MaxFCAgent has none of its own.
- **Tools > MaxFCAgent** also has **Start agent bridge**, **Stop agent bridge**, **Add note** and **Settings…**, which opens the chat's settings without opening the chat.
- Hide the toolbar as any other, with **View > Toolbars > MaxFCAgent**. It stays hidden.
- Versions before 0.3.0 wrote a toolbar in your FreeCAD settings. The new one takes its place at the first start, hidden if you had hidden or deleted the old one. If you had changed the buttons of the old one, it stays as it is, and the new one is not added while the old one has **Agent chat**. If it does not have it and is still named MaxFCAgent, the button shows in it.

Opening the chat starts nothing: it shows the agent you used last, or **Pick an agent** the first time, and a **Connect** button (see [Connect](#connect)). Connecting starts the agent bridge if it is not running, then the agent and a session. The session's working directory is the folder of the active document if it was saved. Otherwise each session (and each **New chat**) gets a new folder `~/MaxFCAgent/<date-time>`, for example `~/MaxFCAgent/2026-12-20_09-05-07` (local time; `-2`, `-3`... when that name is taken); what the agent exports ends up there. What the agent's own tools may do there depends on the provider and on the sandbox, which is on by default on Linux; see [Security](security.md#the-agents-own-tools).

The agent process gets only an allowlisted environment: `PATH`, `HOME`, `LANG`, `LANGUAGE`, `LC_*`, `XDG_*`, `TERM`, the proxies (`http_proxy`, `https_proxy`, `no_proxy`, `all_proxy`, lower and upper case) and the variables of its provider: `ANTHROPIC_*` and `CLAUDE_*` for Claude, `OPENAI_*` and `CODEX_*` for Codex, `GEMINI_*` and `GOOGLE_*` for Gemini, `GOOGLE_*` and `ANTIGRAVITY_*` for Antigravity, and all of them for a custom command. On Windows the system's own variables pass too (`SYSTEMROOT`, `WINDIR`, `SYSTEMDRIVE`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP`, `COMSPEC`, `PATHEXT`, `PROGRAMDATA`, `PROGRAMFILES*`), and names match without regard to case. Everything else (other tokens, FreeCAD's `PYTHONHOME`, `LD_LIBRARY_PATH`...) does not pass. See [Security](security.md) for what each agent may do.

Each session starts by telling the agent that it runs inside your open FreeCAD session, in this dock, and that it must use only the `maxfcagent` MCP tools to inspect or change your model. With no document open, it asks you before creating one. This matters because an agent may load your own configuration too: another CAD MCP server there would otherwise build the part outside FreeCAD. (Claude in the chat no longer loads your Claude settings files; see [Security](security.md#the-agents-own-tools).) The text goes as the session's system prompt when the agent supports it (ACP `sessionCapabilities.systemPrompt`; `claude-agent-acp` does), and otherwise before your first message.

Closing the dock or quitting FreeCAD stops the agent.

## Connect

No agent runs, and nothing leaves your computer, until you click **Connect** or send a message.

- No agent is picked for you, unless you set the `AgentCommand` preference. Until you pick one, **Connect** opens the list, and so does sending a message.
- Picking another agent in the selector connects nothing, and the chat you have goes on. **Connect** then asks before ending it.
- The first time you connect to a service, the chat names it, lists every kind of data it gets, and asks whether to connect. It asks once for each service: again for another API server or for another command of a custom agent, and again when a new version of MaxFCAgent sends something else. A model server on this computer is not asked for. The answers are the JSON string `Consents` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`; empty it to be asked again.
- A message you send before connecting waits in the box, connects, and goes once the session is ready. If you say no or the agent does not start, it stays in the box.
- The model and the effort are chosen after connecting, since the agent gives their list.
- An agent you install, add or add back is shown in the selector, ready to connect.

## Choose the agent

The top bar's first selector picks the provider. It offers the providers whose command is found on this machine, an agent on `PATH` first, then one MaxFCAgent installed:

- **Claude**: `claude-agent-acp` on `PATH`, else the installed Claude, else `npx -y @agentclientprotocol/claude-agent-acp@0.100.0` (a pinned version);
- **Codex**: `codex-acp` on `PATH`, else the installed Codex. It starts in its `read-only` mode, and the chat refuses to switch it to another mode;
- **Gemini**: the installed Gemini;
- **Antigravity**: `agy acp` (Antigravity's CLI, `agy`, on `PATH`), else the installed Antigravity;
- **The agents you add** in the settings with **Add agent…** (see [Add or remove an agent](#add-or-remove-an-agent));
- **Custom**: the string preference `AgentCommand` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, offered only when it is set. The string is split like a shell command line (`shlex`); its first word must be a program on `PATH` or a path to one. You can set it in FreeCAD's Python console:

```python
App.ParamGet("User parameter:BaseApp/Preferences/Mod/MaxFCAgent").SetString("AgentCommand", "claude-agent-acp")
```

  It is listed in the settings too; once you edit it there, it is kept with the agents you added and `AgentCommand` is emptied. A custom command, this one or one you add, keeps its agent's own tools, so it starts with the notice "Custom command: its own tools are not limited, only the sandbox limits it." (with the sandbox off: "Custom command: its own tools are not limited, and the sandbox is off.").

After them come, by name, the providers you added with an API key. When a name is used twice, the server tells them apart, for example "DeepSeek (api.deepseek.com)". One provider alone, of any kind, is enough for the chat to start.

The last entry is always **Add…**. It opens the chat's settings, as the **⚙** button at the right of the selectors and **Tools > MaxFCAgent > Settings…** do, and leaves the provider in use as it was. With no provider found, **Add…** is the only entry.

The settings have three tabs, picked in the bar at the left:

- **Agents** lists Claude, Codex, Gemini and Antigravity with where each one comes from: "Installed by MaxFCAgent, version …", "Runs through npx: …" (Claude's pinned package), "On PATH: …" with the program's path, or "Not installed" with an **Install…** button. The mark **Ready** shows the agents the chat can run. The ones not installed come last. **Add agent…** adds one of your own (see [Add or remove an agent](#add-or-remove-an-agent)). An agent MaxFCAgent installed has **Update…** and **Uninstall** buttons, also when the chat uses the one on `PATH` instead; if it runs through npx and npx is missing, it says "Installed by MaxFCAgent, version …; needs npx (Node.js) on PATH". See [Update or uninstall an agent](#update-or-uninstall-an-agent). The **Web** switches turn an agent's web off (see [Switch the web of an agent off](#switch-the-web-of-an-agent-off)).
- **API** lists the providers with an API key, each with its name, its server, its default model ("+2" after it means two more) and the **Edit…** and **Remove** buttons, and adds one with **Add provider…**. See [Use a model through an API key](#use-a-model-through-an-api-key).
- **Folders** is the same page as **Edit > Preferences > MaxFCAgent**: the folders the tools may use, each with a **Read only** switch (when it is on, the folder's files can be read but not written, also when it holds the open document), and the sandbox switch (see [Security](security.md#folders-the-tools-may-use)). **OK** saves it, and the **Web** switches of the Agents tab; **Cancel** saves nothing. What you install, update or uninstall in the Agents tab, and what you change in the API tab, is done either way.

The provider you connect to is remembered: the next time the chat opens with it. It is saved as the `Provider` string in the same preference group; without a saved choice the chat uses **Custom** when it is set, else the first provider found.

The **model** and **effort** selectors show what the running agent offers (ACP session config options: the option with category `model`, and the one with category `thought_level`). A selector is hidden when the agent offers no such option. A pick is sent to the agent at once (`session/set_config_option`) and is applied again after **New chat** while the agent still offers it. The model and effort picks are also saved per provider (the JSON string `ConfigPicks` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`) once the agent's answer shows them applied, so the next session, also after restarting FreeCAD, starts with them when the agent offers them: the model first, then, once the agent has answered it, the effort, checked against the levels that model offers. The header above the agent's replies shows the provider and the model, for example "Claude · Opus".

Claude, Codex and Antigravity are tested end to end over HTTP MCP; for Gemini only the install dialog is tested. The chat speaks ACP protocol version 1 only: if the agent answers with another version, the chat stops it and says so.

### Switch the web of an agent off

Claude, Codex and Gemini have web tools of their own, on by default. To switch them off, turn off the agent's **Web** switch in the **Agents** tab of the settings (**⚙**) and click **OK**. It applies from the next **New chat**, which then says "Web search is off for this agent." The choice is kept for each agent, also when you uninstall it: the bools `WebClaude`, `WebCodex` and `WebGemini` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`.

The switch covers the agent's own search and page tools, and nothing else: it does not cut the network. See [Security](security.md#the-web-of-an-agent) for what stays possible.

- **Codex**: the apps connected to your ChatGPT account are off in the chat, also with the web on. If your environment has a `CODEX_CONFIG`, its other settings are kept. If it is not a JSON object, the agent starts without it and the chat says "The environment variable CODEX_CONFIG is not a JSON object, so this agent starts without what it holds."
- **Gemini**: if this computer has Gemini policies of its own (for example `.toml` files in `/etc/gemini-cli/policies`), Gemini ignores MaxFCAgent's. The chat starts anyway and says "The web could not be switched off for this agent, so it may still search and read pages: ..." with the reason.
- **Antigravity and a custom command** have no such switch, also when the custom command runs Claude, Codex or Gemini.
- **MaxFCAgent's own agent** has no web search at all.

### Terms of your provider

Agents and models are third-party services. Before using one here, check that the terms of its provider and of your account allow it. You are responsible for that use, its costs and any limit or suspension of your account; MaxFCAgent accepts no liability for them. The **Agents** and **API** tabs of the settings say so too.

## Install an agent

Open the settings with **Add…** in the provider selector or with **⚙**, and click **Install…** next to the agent in the **Agents** tab. This opens the **Install <Agent>** dialog. It reads the official ACP registry (https://agentclientprotocol.com, `https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json`) and shows what Install will do. Nothing is downloaded until you click **Install**; **Cancel**, before or during the install, leaves nothing installed.

- **A binary build** (Claude on macOS and Linux, Antigravity), preferred when the registry has one with a sha256 for your platform. The dialog shows the agent and version, the download URL, its size, the SHA-256, and where it goes: `<FreeCAD user data dir>/MaxFCAgent/agents/<id>/<version>`. The download is checked against the sha256 before anything is unpacked, and MaxFCAgent never runs what it downloads during the install.
- **An npx package** (Codex, Gemini, and Claude where no binary fits). The dialog shows the npm package and its pinned version, the package's size when npm gives it (the package only, not its dependencies) and the Node.js version found. Install saves only the pinned command; npx downloads the package when the agent first starts. These agents need Node.js with `npx` and `node` on `PATH`, at least the version the package's npm `engines` field asks for. MaxFCAgent never installs Node.js: without it, or with one too old, the dialog says so and how to get it (nodejs.org, or your system's packages), then restart FreeCAD.

After a successful install the dialog selects the agent. An agent already on `PATH` is used before an installed one. The agent handles its own sign-in the first time you use it.

### Add or remove an agent

**Add agent…**, in the **Agents** tab of the settings, adds any other program that speaks [ACP](https://agentclientprotocol.com) over its standard input and output. Give it a name and its command with its arguments, for example `my-agent --acp`; the program must be on `PATH` or be written with its full path. You can add several. Each one has a card with **Edit…** and **Remove**, and is offered in the provider selector while its program is found.

MaxFCAgent cannot limit the own tools of an agent you add: only the sandbox limits where it can write (see [Security](security.md)). Add only programs you trust.

**Remove** is also on the cards of Claude, Codex, Gemini and Antigravity when MaxFCAgent did not install them. It takes the agent out of the chat and leaves its program installed; the card goes to the end of the list, where **Add back** offers it again. Removing the agent in use ends the current chat.

The agents you add are the JSON string `CustomAgents`, and the ones taken out are `HiddenAgents`, in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`.

### Update or uninstall an agent

Both are in the **Agents** tab, only for an agent MaxFCAgent installed; one on `PATH` is yours to update.

- **Update…** opens the **Update <Agent>** dialog, which reads the ACP registry then; MaxFCAgent never looks for updates on its own. If the registry's version is not newer, the dialog says, for example, "Gemini 0.73.0 is up to date." Otherwise it shows the same details as an install, plus the installed version, and nothing is downloaded until you click **Update**. Then, if that agent is the one in use, a new chat starts with it; a chat with another agent goes on. The older versions MaxFCAgent installed are removed. Versions are compared by their first three numbers, so a pre-release and its final release (`1.0.0-beta` and `1.0.0`) count as the same version.
- **Uninstall** asks first. It removes the agent's folder, `<FreeCAD user data dir>/MaxFCAgent/agents/<id>`, with every version in it. It keeps the agent's own settings and sign-in (for example `~/.claude`), the packages npx downloaded to npm's cache, and an agent on `PATH`. If the agent is the one in use, its chat ends before the removal and the next provider found is shown, ready to connect; with none, the chat says so and the selector offers only **Add…**. A chat with another agent goes on. If the folder cannot be removed, a message says why; MaxFCAgent never deletes through a symbolic link.

## Use a model through an API key

MaxFCAgent's own agent works with any model behind an OpenAI-compatible API (Chat Completions, with streaming and tool calls). It runs inside FreeCAD: there is nothing to install, and it needs neither the bridge nor `python3`. The model has to support tool calls to do anything in FreeCAD.

### Add a provider

1. Open the settings with **⚙** or **Add…**, and click **Add provider…** in the **API** tab.
2. Pick a **Preset**. It fills in the name and the address, and the dialog says whether a key is needed:

   | Preset | Address | Key |
   |---|---|---|
   | DeepSeek | `https://api.deepseek.com` | yes |
   | NaN | `https://api.nan.builders/v1` | yes |
   | OpenCode Go | `https://opencode.ai/inference/go/openai/v1` | yes |
   | OpenRouter | `https://openrouter.ai/api/v1` | yes |
   | Ollama | `http://localhost:11434/v1` | no |
   | Other | the one your provider gives, up to and without `/chat/completions` | yes, unless the server is on this computer |

   The address must start with `https://`; `http://` is only for a server on this computer (`localhost`, `127.0.0.1` or `::1`).
3. Paste the **API key**. The field hides it, and a saved key is never shown again. It is kept in the system keyring, which may ask you to unlock it (see [Security](security.md#api-keys)).
4. Enter the **Models**, one name per line. The first is the default and the others are offered in the chat's model selector. Or click **Fetch list**, which asks the provider, and check the ones to use; the field above the list filters it. It uses the key you typed or, without one, the saved key, so it reads the keyring too, which may ask you to unlock it.
5. Check **This model accepts images** only if it does. Then you can attach images to your messages, and the agent can look at the 3D view with the `screenshot` tool. It is off by default, and applies to every model of this provider.
6. Click **Add**. The provider appears in the chat's first selector. The current chat goes on; a chat with the new provider starts by itself only when no agent is running.

**Edit…** changes any of this. Leave the key empty to keep the saved one. If the address changes to another server, the key has to be entered again, since the saved one is never sent there. When the chat is using the provider, the changes apply from the next **New chat**.

**Remove** asks first. It removes the provider, its key and its saved model pick. If it is the one in use, its chat ends and the next provider found is shown, ready to connect. If the keyring fails to remove the key, the provider is removed anyway, a message says so, and MaxFCAgent does not try again: remove it with your keyring's own program (see [Security](security.md#api-keys)). If you quit FreeCAD before the keyring answers, MaxFCAgent tries again when you open the chat or its settings after the next start, and says so if that fails.

The providers are the JSON string `ApiProviders` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, without their keys. If you edit it by hand, an entry that is not valid is not offered and stays there as you wrote it. A name is cut at 60 characters; an address over 500 characters or a model name over 200 is not valid. The settings and the selector show the first 39 characters of a longer name. If the whole text is not a JSON list, a copy of it is kept in the string `ApiProvidersDamaged` before the next change replaces it; an earlier copy is not replaced.

### What this agent can do

- It uses MaxFCAgent's tools, all of them except `screenshot` when images are off. It has no shell, no files of its own and no web search.
- It works without permission prompts of its own; FreeCAD still asks before a tool uses a folder (see [Permissions](#permissions)). **↶ undo** undoes a turn as with the other agents, and the tools write only in the [allowed folders](security.md#folders-the-tools-may-use).
- It takes the chat's [attachments](#attachments): PNG and JPEG images when **This model accepts images** is checked for the provider, and PDFs only with OpenRouter (`openrouter.ai`) and OpenAI (`api.openai.com`), whose documentation says how to send them. Anything else is refused before it is attached, with a message that says what to do. MaxFCAgent sends the PDF whole and does not read or convert it.
- It has no effort selector.

### Its limits

- **Rounds**: after 50 rounds of tool calls in one turn it stops and says so; send a message to let it go on.
- **Long conversations**: the whole conversation goes with each request. When it no longer fits the model, the server refuses it and the chat suggests a new one. A tool result over 50,000 characters is cut, and the model is told.
- **A busy server** (errors 429, 500, 502 and 503), or one that refuses the connection, is asked again twice, after 1 and 3 seconds or the time it asks for. If it asks for more than 30 seconds, its error is shown at once. A server that sends nothing for 300 seconds is given up.
- **Key**: it is read from the keyring at the first message. Without one, the chat says "There is no API key for <name>. Enter it in the chat's settings (⚙), on the API tab." A chat asks the keyring once, and remembers that it has no key until you save the provider again in the settings or start a **New chat**. If the keyring fails or stays locked (for example, you closed its unlock prompt), your next message asks it again. A server on this computer simply gets no key in both cases, and the keyring is not asked again. If you moved the provider to another server before the chat's first message, the chat says "<name> was edited and now uses another server. Start a New chat to use it." After the server refuses a key (error 401) it is read again with the next message.
- **Images and PDFs** that the server refuses, or that the model picked next may not take, are left out of the conversation: all of them, since servers rarely say which one it was. After a refusal the chat says so; send a message to go on, and attach again what you still need.
- **The cost of attachments**: they stay in the conversation, so they go again with each request, each round of tool calls included. For a model that does not read PDFs by itself, OpenRouter reads the PDF first and by default charges for each page ([its prices](https://openrouter.ai/docs/guides/overview/multimodal/pdfs)); MaxFCAgent sends its reading back, so that it is not read again in the same chat. Start a **New chat** when you no longer need a large one.
- **Proxy**: the system's `http://` proxy is used. A SOCKS proxy, or an `https://` one with a password, is refused.

## Use the chat

The panel has three parts:

- **Top bar**: the provider, model and effort selectors and the **⚙** settings button. Below them, a dot with the agent's state (green: ready; yellow: starting or working; gray: not connected; its tooltip says it), the active document and the session's folder (for example "Placa.FCStd · ~/Documentos/placas"; the tooltip has the full path), **Add folder…** (the folder with a +, and how many folders this chat may use besides its own; when there is one, it lists them all, those of the settings and those given to this chat, a click opens one in your file manager, its ✕ takes it away (one of the settings for every chat, after asking), and **Add folder…** is the last entry) and **New chat**. A name that does not fit is cut.
- **Conversation**: your messages and the agent's replies as bubbles. Replies are Markdown (bold, lists, tables, code). The agent's tool calls in a row fold into one line such as "⚙ 5 steps ✓", or "⚙ 44 steps 38 ✓ 6 ✗" when some failed; click it (or press Space or Enter on it) to see each step, with the FreeCAD command it ran (for example `partdesign.pad`). While a turn runs, "working… 12 s · Esc stops" shows how long it has taken. Info lines and errors (in the error color) appear in between. If the agent exits, the last lines it wrote to stderr are shown.
- **Composer**: the command bar (Screenshot, Mark up, Attach file, Add note) with the selection chip, then the message box with the pending attachments and one round button that sends, or stops while a turn runs, then a hint line.

Keys and actions:

- **Enter** sends what you typed; **Shift+Enter** starts a new line. Sending is possible while no turn runs; without a connection it connects first.
- **Esc**, anywhere in the dock, or the round button while a turn runs, asks the agent to cancel the turn (`session/cancel`).
- **Connect** starts the agent shown in the selector, and **Disconnect** (the crossed-out plug) stops it and keeps the conversation on screen. See [Connect](#connect).
- **New chat** stops the current agent and starts a fresh agent and session.
- **Add folder…**, enabled while a session is up, picks a folder that MaxFCAgent's tools may read and write until this chat ends (**New chat**, another provider, closing the panel or the agent's exit). It works at once, keeps the conversation and is not saved: to give a folder for good, use the **Folders** tab of the settings. The chat says "For this chat, MaxFCAgent's tools may also read and write in <folder>. It ends with the chat.", or why the folder was not given: a read-only folder holds it, or the tools may already write there. For Gemini, Antigravity and a custom command in the sandbox it adds "The agent's own tools get no new access: the running sandbox stays as it started." FreeCAD does not ask again before a tool uses it (see [Permissions](#permissions)). Your next message tells the agent which folders you gave. The tooltip of the line with the document and the folder lists them. See [Security](security.md#folders-the-tools-may-use).
- **↶ undo**, under the last reply, undoes the last finished turn (see below).
- **Add note** runs the MaxFCAgent **Add note** command on the current selection.

The panel takes its colors from FreeCAD's theme and repaints when you switch themes (Preferences > General > Theme), without a restart.

### Selection

Every message carries the current FreeCAD selection as context: each selected object's document, name and label, plus any selected subelements (faces, edges, vertices). So "make this face 5 mm thicker" works on the face you selected. Nothing is attached when nothing is selected. The selection chip in the command bar shows what the next message carries, for example "Selection: Pad001 · Face6" (and "+2" for two more objects); it follows the selection as you change it, and your message bubble keeps the selection it was sent with.

### Permissions

MaxFCAgent's own agent asks for none. When another agent asks permission for a tool call, the conversation shows a card, "<agent> asks permission", with the tool call's title and one button for each option the agent offers (for example allow once, always allow, reject). Only your click answers the request; nothing is approved for you. Stopping the turn (Esc or the round button) answers every pending request as cancelled. A request still pending when the turn ends is answered as cancelled too, and a request that arrives while no turn is running is cancelled at once, with a note in the chat. If the agent withdraws a request, its card disappears. The title is shown as plain text, exactly as the agent sent it.

FreeCAD itself asks, whatever the agent, the first time one of MaxFCAgent's tools reads or writes in a folder: allow it once, allow the folder for this chat, or do not allow it. The folder permission ends with the chat, or when the agent bridge stops. With no answer 50 seconds after the tool call began it is not allowed, and the agent is told that nobody answered. See [Security](security.md#folders-the-tools-may-use).

## Attachments

The command bar attaches images and files to your next message. Its attach commands are enabled once the agent's session is ready, because the agent says then which content it accepts (`promptCapabilities` in ACP).

- **Screenshot** attaches the active tab exactly as you see it as a PNG named `Screenshot`: the 3D view (no refit, no camera change), or a TechDraw page's visible area at its current zoom.
- **Mark up** lets you draw on a capture of the view first (see below).
- **Attach file** opens a file dialog; you can pick several PDF, PNG or JPEG files (`.pdf`, `.png`, `.jpg`, `.jpeg`).
- **Paste** (Ctrl+V in the message box) attaches a copied image as `pasted-1.png`, `pasted-2.png`, ..., or copied PDF, PNG and JPEG files.
- **Drop** PDF, PNG or JPEG files anywhere on the panel; while you drag them over it, the composer shows where they go.

| Kind | Size limit | Sent as | Agent must advertise |
|---|---|---|---|
| PNG or JPEG image (screenshot, markup or file) | 3.75 MB | an ACP `image` block | `promptCapabilities.image` |
| PDF | 20 MB | an embedded `resource` block (`application/pdf`) | `promptCapabilities.embeddedContext` |

(1 MB is 1024 × 1024 bytes. The image limit keeps the base64 data under Claude's 5 MB per image.)

An attachment is refused, with the reason in the chat ("Cannot attach ..."), when the agent did not advertise the capability it needs, when it is over its size limit, when an image file is not really a PNG or JPEG, or when the file cannot be read. Claude through `claude-agent-acp` advertises both capabilities. MaxFCAgent's own agent sends an image as an `image_url` part and a PDF as a `file` part of the Chat Completions message; see [what it takes](#what-this-agent-can-do).

Pending attachments show in the message box: images as thumbnails, PDFs as named chips with their size. Each has an ✕ that removes it. Click a thumbnail to open that image in **Mark up**: **Attach** there puts the marked image in its place. They go with your next message, which shows them as small thumbnails and chips, and the box is then cleared; if the message could not be written to the agent, they stay for the next try. If an agent that does not accept a pending attachment is running when you send (for example after **New chat** with another provider), nothing is sent and the chat names the attachments to remove.

### Screenshot

The capture needs an open document with its 3D view or a TechDraw page active. If there is none, the chat says "Cannot capture the view: ..." and attaches nothing. The first screenshot of a page that was never opened opens its tab behind the one you are on.

### Mark up

**Mark up** captures the view as **Screenshot** does and opens it in the **Mark up the 3D view** window:

The toolbar at the top is a row of icon buttons; hover one to see its name and what it does. It picks a tool, a color and a width:

- **Select** (the pointer): click a stroke, an arrow or a text to select it (it shows a dashed outline), then drag it to move it. A click picks the topmost mark under the pointer: a stroke or an arrow within half its width plus 4 pixels of its line, a text inside its box (estimated from its size: as high as its size, 0.6 of its size wide per character). Selecting a mark checks its color and width in the toolbar; a click on a color or a width then changes the mark (for a text, the width sets its size), and stays the color or width of your next marks. **Delete** or **Backspace** (not while you type a text), or **Delete selection** (the eraser, enabled only while a mark is selected), deletes the selected mark. A click on empty space, a delete, **Undo**, **Clear** or another tool ends the selection; a color or width change keeps it. A moved mark keeps its color and width and stays inside the capture (or the crop); crops cannot be selected;
- **Pen**: drag with the left mouse button to draw freehand strokes (circles, crosses); a click is a dot;
- **Arrow**: drag from the tail to the point; the arrow shows while you drag and its head is at the point where you release; a click without a drag makes no arrow;
- **Text**: click where the text goes and type; **Enter** writes it (a click elsewhere too), **Esc** cancels it; the text's top-left corner is where you clicked;
- **Crop**: drag a rectangle; the window then shows only that part, you keep marking on it, and only that part is attached;
- the four colors (red, yellow, green, blue) and the three widths (thin, medium, thick) apply to the next stroke, arrow or text, and to the selected mark if there is one; a text's size follows the width. Red and medium are the default;
- **Undo** (the curved arrow) removes the last stroke, arrow, text or crop, in the order you made them (undoing a crop shows the whole capture again); undoing a move puts the mark back where it was, undoing a delete puts the mark back in its place (over and under the same marks), and undoing a color or width change of a mark restores its previous one (choosing the color or width a mark already has is no step); **Clear all** (the bin) removes them all, crop included;
- **Attach** adds the marked image to the pending list as `markup-1.png`, `markup-2.png`, ...: the crop, or the whole capture, at the capture's full resolution;
- **Cancel**, or closing the window, attaches nothing.

Marks stay inside the capture, or inside the crop once you have cropped. **Undo** and **Clear all** stay disabled until you mark or crop, and stay enabled while there is a step to undo. **Attach** is enabled only while a stroke, an arrow or a text is shown, or the capture is cropped (after you delete every mark it is disabled again): an unmarked capture is not a markup, use **Screenshot** for that. A capture that is only cropped can be attached.

## Undo a turn

A turn is everything the agent did for one message. Each tool call is still its own undo step, so Ctrl+Z still undoes one call at a time. The **↶ undo** link under the last reply undoes, together, every undo step the last finished turn left, in every document it touched, however many there are. The transcript then lists how many steps it undid in each document.

FreeCAD keeps only the last 20 undo steps of a document by default (Preferences > General > Document, "Maximum Undo/Redo steps"). While a turn runs, MaxFCAgent raises that limit in each document the turn changes by the turn's steps, so a long turn is undone whole, and your own earlier steps are kept too when the stack is within your limit at the start of the turn. When the turn ends, the limit goes back to your setting; the preference itself is never changed.

It refuses, changes nothing and says why when:

- you edited a document by hand during the turn;
- a document changed after the turn (your edit, an undo or redo, or another tool call);
- the turn undid steps you had made before it;
- a document the turn touched was closed;
- the turn left more steps than FreeCAD kept. This happens only where MaxFCAgent cannot raise FreeCAD's undo limit (it reaches it through the FreeCAD library's exported symbols).

When it refuses, undo step by step with Ctrl+Z instead.

## Language

The chat and the MaxFCAgent commands follow FreeCAD's language (Preferences > General > Language):

- Spanish for Spanish and Spanish (Argentina);
- Portuguese for Portuguese and Portuguese (Brazilian);
- English for any other language.

Restart FreeCAD after changing the language. A chat that is already open keeps its language until FreeCAD
restarts.

The agent answers in the language you write to it, whatever FreeCAD's language is.

Some text stays in English in every language:

- what MaxFCAgent sends to the agent;
- the tools' messages, which the agent reads;
- error details from the agent process and its protocol;
- the reasons why a turn cannot be undone;
- the names of FreeCAD's undo steps.

The translations are in `freecad/maxfcagent/translations`:

- `MaxFCAgent_es.ts` and `MaxFCAgent_pt.ts` are the sources.
- The `.qm` files beside them are compiled, one for each FreeCAD locale.

To update them after you change a UI string:

1. Run `tools/update-translations.sh` (it needs `lupdate6` and `lrelease6` from Qt 6). It adds the new strings
   to each `.ts` and compiles the `.qm` files.
2. Translate the new strings, in Qt Linguist (`linguist6`) or by hand. Remove `type="unfinished"` from each one
   you translate.
3. Run `tools/update-translations.sh compile` to compile them again.
4. Commit the `.ts` and `.qm` files.

The host test `tests/host/test_translations.py` fails in three cases:

- a marked string has no finished translation;
- a translation drops or adds a `%s` or `%d`;
- a locale's `.qm` file is missing.

The FreeCAD test `tests/freecad/test_translations.py` loads each `.qm` file and fails when a message translates
differently from its `.ts`, for example after a `.ts` edit that was not compiled.
