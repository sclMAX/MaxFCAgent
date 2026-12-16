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
| T1 | S1, S2 | Worker: GUI spike, then test-first | see L2 |

## Log

L1: The user asked "ScreenShots solo funciona en la vista 3D?". The parent answered that it does today, through `saveImage` on the 3D view (`freecad/maxfcagent/tools/gui.py:45`), and the camera button through `capture_current_view`. The user then chose "Sí: tool + botón de cámara".

L2: T1 was done by a worker.
- **Spike:**
  - A page draws its template and views only after its tab has been opened once. `exportPageAsPdf` on a never-opened page crashed FreeCAD.
  - The tool therefore calls `page.ViewObject.show()`, puts the user's tab back on top, and waits twice for the hidden-line threads (hidden lines, then face fills).
  - It renders with `TechDrawGui.exportPageAsSvg` and `QSvgRenderer`, and restores the selection that the export clears.
- **Camera button:** an active page tab is grabbed as shown.
- **RED:** the schema rejected `page`. **GREEN:** 7 OK.
- **GUI macro `/tmp/pgshot/verify4`:** the first call gave the full A3 sheet with its title block, and the parent read the PNG. Sizes, tab restore and selection restore were checked.
- **Parent fix:** the capture error no longer says "3D view" only.
  - Chat: "Cannot capture the view: ...".
  - Tool: "there is no active 3D view or TechDraw page to capture".
  - Tests went RED, then GREEN.
  - `docs/chat.md` now notes that the page's tab opens behind the active one.
- **Suites:** host 632 OK, FreeCAD 307 OK.
- **Known:** at 800 px the section hatch looks partly drawn (it is complete at 1200 px). A camera-preset quirk on the first call also happens on main.

L3: The independent verify (Risk item 6) passed S1 and S2.
- **Evidence:** 11 GUI macros. The tab, selection and temp files were kept clean on every path, failures included. The camera works on a page, a 3D view and the Start tab.
- **Advisories, applied by the parent:**
  - Page renders are drawn at least 1600 px wide and scaled down smoothly, because the section hatch dropped out at 800 px. GUI re-check: the hatch is complete at 800 px.
  - An invalid SVG gives `execution_error`.
  - `painter.end()` runs in a `finally`.
  - A page with no template gives a clear `invalid_params`.
  - The headless capture message says "a view".
  - The size limits now have a test.
- The new tests were written after the code, so no RED was observed.
- **Not reachable through the tools:** a FreeCAD segfault in `exportPageAsSvg` when a document is reopened and captured in the same event-loop slice. No tool reopens documents.
- **Suites:** host 632 OK, FreeCAD 310 OK.

L4: The escalated native review of `52a3658..b583f00` (Risk item 6) was approved, and its authority burned.
- **Lineage:** `review-420a7f447abe8cda`.
- **Advisories:** seven non-blocking findings.
- **Fixed before merge:**
  - **R3-001 and R4-supersample-memory:** the supersample factor was taken from the width only, so 16×4096 asked for about 2.4 GB. `_supersample` now caps the drawn image at MAX_SIZE² pixels; RED, then GREEN.
  - **R3-002:** a failed PNG encode gives `execution_error` instead of empty data.
- **Left for later:**
  - **R3-003:** the camera's page branch has no automated test.
  - **R3-004:** the successful page render has no automated test; its size rules could be extracted and unit-tested.
  - **R3-005 and R4-camera-wrong-widget:** the camera grabs the current MDI subwindow without checking that it is the active page view, so an undocked or fullscreen page view could capture the wrong widget.
- **Suites:** host 632 OK, FreeCAD 311 OK. The GUI macro still gives an 800×566 sheet and the camera messages.
