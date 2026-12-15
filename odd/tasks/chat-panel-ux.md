# Chat panel look and usability

This work is on branch `feat/chat-panel-ux`, which starts from `main` at `487a72d`, after Phase 4. It redesigns the MaxFCAgent chat dock (`freecad/maxfcagent/chat/`). The design comes first, as mockups in `design/chat-panel/`; implementation follows once the user picks a direction.

## Specs

S1. **The user's request, verbatim** (from a screenshot of the current dock): "primero trabajemos en mejorar el aspecto y fincionalidad del panel.
- Arriba de todo deberiamos tener opciones para elejir el proveedor (claude, codex, etc.), elegir el modelo y el esfuerso
- EL boton "send" y "stop" podrian ser un solo boton y estar incluido dentro del cuadro de texto, ademas el cuadro de texto deberia envior con "Enter" y permitir salto de linea con Shift + Enter.
- Debemos permitir pegar imagenes.
- Nuevo Chat y deshacer pongamoslo arriba del chat.
- ENtre el chat y el cudro de texto para enviar, pongamos el resto de los comandos con iconos.
- Cada imagen pegada o captura realizada, que aparezcan como una miniatura, que al hacer click en ella se abra el "Mark up"."

S2. **Parent suggestions the user accepted**, option labels verbatim:
- "Texto con formato (Markdown)": "Negritas, listas, tablas y código en vez de los ** y > crudos."
- "Herramientas agrupadas y legibles": "\"⚙ 5 pasos ✓\" plegable, con el comando real (partdesign.pad…) al desplegar."
- "Ficha de selección + indicador de trabajo": "Ver qué selección va con el mensaje y un \"trabajando… 12 s\" durante el turno."
- "Arrastrar archivos, Esc y deshacer en el turno": "Soltar PDF/imágenes en el panel, Esc detiene, \"↶ deshacer\" al pie de la última respuesta."
- The parent also proposed: the command bar holds Screenshot, Mark up, Attach and Add note. Each thumbnail has an ✕ to remove it. A PDF shows as a named chip.

S3. **Constraints:**
- stdlib plus FreeCAD's PySide (Qt widgets);
- dark FreeCAD theme as in the user's screenshots;
- the dock is narrow (about 530 px wide);
- the provider, model and effort choices come from what each ACP agent offers (session config options, to be verified for ACP v1), not from hard-coded lists;
- changing the provider starts a new chat.

S4. **Next step chosen by the user:** "Mockup primero (Recomendado)": "Una maqueta visual del panel para ajustar el diseño antes de codificar."

S5. **Chosen direction:** "02 Burbujas", `design/chat-panel/02-chat-bubbles.html` (L3). The artboard is the visual spec for layout, hierarchy and states, not its colors; see S7. Map it to Qt widgets; do not copy its HTML.

S6. **Theme, verbatim:** "REcuerda que debe funcionar con los cambios de tema de freecad".
- Every color comes from the widget's current `QPalette` roles: Window, Base, AlternateBase, Text, WindowText, Button, ButtonText, Highlight, HighlightedText, Mid, PlaceholderText, or blends of them.
- No hard-coded hex colors, except the semantic error, warning and success tints, which must stay readable on both light and dark palettes. Pick them by the palette's lightness.
- Each widget rebuilds its stylesheet on `QEvent.PaletteChange` and `QEvent.StyleChange`, so a FreeCAD theme switch (Preferences > General > Theme) repaints the panel without a restart.
- The mockup's dark navy is only one instance of a dark palette.

S7. **Interface contract** (parent design; S1, S2 and S5 make it necessary). It lets T1, T2 and T3 run in parallel.

- **Transcript entries** in `controller.transcript`:
  - Existing keys stay.
  - `user` entries gain `attachments` (a list of `{name, mimeType, data}`; `data` is base64 for images and None for PDFs) and `selection` (a str summary such as "Pad001 · Face6", "" when nothing is selected).
  - `agent` text is Markdown.
  - `tool` entries gain `toolKind` (the ACP `kind` or None) and `command`. `command` is `rawInput["command"]` when the tool is `mcp__maxfcagent__call_command` (its MCP argument is `command`, for example "partdesign.pad"), else None.
  - `info` and `error` entries are unchanged.
- **Controller additions:**
  - `busy_since`: a `time.monotonic()` value while a turn runs, else None.
  - `config_options`: the agent's list, kept from the `session/new` result, `session/set_config_option` responses and `config_option_update` notifications.
  - `config_option(category)` returns the first option with that category, or None. Grouped select options are flattened, preserving order.
  - `set_config(config_id, value)`.
  - `selection_summary()`.
  - `replace_image(index, name, png)`: same checks as `add_image`, same position.
  - `providers`, `provider` and `set_provider(provider_id)`.
  - A new view method `config_changed()`.
- **Providers** (`chat/providers.py`):
  - `claude` runs `claude-agent-acp` (current fallback chain); `codex` runs `codex-acp`; `custom` runs the `AgentCommand` preference, offered only when that preference is non-empty.
  - Only providers whose command resolves are offered.
  - The last choice is stored in the `Provider` string in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`. Default: `custom` if set, else the first available provider.
  - Changing the provider ends the session and starts a new chat (S3).
  - Gemini is left out: it is not installed here, so its ACP command cannot be verified (L4).
- **Model and effort:**
  - The model selector is `config_option("model")` and the effort selector `config_option("thought_level")`. They are hidden when the agent does not offer them.
  - Values the user picked are remembered per provider for the dock's lifetime and re-applied after New chat when they are still offered.
- **UI strings:** English, consistent with the existing buttons. "Deshacer turno" stays as it is.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T0 | S1-S4 | Writer: mockup directions | `design/chat-panel/**` | 6dacbe5 |
| T0b | S6 | Parent, inline: `chat/theme.py` | `freecad/maxfcagent/chat/theme.py`, `tests/host/test_theme.py` | d5992d8 |
| T1 | S1, S3, S7 | Writer, parallel with T2 and T3: Qt-free core (ACP config options, providers, transcript data, selection summary, replace_image) | `freecad/maxfcagent/acp/client.py`, `freecad/maxfcagent/chat/controller.py`, `freecad/maxfcagent/chat/providers.py`, `tests/host/test_acp_client.py`, `tests/host/test_chat_controller.py`, `tests/host/test_providers.py`, `tests/host/fake_acp_agent.py`, `tests/host/chat_test_support.py` | 8b9407b |
| T2 | S1, S2, S5, S6 | Writer, parallel: `Composer` widget (input with Enter, Shift+Enter and Esc; Send/Stop inside; paste images; drop files; thumbnails and PDF chips with ✕, a click opens Mark up; selection chip; icon command bar; hint line) | `freecad/maxfcagent/chat/composer.py`, `freecad/maxfcagent/chat/icons/**`, `tests/host/test_composer.py` | f215786 |
| T3 | S1, S2, S5, S6 | Writer, parallel: `Transcript` widget (bubbles, Markdown, tool groups, working indicator, permission card, "↶ deshacer", info and error lines) | `freecad/maxfcagent/chat/transcript.py`, `tests/host/test_transcript.py` | a305d58 |
| T4 | S1-S7 | After T1-T3: top bar (provider, model, effort, New chat, Deshacer turno), dock wiring, selection observer, Mark up from a thumbnail, drop overlay, Add note, docs | `freecad/maxfcagent/chat/dock.py`, `freecad/maxfcagent/chat/topbar.py`, `tests/host/test_chat_dock.py`, `docs/chat.md`, `README.md` | 9ec5d24 |
| T5 | S1, S6 | Parent and user, on the GUI, including a theme switch | this file | Passed, L16 |

## Log

L1: The user asked for S1. Asked "Que opinas? tines ideas para aportar?", the parent proposed ideas. The user selected all four listed in S2 and "Mockup primero (Recomendado)".

L2: T0 mockups are in `design/chat-panel/`, written by a worker that was cancelled at session shutdown after writing every file. The parent checked them:
- `design.json` is valid;
- the inline JS passes `node --check`;
- they load no external URLs;
- headless Chrome renders each at 530×930 in the idle and working states.
Artboards:
- `01-compact-ide.html` (Compacto tipo IDE);
- `02-chat-bubbles.html` (Burbujas de chat);
- `03-turn-timeline.html` (Turnos en tarjetas con línea de tiempo).
The canvas is open; the next step is the user's pick.

L3: The user picked "02 Burbujas" (`design/chat-panel/02-chat-bubbles.html`); `01-compact-ide.html` and `03-turn-timeline.html` remain as alternatives. The parent had recommended 01 with details from 03.

L4: Research for S3. ACP v1 has session config options (https://agentclientprotocol.com/protocol/session-config-options):
- `session/new` may return `configOptions` (each with id, name, category, type select|boolean, currentValue, options flat or grouped);
- the client changes one with `session/set_config_option {sessionId, configId, value}`, and the response carries the complete list;
- the agent may push a `config_option_update` session update;
- categories are UX-only: `mode`, `model`, `model_config`, `speed`, `thought_level`.
Probed locally (raw `initialize` + `session/new`, no MCP servers):
- `claude-agent-acp`: `model` (category model; default, opus, claude-fable-5-2, sonnet, haiku, fable, claude-opus-5…), `effort` (category thought_level; default, low, medium, high, xhigh, max), plus `mode`, `fast`, `ultracode`, `agent`.
- `codex-acp`: `model` (gpt-6-luna, gpt-5.6-luna) and `reasoning_effort` (category thought_level; low…max), plus `mode` and `collaboration_mode`.
So the model selector uses the option with category `model`, and the effort selector the one with category `thought_level`, matched by category, not by id. `gemini` is not installed here.

L5: The user clicked "Implement" on the canvas for `02-chat-bubbles.html` (handoff in progress). The explorer mapped the seams:
- the view interface has 4 methods;
- `rawInput` is dropped in `_tool_call`;
- `session/new` keeps only `sessionId`;
- dock tests use widget names in `tests/host/test_chat_dock.py`.
Tasks T1-T5 above; S7 is the contract between them.

L6: The user said mid-planning: "REcuerda que debe funcionar con los cambios de tema de freecad". This became S6.
- **Shared theme module:** T2 owns `chat/theme.py`. It holds the palette helpers (blend, lightness, semantic tints) and a function that builds a QSS from a `QPalette`. T3 and T4 import it.
- **T3 independence:** T3 defines nothing of its own about color. It imports `theme.stylesheet_for(palette, part)`, or, until that exists, its own palette-derived QSS that T4 later moves onto `theme.py`.

L7: T0b. The parent wrote `freecad/maxfcagent/chat/theme.py` inline, before the parallel writers, so T2, T3 and T4 share one palette source instead of T2 owning it (this supersedes L6).
- `tokens(roles)` is Qt-free and returns hex tokens: window, base, text, window_text, button, button_text, accent, accent_text, placeholder, muted, border, user_bubble, agent_bubble, code_bg, error, warning and success, plus `is_dark`.
- `palette_roles(QPalette)` reads the roles from a palette.
- Widgets call `theme.tokens(theme.palette_roles(self.palette()))` and rebuild their QSS on PaletteChange and StyleChange.
Checks:
- RED: `tests/host/test_theme.py` failed with ModuleNotFoundError. GREEN: 7 OK, including WCAG contrast on a dark and a light palette.
- A smoke run in FreeCAD read a real QPalette through `palette_roles`.

L8: T1 is done (`8b9407b`).
- RED to GREEN:
  - client: 9 failing tests;
  - providers: ImportError;
  - controller: 2 failures and 52 errors;
  - a gap found during review, re-applying picks after the client closed.
- Results: host suite 471 OK; FreeCAD suite 238 OK. The parent re-ran the 5 touched host modules: 237 OK.
- API, as in S7:
  - `AcpListener.on_config_options(options)` and `AcpClient.set_config_option(config_id, value)`;
  - `ChatController(..., providers=None)`, with `config_options`, `config_option(category)`, `set_config`, `busy_since`, `providers`, `provider`, `set_provider`, `selection_summary`, `replace_image`, and the view method `config_changed()`;
  - `chat/providers.py`, which now holds the command resolution moved out of the controller and re-exported from it.
- Gaps filled:
  - booleans are refused, because the client advertises no boolean capability;
  - picking the current value sends nothing;
  - picks are re-applied once per session;
  - choosing the provider already in use does nothing;
  - `command` is set only for the title `mcp__maxfcagent__call_command`;
  - the selection summary uses ObjectName.
- Risks:
  - **for T4, must fix:** the real ChatDock lacks `config_changed`, so the dock breaks with claude-agent-acp until T4 adds it and passes `providers=` the providers module.
  - codex-acp's tool titles are unverified.

L9: T2 is done (`f215786`).
- **Composer:** `Composer(on_send, on_stop, on_screenshot, on_markup, on_attach, on_add_note, on_paste_image, on_files, on_open_attachment, on_remove_attachment, parent=None)`.
  - Setters: `set_busy`, `set_can_send`, `set_can_attach`, `set_attachments([{name, mimeType, png, size?}])`, `set_selection`, `set_drop_active`.
  - Public buttons: `screenshot_button`, `markup_button`, `attach_button`, `note_button`, `send_button`, `input`.
- **Dock-wide drop:** `FileDropFilter(on_files, on_active, enabled).install(widget)`.
- **Icons:** 9 SVG line icons, recoloured from the theme tokens.
- **RED to GREEN:** 22 of 22 host tests failed against a NotImplementedError skeleton, then passed.
- **Real Qt check in FreeCAD, offscreen:** 34 checks, 0 failed. It covered Enter, Shift+Enter and Esc, paste of an image and of file URLs, drop, thumbnail click and ✕, `can_attach` gating, and a dark-to-light palette switch.
- **Bug fixed during the check:** a stylesheet set on the Composer reset its palette, so the QSS now lives on an inner `_body` widget.
- **Parent's check:** the dark and light dock-column screenshots match the artboard's composer.
- **Notes for T4:** give the transcript the stretch, and extend the dock-test stubs for the new Qt classes (QToolButton, QFrame, QLayout, QSize, QRect, QtSvg.QSvgRenderer).

L10: T3 is done (`a305d58`).
- **API:** `Transcript(on_undo, on_permission, parent=None)`, with `set_entries(entries, can_undo)`, `set_permissions(perms)`, `set_busy_since(t)` and `set_agent_label(text)`.
- **Updates:** incremental. Rows are reused while streaming, and the view sticks to the bottom only when it was already there.
- **Tests:** RED was a ModuleNotFoundError, then 29 host tests GREEN. The host suite runs 471 OK. A real Qt check in FreeCAD, offscreen, ran 22 checks with 0 failed.
- **Theme:** the QSS sits on the content widget, because a QSS on the QScrollArea reset the palette.
- **Parent's check:** the dark and light screenshots match the artboard's transcript.
- **For T5:** check the Markdown link colour (the palette's Link role) and the real fonts. Tool groups start collapsed.

L11: The first T4 writer stopped on the provider's five-hour quota (reset at 20:30). It left only an untracked `tests/host/test_topbar.py`. After the user said "continua" past the reset, T4 was relaunched once, with that file as its starting evidence.

L12: T4 is done (`9ec5d24`).
- **TopBar:** `TopBar(on_provider, on_config, on_new_chat, on_undo)` in `chat/topbar.py`. It refills the selectors with signals blocked, so showing controller state never calls `set_config`.
- **Dock layout:** TopBar, then Transcript (which takes the stretch), then Composer.
- **Dock wiring:**
  - every view method, including `config_changed` (fixes the L8 risk), and `providers=` the providers module;
  - Esc stops a turn from anywhere in the dock;
  - files dropped anywhere on the dock attach;
  - the selection observer is added on open and removed on close;
  - clicking a thumbnail opens Mark up, which replaces that image in place;
  - Add note runs the FreeCAD command;
  - if the agent refuses a pick, the selector shows the agent's value again.
- **Docs:** `docs/chat.md` and `README.md` are updated.
- **RED to GREEN:**
  - topbar: ModuleNotFoundError, then 16 OK;
  - new dock tests against HEAD's dock: 44 errors, then 64 OK.
- **Results:** host suite 500 OK; FreeCAD suite 238 OK; real Qt check in FreeCAD, offscreen: 34 of 34. The parent reviewed the dark and light dock screenshots.
- **Dock tests:** Composer and Transcript are recording fakes, because their real code needs real font and palette numbers; the real Qt check covers how they fit together.
- **Parent cleanup:** removed `render_html`, used only by the old dock, with its test and the `html` import. Host suite 499 OK.
- **For T5:** whether a child widget that handles Esc itself still lets Esc stop a turn.

L13: T5 first GUI report. The user sent a screenshot: "con FrecadLigth no se ve bien". With FreeCAD Light the panel had a black transcript background and dark-gray bubbles with dark text.
- **Root cause:** FreeCAD themes are one application stylesheet (`Gui/Stylesheets/FreeCAD.qss` with `@` tokens from `parameters/<theme>.yaml`), and they leave the QPalette as the desktop set it. The user's desktop is dark, so `palette_roles(self.palette())` returned dark roles while FreeCAD's stylesheet painted dark text.
- **Fix (`b0b6279`):** when the application has a stylesheet, `theme.palette_roles` reads the colors it gives to polished probe widgets: QWidget for window, QTextEdit for base, text and highlight, QPushButton for button. `theme.overlay_roles` lays them over the palette. Alternate base, mid and placeholder are derived when the base changed. A gradient brush takes its middle stop.
- **Tests:**
  - RED: the two new host tests failed with "no attribute overlay_roles". GREEN: test_theme 9 OK; host suite OK.
  - A scratch real-Qt check in FreeCAD, offscreen:
    - no stylesheet: the palette passes through;
    - a light stylesheet on a dark palette: is_dark False, base #ffffff, text #1a1a1a, gradient button #e6e6e6;
    - a dark stylesheet on a light palette: is_dark True.

L14: Second GUI report. The user sent a screenshot: "mejor pero todavia le falta ;)". The transcript and composer were light, but the top bar was dark navy and its muted "/home/max" was hard to read.
- **Cause:** FreeCAD.qss paints the main background only on `QMainWindow, QDockWidget` (`@PrimaryColor`). A plain QWidget probe kept the desktop's dark Window color.
- **Fix (`ea00846`):** a QDockWidget probe supplies `window`; the QWidget probe now supplies only `window_text`.
- **RED:** the updated host test failed on window (37, 42, 58) != (240, 240, 240). **GREEN:** host suite OK.
- **Real Qt check, scratch, offscreen:** FreeCAD Light's relevant rules on a dark palette gave is_dark False, window #f0f0f0, text #1a1a1a, muted #6a6a6a and button #e6e6e6.

L15: The user reported item 1 of the T5 checklist (the panel with FreeCAD Light after a restart, then a live switch between Dark and Light) as "1. OK.". S6 is confirmed on the GUI.

L16: The user passed the rest of the T5 checklist in the installed FreeCAD 26.3 with claude-agent-acp, answering each item with "ok":
- 2: changing the model and effort, with the agent label following the model;
- 3: Enter, Shift+Enter and Esc, including Esc with the focus outside the input;
- 4: Ctrl+V paste, a PDF dropped on the panel, a thumbnail opening Mark up and being replaced, ✕ removing;
- 5: the selection chip following the 3D selection, and the note icon opening Add note;
- 6: "working… N s", tool groups showing the real command, Markdown answers, "↶ undo" undoing the turn.
T5 is done; every task is done. Not checked on the GUI: Codex tool titles (codex-acp was not exercised).
