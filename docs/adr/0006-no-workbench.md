---
title: 0006 — Add a toolbar and a menu instead of a workbench
owner: sclMAX
sources:
  - freecad/maxfcagent/init_gui.py
  - package.xml
verified: 566a882
status: current
---

# 0006. Add a toolbar and a menu instead of a workbench

- **Status:** accepted
- **Date:** 2026-12-25
- **Deciders:** sclMAX, project owner
- **Affects:** [chat](../features/chat/README.md), [bridge-mcp](../features/bridge-mcp/README.md), [annotations](../features/annotations/README.md)
- **Records:** [no-workbench.md](../../odd/tasks/no-workbench.md)

## Context

Up to 0.2.1 MaxFCAgent was a workbench with a menu and nothing else, plus a global toolbar written once in the user's parameters. A user of the [FreeCAD forum](https://forum.freecad.org/t/110364) asked why it had to be a workbench if it only adds a panel. The owner asked to drop the workbench and keep the button.

## Decision

- There is no MaxFCAgent workbench. `package.xml` declares the addon as `<other>` content.
- A [workbench manipulator](https://www.freecad.org/dev/academy/guides/manipulators/) adds the **MaxFCAgent** toolbar, with **Agent chat**, and the submenu **Tools > MaxFCAgent** to each workbench when it is activated. It writes nothing in the user's parameters.
- The submenu is a group command, `MaxFCAgent_Menu`. The commands in it keep their names, so the users' shortcuts stay.
- The global toolbar of earlier versions is dealt with once, at the first start: removed if it has a default set of commands, left alone if the user changed them. Whoever had hidden or deleted it gets the new one hidden.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep the workbench | It has no tools of its own to work with, and its menu is out of reach from the others |
| Keep the global toolbar in the user's parameters | It stays there, with a button that does nothing, after the addon is removed |
| The commands loose in **Tools** | Only needed if FreeCAD could not make the submenu, and it can |
| Fill the submenu with the manipulator | It can only add a command next to another one, so it cannot fill an empty submenu |

## Consequences

- **Good:** the button and every command are in all the workbenches, and go away with the addon.
- **Good:** FreeCAD keeps whether the toolbar is shown, as for any other.
- **Bad:** a manipulator that fails says so only in the report view.
- **Bad:** FreeCAD's empty workbench (`NoneWorkbench`, disabled by default) gets neither: it has no **Tools** menu, and it is the first one FreeCAD activates, before its window shows. A toolbar in it would be saved as hidden.
- **Bad:** a Python group command has no separators. MaxFCAgent turns an empty entry into one after the menu is made.
- **Open:** the FreeCAD Addon Index asks addons to keep toolbars and menus in their own workbench. How that applies to an addon without one is asked in the forum.
