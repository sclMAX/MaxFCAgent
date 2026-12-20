# Security

## Folders the tools may use

MaxFCAgent's tools read and write files only inside these folders:

- the folder of the active FreeCAD document, once it is saved;
- the chat session folder;
- the folders you list in **Edit > Preferences > MaxFCAgent** (**Add…** picks a folder, **Remove** takes it off the list).

Any other path is refused with an error naming the allowed folders, and nothing is read or written. This holds for every tool that takes a file path: exports and imports, `document.save`, CAM templates, posts and reports, probe and G-code files, fonts and hatch patterns, file properties set with `object.set`, and file properties bound with `expression.set`, which take only a string literal `<<absolute path>>` (any other expression could compute a path elsewhere). `document.save` without a path saves the document in place only when its file is in an allowed folder, and `techdraw.page` takes only the template sizes FreeCAD ships. A path must be absolute (no relative path, no `~`), and neither `..` nor a symbolic link leads out of an allowed folder. FreeCAD's own fonts and hatch patterns, which `draft.fonts` and `draft.hatch` offer, stay readable, and so do the system's standard font folders that exist (`/usr/share/fonts`, `/usr/local/share/fonts`, `~/.local/share/fonts`, `~/.fonts`) for `draft.shape_string`. `object.set` cannot set `ExpressionEngine`: expressions go through `expression.set`.

A file a tool writes is placed in the checked folder through that folder opened once, without following symbolic links below the allowed folder; exporters first write into a private temporary folder, and CAM posts and material cards into a hidden temporary file in the opened folder. If a folder on the way was swapped for a symbolic link after the check, the tool fails with "<folder> is a symbolic link or no longer a folder (it changed after the path was checked)" or "<folder> now leads out of <allowed folder>, through a symbolic link put in after the path was checked" and writes nothing.

An agent outside FreeCAD (the MCP server, also with `--headless`) has no chat session folder and starts with an unsaved document: add the project folder in the preferences of the FreeCAD it drives. The preference is the string `AllowedFolders` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, folders separated by `:` (`;` on Windows), so a folder whose path holds that character cannot be listed: **Add…** says so ("<folder> cannot be added: its name holds ':', which separates the folders in the list.") and leaves the list as it was. On Windows a path on another drive than an allowed folder is outside it.

## The agent's own tools

Besides the MaxFCAgent tools, every agent has tools of its own (a shell, file reading and writing, the web). ACP gives the client no general switch for them, so what the chat can do depends on the provider:

- **Claude**: each session asks `claude-agent-acp` (through `session/new` `_meta.claudeCode.options`) for only these built-in tools: `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch`. Claude can read and search any file your user can read (inside the sandbox: any file the sandbox shows) and use the web, but it has no shell, cannot write or edit files and starts no subagents. The MaxFCAgent MCP tools come on top, so it changes your model only through them. The session also loads none of your Claude settings files (`settingSources` is empty): hooks, permission rules and MCP servers configured there do not apply in the chat. Your sign-in still works. Only the session's own MCP server loads (`strictMcpConfig`, `disableClaudeAiConnectors`): the connectors of your claude.ai account (for example Claude Docs) are not offered in the chat. Bypassing permissions is not allowed (`allowDangerouslySkipPermissions` is false), even when your `~/.claude/settings.json` sets `"defaultMode": "bypassPermissions"`, which `claude-agent-acp` reads on its own: the MaxFCAgent tools, `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch` run without asking, and any other call asks you in the chat. A real session checked this: asked for every tool it can call, Claude listed exactly `Glob`, `Grep`, `Read`, `WebFetch`, `WebSearch` and the MCP server's tools.
- **Codex**: `codex-acp` starts in its `read-only` mode (the variable `INITIAL_AGENT_MODE=read-only` is set for it). Codex's own sandbox then lets its commands read but not write; changes to your model still go through the MaxFCAgent MCP tools. Codex keeps its shell for reading. The chat never switches Codex out of it: a request to set Codex's mode to anything but `read-only` is refused.
- **Gemini, Antigravity and a custom command**: no client-side setting is known, and their tools stay as the agent sets them. Only the sandbox below limits what they write. A custom command starts with a notice in the chat: "Custom command: its own tools are not limited, only the sandbox limits it.", or with the sandbox off, "Custom command: its own tools are not limited, and the sandbox is off."

**Environment.** The agent process gets only `PATH`, `HOME`, the locale, `XDG_*`, `TERM`, the proxy variables and its provider's own variables (`ANTHROPIC_*`, `OPENAI_*`, ...). On Windows it also gets the system's own variables (`SYSTEMROOT`, `WINDIR`, `SYSTEMDRIVE`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP`, `COMSPEC`, `PATHEXT`, `PROGRAMDATA`, `PROGRAMFILES*`), and names match without regard to case there.

## The agent's sandbox (Linux)

On Linux the chat runs the agent inside [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`). Inside it the agent and everything it starts (its shell commands, the stdio MCP server):

- see the whole file system **read-only**;
- may write only in the session's folder (the active document's folder, or the chat session folder; a symbolic link to it is followed), in the existing folders listed in **Edit > Preferences > MaxFCAgent** (except one that is your home folder or above it: MaxFCAgent's own tools may still use it, but the agent cannot write there), in the agent's own state folders and in a private, empty `/tmp`. The state folders, when they exist, are `~/.claude`, `~/.cache/claude`, `~/.cache/claude-cli-nodejs`, `~/.local/share/claude` for Claude, `~/.codex` for Codex, `~/.gemini` for Gemini, `~/.gemini` and `~/.cache/antigravity` for Antigravity, and `~/.npm` for all of them (npx); a custom command gets all of them;
- may not change, inside those state folders, the existing settings, hooks, plugins and instruction files, which are bound read-only again so nothing the agent leaves there runs later outside the sandbox: for Claude `settings.json`, `settings.local.json`, `hooks`, `plugins`, `agents`, `commands`, `skills`, `output-styles` and `CLAUDE.md` in `~/.claude`; for Codex `config.toml`, `hooks.json`, `plugins`, `packages`, `rules` and `AGENTS.md` in `~/.codex`; for Gemini and Antigravity `settings.json`, `settings.json.bak`, `config`, `extensions`, `commands`, `GEMINI.md` and `antigravity-cli` in `~/.gemini`. A custom command gets all of them. Sign-ins and sessions stay writable;
- do not see `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.config/gcloud`, `~/.azure`, `~/.config/gh`, `~/.kube`, `~/.docker`, `~/.local/share/keyrings`, `~/.password-store`, the browser and mail profiles `~/.mozilla`, `~/.thunderbird`, `~/.config/google-chrome`, `~/.config/chromium`, `~/.config/BraveSoftware` and their Flatpak folders in `~/.var/app` (each shows empty), nor `~/.netrc`, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`, the X display cookie `~/.Xauthority` and the file `$XAUTHORITY` names (they cannot be opened);
- do not see `$XDG_RUNTIME_DIR` (the session D-Bus, the keyring and display sockets), except MaxFCAgent's bridge folder in it, which stays readable;
- do not see the system daemons' sockets: `/run/dbus`, `/run/libvirt`, `/run/podman`, `/run/containerd`, `/var/run/docker`, LXD's `/var/lib/lxd`, `/var/snap/lxd/common/lxd` and `/run/lxd`, and Incus' `/var/lib/incus` and `/run/incus` show empty, and `/run/docker.sock` and their `unix.socket` files cannot be opened, so membership in groups such as `libvirt`, `docker`, `lxd` or `incus` gives the agent nothing. `/run/systemd/resolve` stays, so DNS works;
- run in their own user, process, IPC and host-name namespaces, and stop when FreeCAD does.

`~/.claude.json` stays read-only: Claude writes it through a temporary file next to it, in the read-only home folder, so its updates (counters, per-project state) are dropped while the sandbox is on. A sandboxed Claude session still signs in and works. Only Claude has been checked inside the sandbox so far; Codex runs its own sandbox for its commands, and whether that nests inside bwrap is not yet tested.

The chat says so when it starts: "The agent runs in a sandbox (bwrap): it can write only in <folders>, in its own settings folders and in a private /tmp."

What the sandbox does **not** cover:

- reading: the agent can still read every file your user can, except the hidden ones above;
- the network: it is shared with your system, since the agent needs its service and the bridge on 127.0.0.1. For the same reason abstract Unix sockets (those not in the file system, for example some X11 and D-Bus ones) stay reachable;
- what the agent sends to its own service: everything it reads can reach the provider.

**Turning it off.** The sandbox is on by default. Clear **Run the agent in a sandbox (bwrap, Linux)** in **Edit > Preferences > MaxFCAgent** (the bool `AgentSandbox` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`) to run the agent as before; the chat then says "The agent runs without a sandbox: it can write wherever your user can. The sandbox is turned off in Edit > Preferences > MaxFCAgent." The setting applies from the next **New chat**.

**Without bwrap** the chat does not start the agent and says: "Cannot start the agent in its sandbox: bwrap was not found. Install bubblewrap, or turn the sandbox off in Edit > Preferences > MaxFCAgent." Install it from your distribution (the package is usually `bubblewrap`). bwrap needs unprivileged user namespaces; before starting the agent the chat runs bwrap once to check (once per FreeCAD session once it passes; after a failure it checks again at the next start), and where the system forbids them (for example Ubuntu's AppArmor restriction) it does not start the agent and says: "Cannot start the agent in its sandbox: bwrap cannot create a sandbox on this system (<bwrap's first error line>). Turn the sandbox off in Edit > Preferences > MaxFCAgent."

**In the home folder** the chat does not start a sandboxed agent either: the session's folder is made writable, so a document saved directly in your home folder (or above it) would open all of it. The chat says: "Cannot start the agent in its sandbox: its project folder is your home folder (or contains it), so the sandbox would let the agent write anywhere in it. Save the document in a project folder, or turn the sandbox off in Edit > Preferences > MaxFCAgent."

When the sandbox refuses to start, the new, still empty chat session folder made for that start is removed again.

On Windows and macOS there is no sandbox: the agent runs as your user, limited only by its own tools above.

## Known limits

Not fixed:

- Abstract Unix sockets, X11's included, stay reachable (the network namespace is the host's). The X authority cookie (`~/.Xauthority`, `$XAUTHORITY`) is hidden, but a display that accepts local connections without a cookie is still reachable.
- Settings, hooks and plugins in the agent's state folders are read-only only when they exist: an agent with a shell (Gemini, Antigravity, a custom command) could create a missing one, and one that is a symbolic link can be replaced (its target stays read-only).
- Claude's user settings, its deny rules and hooks included, are not loaded (`settingSources` is empty). This is on purpose: none of your hooks run in the chat, and Claude's tools are already limited to `Read`, `Glob`, `Grep` and the web.
- An allowed folder is itself resolved through symbolic links (a listed folder may be a link). So an agent with a shell that replaces an allowed folder nested in another writable allowed folder (for example a preference folder inside the session folder) with a link to elsewhere can make the tools write there. Inside the sandbox the allowed folders that exist when the chat starts are mount points and cannot be replaced.
- Exports are first written in the system's temporary folder, so a large export needs room there as well as in the target folder.
- Browser and mail profiles are hidden only at the listed paths; other browsers' profile folders stay readable.
- Codex, Gemini and Antigravity may try to save a setting in their read-only settings files (for example a chosen sign-in method); inside the sandbox that write fails. A sandboxed Codex session was checked to start normally.
- `document.save` and the Materials library's own save are FreeCAD's C++ code writing by path: only the up-front checks apply to them, so an agent with a shell racing them could swap a folder for a symbolic link in between. (`document.save` is not moved to a private folder because FreeCAD stores linked files' paths relative to where the document is saved.) A symbolic link already inside an allowed folder that points elsewhere inside it is followed. On Windows files are placed by path, as before.
- `~/.npmrc` is blanked inside the sandbox, so npx there does not use a private registry or token set in it.
- Windows and macOS have no sandbox. The Windows environment allowlist and drive handling are tested only by simulation on Linux.
- A custom command keeps its agent's own tools; only bwrap limits it (the chat says so when it starts).
