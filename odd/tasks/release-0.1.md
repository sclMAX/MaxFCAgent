# First release (0.1.0 beta) and the FreeCAD Addon Index

The look of the repository for the first release, and what the Addon Index asks for. Branch `feat/release-look`.

## Specs

- S1: "Crea un banner para el reame del repo, mejora el readme, agrega capturas y algun gif con imagenes impactantedes."
- S2: "crea un icono para el addon"
- S3: "Genera las capturas"
- S4: "REvisa si el repo tiene mi cafesito y ko-fi"
- S5: "revisa como pide freecad los release para luego poder tenerlo en el addons manager"

## Tasks

- [x] T1 (S2, S4): addon icon, `package.xml` metadata, `.github/FUNDING.yml`.
- [x] T2 (S1, S3): real captures and GIF, banner, README.
- [x] T4: 0.1.0: clean install, version, changelog, issue forms (see L2).
- [ ] T3 (S5): the gaps below, not authorized yet.

## Addon Index: what it asks for

Sources, read on 2026-12-24: [Qualities](https://github.com/FreeCAD/Addon-Academy/blob/main/Source/Topics/Addon-Index/Index/Qualities.md), with its section "AI Agents", [Indexed](https://github.com/FreeCAD/Addon-Academy/blob/main/Source/Guides/Publishing/Indexed.md) and [Manifest](https://www.freecad.org/dev/academy/topics/manifest/).

Met: typed tools only, no tool runs code the model writes; the listeners bind to 127.0.0.1, need a secret on every request and refuse `Origin` and other `Host` headers; the bridge does not start on its own; API keys are kept in the system keyring; one undo per turn; namespaced package; no Python dependencies.

Not met yet:

- G1 (done, `chat/consent.py` and the Connect button): ask for consent inside FreeCAD before anything reaches a remote AI service, per service, naming the service and every kind of data sent; ask again when they change.
- G2 (in part): no remote service selected by default. Nothing is connected until the user clicks Connect, but the selector shows the first agent found.
- G3: "Tools that read or write files at paths the model chooses also need approval", and an addon that launches an agent must not approve its file tools automatically. `CLAUDE_PREAPPROVED` approves every MaxFCAgent tool and Claude's `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch`. Whether the allowed folders are enough has to be asked in the review.
- G4: commands, toolbars and menus confined to the addon's own workbench. The MaxFCAgent toolbar shows in every workbench.
- G5: the bridge warns inside FreeCAD, when it starts, what connected agents can do.
- G6: a repository at least 30 days old (this one is from 2026-12-13: 2027-01-12) and evidence of tests by users.
- G7 (done, L3): a `release` branch for the index to track, with `<version>` and `<date>` raised at each release, and the `branch` of the repository URL naming it.
- G8: GitHub topics `freecad` and `addon`.

Found while recording the demo: no tool sets which field a FEM result shows in the 3D view (it stays on displacement), so the agent has to ask the user to change it.

Then: an "Addon - Addition" issue at https://github.com/FreeCAD/Addons.

## Log

- L1 (2026-12-24): the user, verbatim: S1-S4 in one message, then S5.
- L2 (2026-12-24): clean install on Linux, FreeCAD 26.3, a new profile, no agent and no Node.js on `PATH`. The Addon Manager's own installer took the addon from the GitHub zip; the chat installed Claude (session ready in 34 s) and made the README's plate (47 s; 100 x 60 x 8, four Ø6 holes, 46,408.5 mm³), and one undo emptied the document. Corrected on the way: the first message without an agent spoke of npm and a preference, the empty selector said nothing, and the Install dialog cut the checksum and the folder. An agent under `/tmp` does not start in the sandbox, which has its own `/tmp`; FreeCAD's data folder is not there.
- L3 (2026-12-24): the user: "publica la release en su rama". The branch `release` starts from `main`; only there `package.xml` names `release`. The tag `v0.1.0` and the GitHub release are on it.
