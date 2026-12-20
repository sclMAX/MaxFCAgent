# Security

## Folders the tools may use

MaxFCAgent's tools read and write files only inside these folders:

- the folder of the active FreeCAD document, once it is saved;
- the chat session folder;
- the folders you list in **Edit > Preferences > MaxFCAgent** (**Add…** picks a folder, **Remove** takes it off the list).

Any other path is refused with an error naming the allowed folders, and nothing is read or written. This holds for every tool that takes a file path: exports and imports, `document.save`, CAM templates, posts and reports, probe and G-code files, fonts and hatch patterns, file properties set with `object.set`, and file properties bound with `expression.set`, which take only a string literal `<<absolute path>>` (any other expression could compute a path elsewhere). `document.save` without a path saves the document in place only when its file is in an allowed folder, and `techdraw.page` takes only the template sizes FreeCAD ships. A path must be absolute (no relative path, no `~`), and neither `..` nor a symbolic link leads out of an allowed folder. FreeCAD's own fonts and hatch patterns, which `draft.fonts` and `draft.hatch` offer, stay readable.

An agent outside FreeCAD (the MCP server, also with `--headless`) has no chat session folder and starts with an unsaved document: add the project folder in the preferences of the FreeCAD it drives. The preference is the string `AllowedFolders` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, folders separated by `:` (`;` on Windows), so a folder whose path holds that character cannot be listed.

## The agent's own tools

Besides the MaxFCAgent tools, every agent has tools of its own (a shell, file reading and writing, the web). ACP gives the client no general switch for them, so what the chat can do depends on the provider:

- **Claude**: each session asks `claude-agent-acp` (through `session/new` `_meta.claudeCode.options`) for only these built-in tools: `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch`. Claude can read and search any file your user can read (inside the sandbox: any file the sandbox shows) and use the web, but it has no shell, cannot write or edit files and starts no subagents. The MaxFCAgent MCP tools come on top, so it changes your model only through them. The session also loads none of your Claude settings files (`settingSources` is empty): hooks, permission rules and MCP servers configured there do not apply in the chat. Your sign-in still works. A real session checked this: asked for every tool it can call, Claude listed exactly `Glob`, `Grep`, `Read`, `WebFetch`, `WebSearch` and the MCP server's tools.
- **Codex**: `codex-acp` starts in its `read-only` mode (the variable `INITIAL_AGENT_MODE=read-only` is set for it). Codex's own sandbox then lets its commands read but not write; changes to your model still go through the MaxFCAgent MCP tools. Codex keeps its shell for reading.
- **Gemini, Antigravity and a custom command**: no client-side setting is known, and their tools stay as the agent sets them. Only the sandbox below limits what they write.

## The agent's sandbox (Linux)

On Linux the chat runs the agent inside [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`). Inside it the agent and everything it starts (its shell commands, the stdio MCP server):

- see the whole file system **read-only**;
- may write only in the session's folder (the active document's folder, or the chat session folder), in the existing folders listed in **Edit > Preferences > MaxFCAgent**, in the agent's own state folders and in a private, empty `/tmp`. The state folders, when they exist, are `~/.claude`, `~/.cache/claude`, `~/.cache/claude-cli-nodejs`, `~/.local/share/claude` for Claude, `~/.codex` for Codex, `~/.gemini` for Gemini, `~/.gemini` and `~/.cache/antigravity` for Antigravity, and `~/.npm` for all of them (npx); a custom command gets all of them;
- do not see `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.config/gcloud`, `~/.azure`, `~/.config/gh`, `~/.kube`, `~/.docker`, `~/.local/share/keyrings` and `~/.password-store` (each shows empty), nor `~/.netrc` and `~/.git-credentials` (they cannot be opened);
- do not see `$XDG_RUNTIME_DIR` (the session D-Bus, the keyring and display sockets), except MaxFCAgent's bridge folder in it, which stays readable;
- run in their own user, process, IPC and host-name namespaces, and stop when FreeCAD does.

`~/.claude.json` stays read-only: Claude writes it through a temporary file next to it, in the read-only home folder, so its updates (counters, per-project state) are dropped while the sandbox is on. A sandboxed Claude session still signs in and works. Only Claude has been checked inside the sandbox so far; Codex runs its own sandbox for its commands, and whether that nests inside bwrap is not yet tested.

The chat says so when it starts: "The agent runs in a sandbox (bwrap): it can write only in <folders>, in its own settings folders and in a private /tmp."

What the sandbox does **not** cover:

- reading: the agent can still read every file your user can, except the hidden ones above;
- the network: it is shared with your system, since the agent needs its service and the bridge on 127.0.0.1. For the same reason abstract Unix sockets (those not in the file system, for example some X11 and D-Bus ones) stay reachable;
- what the agent sends to its own service: everything it reads can reach the provider.

**Turning it off.** The sandbox is on by default. Clear **Run the agent in a sandbox (bwrap, Linux)** in **Edit > Preferences > MaxFCAgent** (the bool `AgentSandbox` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`) to run the agent as before; the chat then says "The agent runs without a sandbox: it can write wherever your user can. The sandbox is turned off in Edit > Preferences > MaxFCAgent." The setting applies from the next **New chat**.

**Without bwrap** the chat does not start the agent and says: "Cannot start the agent in its sandbox: bwrap was not found. Install bubblewrap, or turn the sandbox off in Edit > Preferences > MaxFCAgent." Install it from your distribution (the package is usually `bubblewrap`). bwrap needs unprivileged user namespaces; where the system forbids them, the agent exits at once and the chat shows bwrap's error.

On Windows and macOS there is no sandbox: the agent runs as your user, limited only by its own tools above.
