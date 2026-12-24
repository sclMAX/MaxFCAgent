# First release (0.1.0 beta) and the FreeCAD Addon Index

The look of the repository for the first release, and what the Addon Index asks for. Branch `feat/release-look`.

## Specs

- S1: "Crea un banner para el reame del repo, mejora el readme, agrega capturas y algun gif con imagenes impactantedes."
- S2: "crea un icono para el addon"
- S3: "Genera las capturas"
- S4: "REvisa si el repo tiene mi cafesito y ko-fi"
- S5: "revisa como pide freecad los release para luego poder tenerlo en el addons manager"

- S6 (G3): the user chose "Preguntar por carpeta, en cada chat (recomendado)": "La primera vez que lee o escribe en una carpeta, FreeCAD pregunta; podés aceptar una vez o todo el chat. Vale para todos los agentes".
  - `path_policy.check` is the one place: after a path passes the folder rules, and only with the FreeCAD window (`App.GuiUp`), the user is asked in a modal dialog. Without a window nothing changes: there the approval is that of the agent's own program.
  - The dialog shows the whole path, whether it is read or written, and three answers: allow once, allow this folder (with its subfolders) for this chat, do not allow. The default, Esc and closing it are "do not allow". The path is plain text, with control characters made visible.
  - "Once" lasts for the running registry call (a `batch` is one call), so one tool never asks twice for the same folder and use. "This chat" lasts until the session folder is set again or cleared, or the bridge stops. Allowing a write allows reading there too, not the other way round.
  - It never widens the folder rules: a path outside them, or a write under a read-only mark, is refused first, without asking.
  - Not asked: FreeCAD's own resources and the system's font folders (`also`), a folder the user gave with "Add folder…", and `document.save` without a path, which saves the document in its own file.
  - The dialog closes by itself as "do not allow" 50 seconds after the call began (L6), below the usual 60 of MCP clients and the MCP server's `CALL_TIMEOUT` (120 s).
  - A refusal is `invalid_params`, says that the user did not allow it and tells the agent not to try again but to ask the user. The tool leaves the document as it was. Without an answer (time, an error of the dialog, the chat or the client gone) it is refused too, and the agent is told that, not that the user said no.
- S7 (G3): the user chose "Que pregunte por archivos y web (recomendado)": "También evita que un documento malicioso le haga leer un archivo y enviarlo por la web". Claude's `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch` are not approved by MaxFCAgent any more. MaxFCAgent's own tools still run without Claude asking: S6 covers their files.
- S8 (G5): when the user starts the bridge from its command, a dialog says that any agent or program of this user that connects can inspect and change the open documents, and read and write files in the allowed folders, and asks whether to start it. The default is not to start. When the chat starts it, the report view says the same: the user already accepted the agent.

## Tasks

- [x] T1 (S2, S4): addon icon, `package.xml` metadata, `.github/FUNDING.yml`.
- [x] T2 (S1, S3): real captures and GIF, banner, README.
- [x] T4: 0.1.0: clean install, version, changelog, issue forms (see L2).
- [x] T3 (S5): the gaps below. L4 authorizes G3 and G5.
- [x] T5 (S6): FreeCAD asks before a tool uses a folder. Worker.
- [x] T6 (S7): Claude asks before its own file and web tools. Inline.
- [x] T7 (S8): the bridge warns when it starts. Worker, with T5.

## Addon Index: what it asks for

Sources, read on 2026-12-24: [Qualities](https://github.com/FreeCAD/Addon-Academy/blob/main/Source/Topics/Addon-Index/Index/Qualities.md), with its section "AI Agents", [Indexed](https://github.com/FreeCAD/Addon-Academy/blob/main/Source/Guides/Publishing/Indexed.md) and [Manifest](https://www.freecad.org/dev/academy/topics/manifest/).

Met: typed tools only, no tool runs code the model writes; the listeners bind to 127.0.0.1, need a secret on every request and refuse `Origin` and other `Host` headers; the bridge does not start on its own; API keys are kept in the system keyring; one undo per turn; namespaced package; no Python dependencies.

Not met yet:

- G1 (done, `chat/consent.py` and the Connect button): ask for consent inside FreeCAD before anything reaches a remote AI service, per service, naming the service and every kind of data sent; ask again when they change.
- G2 (in part): no remote service selected by default. Nothing is connected until the user clicks Connect, but the selector shows the first agent found.
- G3 (done, L4 to L6; Claude still reads in the session's folder without asking, by its own default): "Tools that read or write files at paths the model chooses also need approval", and an addon that launches an agent must not approve its file tools automatically. `CLAUDE_PREAPPROVED` approves every MaxFCAgent tool and Claude's `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch`. Whether the allowed folders are enough has to be asked in the review.
- G4 (kept on purpose, L4: the user wants the chat button in every workbench): commands, toolbars and menus confined to the addon's own workbench. The MaxFCAgent toolbar shows in every workbench.
- G5 (done, S8): the bridge warns inside FreeCAD, when it starts, what connected agents can do.
- G6: a repository at least 30 days old (this one is from 2026-12-13: 2027-01-12) and evidence of tests by users.
- G7 (done, L3): a `release` branch for the index to track, with `<version>` and `<date>` raised at each release, and the `branch` of the repository URL naming it.
- G8 (done): GitHub topics `freecad` and `addon`.

Found while recording the demo: no tool sets which field a FEM result shows in the 3D view (it stays on displacement), so the agent has to ask the user to change it.

Then: an "Addon - Addition" issue at https://github.com/FreeCAD/Addons.

## Log

- L1 (2026-12-24): the user, verbatim: S1-S4 in one message, then S5.
- L2 (2026-12-24): clean install on Linux, FreeCAD 26.3, a new profile, no agent and no Node.js on `PATH`. The Addon Manager's own installer took the addon from the GitHub zip; the chat installed Claude (session ready in 34 s) and made the README's plate (47 s; 100 x 60 x 8, four Ø6 holes, 46,408.5 mm³), and one undo emptied the document. Corrected on the way: the first message without an agent spoke of npm and a preference, the empty selector said nothing, and the Install dialog cut the checksum and the folder. An agent under `/tmp` does not start in the sandbox, which has its own `/tmp`; FreeCAD's data folder is not there.
- L3 (2026-12-24): the user: "publica la release en su rama". The branch `release` starts from `main`; only there `package.xml` names `release`. The tag `v0.1.0` and the GitHub release are on it.
- L4 (2026-12-24): the user picked the gaps ("3") and answered: files "Preguntar por carpeta, en cada chat (recomendado)"; Claude "Que pregunte por archivos y web (recomendado)"; toolbar "Dejarlo en todos", told that it does not meet the requirement and that the addon will probably be refused for it.
- L5 (2026-12-24): T6, tried with a real Claude (`claude-agent-acp` 0.100.0) and scratch files. Without the pre-approval, Claude reads and searches in the session's folder without asking, by its own default, and asks for a file outside it ("allow reading from other/ during this session") and for each web site. An `ask` rule for the five tools makes it ask at every single call, with no answer for the whole chat, against "por carpeta, en cada chat": not taken. "Don't ask again for <site>" writes `.claude/settings.local.json` in the session's folder; the chat does not load it, so the next chat asks again.
- L6 (2026-12-24): T5 and T7 seen in a real FreeCAD window with a driver script: deny, once, this chat with subfolders, a refused batch rolled back, a client that leaves, a bridge restart, and the bridge's own question. The native review approved. An independent verification found that `material.create` and `material.edit` wrote without asking, that some clients give up after 60 s, and that a change could land in another document; all corrected. Known and left: a request of a client that left while it waited in the queue still runs (refusing it would break half-closed clients), and a refusal is not remembered, so an agent that insists asks again.
- L7 (2026-12-24): the user, about the pull request: "si" (merge when CI passes), and "y release". It goes out as 0.2.0: it changes how the addon is used.
