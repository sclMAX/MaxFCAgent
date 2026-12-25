# No workbench: a button and a menu

A forum user asked why MaxFCAgent is a workbench when it only adds a panel (https://forum.freecad.org/t/110364). The workbench is dropped. Branch `feat/no-workbench`, from `main` d7a5267. It goes out as 0.3.0.

## Specs

- S1: MaxFCAgent is not in the workbench selector: no `Gui.Workbench` and no `Gui.addWorkbench`. `package.xml` declares it as `<other>` content, valid for the Addon Manager of FreeCAD 26.3, with the name, icon and subdirectory it needs.
- S2: the toolbar **MaxFCAgent**, with the chat button, shows in every workbench from the first start. The user hides it like any other toolbar, and it stays hidden after changing workbench and after a restart.
- S3: **Tools > MaxFCAgent** is a submenu with the four commands (Agent chat, Start agent bridge, Stop agent bridge, Add note), in every workbench. If FreeCAD cannot make a submenu this way, the entries go together in Tools, and the log says why.
- S8: **Tools > MaxFCAgent** has a fifth entry at the end, after a separator, **Settings…** (command `MaxFCAgent_Settings`). It opens the same dialog as the settings button of the chat, with the same effect on an open chat. It opens without the chat panel being shown, and without connecting an agent or starting the bridge.
- S4: S2 and S3 use FreeCAD's workbench manipulator (`Gui.addWorkbenchManipulator`, [guide](https://www.freecad.org/dev/academy/guides/manipulators/), [demo of a new toolbar](https://www.freecad.org/dev/academy/demos/toolbar-demo/)), and write no toolbar in the user's parameters: when the addon is removed, so are the button and the menu.
- S5: who updates sees one button, not two, and keeps their choice:
  - the global toolbar that an earlier version wrote (`BaseApp/Workbench/Global/Toolbar/MaxFCAgent`), with exactly one of its default sets of commands, is removed once; if it was hidden (`Active` false), the new one starts hidden;
  - if the user had deleted it (`ToolbarSetUp` is set and the group is gone), the new one starts hidden: they did not want it;
  - if the user changed its commands, it is left alone, and the new toolbar is not added while that one holds the chat command.
  - Nothing else of the user's parameters is touched.
- S6: if MaxFCAgent was the workbench FreeCAD starts with (`AutoloadModule`) or the last one used, FreeCAD starts without an error. Nothing is written for this unless a test shows it is needed.
- S7: the preferences page, the translations (English, Spanish, Portuguese), the bridge and the chat work as before. Every text of the addon, README and docs that sends the user to "the MaxFCAgent workbench" or to its menu names the new place. `docs/` records the decision as its conventions ask (an ADR if this is one). CHANGELOG has an entry under a 0.3.0 heading only if `tests/host/test_package.py` allows it without raising the version; otherwise the version is raised to 0.3.0 everywhere `docs/operations/deploy-and-rollback.md` says.

## Tasks

- [x] T1 (S1-S8): implementation, tests and docs. Worker.
- [x] T2: seen in a real FreeCAD window, review, pull request. Not merged until the user says so.

## Log

- L1 (2026-12-25): Creymore in the forum: "Why does this need to be a workbench ? You just added a new panel, didnt you?". The user: "Y no podemos hacer sin workbench y mantener el boton ?". Proposed: no workbench, the button in every workbench by default, the rest in Tools, 0.3.0 in a PR not merged until approved, without a second button or lost settings for who already has it. The user: "SI". Known risk: the Addon Index asks addons to keep toolbars and menus in their own workbench; how it applies to one without a workbench is not known, and has not been asked yet.
- L2 (2026-12-25): the user, about the menu: "deberiamos agregar la config?". Yes: S8. Today the dialog opens only from the chat.
- L3 (2026-12-25): T1. The submenu is a group command, which FreeCAD shows as a submenu, so the fallback of S3 is not needed. Seen in a real FreeCAD 26.3 window with profiles of their own, those of S5 made by running 0.2.1 first: new profile, each case of S5 over two starts, hidden toolbar after a restart, S6 and the addon removed. Exception to S2 and S3: FreeCAD's empty `NoneWorkbench`, off by default, gets neither the button nor the menu; adding the toolbar there made FreeCAD save it as hidden on a new profile. If the user's own toolbar is still named MaxFCAgent and lacks the chat, the button shows in it: FreeCAD tells toolbars apart by name. Host suite: 1423 passed. FreeCAD suite: 1833 run, 5 skipped (no MaxProFrame in the profile). Bandit: no findings.
- L4 (2026-12-25): T2. PR #145, native review approved. Asked whether to publish 0.3.0 when CI passes or to try it first, the user: "publica". The version is raised in the same pull request.
- L5 (2026-12-25): one CI run failed in `test_fem_run`, which this work does not touch. The test's `alive` took a process that was being reaped (state X, after Z) for a living one, for an instant: it failed after 0.12 s of the 10 it may wait. Corrected in the test. The user, before the release: "luego del merge lo pruebo": 0.3.0 waits on `main` for their test.
