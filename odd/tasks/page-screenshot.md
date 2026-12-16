# Screenshots of TechDraw pages

This feature lets the agent and the chat's camera button capture TechDraw pages, not only the 3D view. It is on branch `feat/page-screenshot`, which starts from `main` at `52a3658`.

## Specs

S1. **User question, verbatim:** "ScreenShots solo funciona en la vista 3D?"

S2. **User choice, verbatim:** "Sí: tool + botón de cámara". That option read: "view.screenshot acepta `page` y renderiza la hoja a PNG; el botón de cámara captura la pestaña activa sea 3D o página".
- `view.screenshot` keeps its current behaviour without `page`.
- With `page`, it renders that TechDraw page to a PNG (base64), and needs the GUI. Headless gives `gui_required`.
- The chat's camera button captures the active tab, whether it is the 3D view or a TechDraw page, as the user sees it.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 | Worker: GUI spike, then test-first | |

## Log

L1: The user asked "ScreenShots solo funciona en la vista 3D?". The parent answered that it does today, through `saveImage` on the 3D view (`freecad/maxfcagent/tools/gui.py:45`), and the camera button through `capture_current_view`. The user then chose "Sí: tool + botón de cámara".
