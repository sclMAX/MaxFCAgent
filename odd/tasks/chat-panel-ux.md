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

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T0 | S1-S4 | Writer: mockup directions | `design/chat-panel/**` | |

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
