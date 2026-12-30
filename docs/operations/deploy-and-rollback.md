---
title: Deploy and rollback
owner: sclMAX
sources:
  - package.xml
  - .github/workflows/ci.yml
  - freecad/maxfcagent/__init__.py
  - freecad/maxfcagent/chat/providers.py
  - mcp/maxfcagent_mcp.py
verified: 6479ff1
status: draft
---

# Deploy and rollback

How a version reaches the users, what the FreeCAD Addon Index asks for, and what is still to decide.

"Deploying" means that users can get the addon folder: see [Deployment](../architecture/deployment.md).

## What is decided

The first release goes out both ways (project owner, 2026-12-24): a tag and a release on GitHub, and the FreeCAD Addon Manager.

## What exists

| Piece | State |
|---|---|
| Version | `package.xml` has `<version>` 1.0.1 and `<date>` 2026-12-30 |
| The same version in the code | `__version__` 1.0.1 in `freecad/maxfcagent/__init__.py`. `tests/host/test_package.py` keeps it, `package.xml` and `CHANGELOG.md` equal |
| Another version | The MCP server reports its own `SERVER_VERSION`, also 1.0.1 today, in `mcp/maxfcagent_mcp.py` |
| Minimum FreeCAD | `<freecadmin>` 26.3.0 in `package.xml` |
| Repository address | On `release`, `package.xml` names the branch `release`; on `main`, `main`. The index asks that it names the branch the file is on. The README tells users to install from `release` as a custom repository |
| Tags and GitHub releases | `v0.1.0`, `v0.2.0`, `v0.2.1` and `v0.3.0`, betas, and `v1.0.0`, the first stable one, and `v1.0.1`, on `release`. No workflow makes a release |
| CI | `.github/workflows/ci.yml` tests what each pull request into `main` changes, and everything on a pull request into another branch, on `main`, `release` and the tags, on Linux x86_64, and checks its security with Bandit. On Windows and macOS it runs only the host suite, without FreeCAD. It publishes nothing |
| Build step | None. The compiled translations are in the repository, because the Addon Manager installs from Git (`odd/tasks/i18n-es-pt.md`) |

## What the Addon Index asks for

This is a summary of `odd/tasks/release-0.1.md`. That file names the pages of the index it was taken from, read on 2026-12-24, and what the addon already meets.

Not met yet when it was read, with what has changed since:

| Gap | What is asked |
|---|---|
| G1 | Done: consent inside FreeCAD, for each remote AI service, before anything is sent to it |
| G2 | Done: no remote service selected by default. The user picks the agent, and nothing connects by itself |
| G3 | Done: approval for tools that read or write files at paths the model chooses. FreeCAD asks for each folder, in each chat |
| G4 | Not met, by the owner's decision: commands, toolbars and menus only in the addon's own workbench. From 0.3.0 the addon has none, and its button and menu show in all of them ([ADR 0006](../adr/0006-no-workbench.md)). |
| G5 | Done: a warning inside FreeCAD, when the bridge starts, about what connected agents can do |
| G6 | A repository at least 30 days old, which that file dates to 2027-01-12, and evidence of tests by users |
| G7 | Done: a `release` branch for the index to follow, with `<version>` and `<date>` raised at each release and the `branch` of the repository URL naming it |
| G8 | Done: the GitHub topics `freecad` and `addon` |

G7 is a recommendation of the index ("Best Practices" in its [Qualities](https://github.com/FreeCAD/Addon-Academy/blob/main/Source/Topics/Addon-Index/Index/Qualities.md) page, read on 2026-12-24). What it requires is that the `branch` in `package.xml` names the branch the file is on.

After that, the addition is asked for with an "Addon - Addition" issue in the `FreeCAD/Addons` repository on GitHub.

## Release

The steps of `v0.1.0`, the first one:

1. On `main`: raise `<version>` and `<date>` in `package.xml`, `__version__`, and add the version to `CHANGELOG.md`. A test keeps them equal. Raise `SERVER_VERSION` too, which no test checks.
2. Merge `main` into the branch `release`. There, `package.xml` keeps `branch="release"`: it is the only difference between the two.
3. Push `release`, and wait for the CI jobs.
4. Make the tag `v<version>` on that commit, and publish the GitHub release from it.

Nothing goes to `release` before it is a new version: users get each push to it.

## Verify

There is no verification procedure for a release. These checks exist today:

1. **Before:** the CI jobs pass on the commit. A test that skips fails its job, except in the jobs of Windows and macOS.
2. **After installing it:** choose **Tools > MaxFCAgent > Start agent bridge**. The report view prints the path of the bridge file, and the `version` field of that file is the installed `__version__`. The file also holds a secret token: do not share it.

What to check by hand, on which systems and by whom: TBD (owner: sclMAX). CI runs the addon inside FreeCAD on Linux x86_64 only, and nobody has tried the addon on a real Windows or macOS.

## Roll back

There is no procedure. What is certain from the code:

- **The addon is only its folder.** It has no database and no migration step.
- **A user's data is outside that folder**, so replacing the folder does not touch it: the preferences are in FreeCAD's user parameters, the installed agents in `<FreeCAD user data dir>/MaxFCAgent/agents`, the API keys in the system keyring, and the session folders in `~/MaxFCAgent`.
- **A copy linked to a Git checkout**, as `tools/freecad-dev.py` makes, goes back by checking out the earlier commit and restarting FreeCAD.

Not known:

- **Preferences written by a newer version** and read by an older one. Nothing in them says which version wrote them, and no test covers it.
- **Documents saved with a newer version.** No test covers opening them with an older one.

### For the maintainer

How to withdraw a bad release (a new version, moving the `release` branch back, deleting the GitHub release): TBD (owner: sclMAX).

## Open questions

- Which of the gaps left will be done, and when? TBD (owner: sclMAX)
- Will a workflow make the releases? TBD (owner: sclMAX)
- What does the GitHub release contain: only Git's source archive, or a package without `tests/`, `odd/` and `design/`? TBD (owner: sclMAX)
- Should the MCP server report the version of the addon? TBD (owner: sclMAX)
- How does a user of the Addon Manager, or of the GitHub release, go back to an earlier version? TBD (owner: sclMAX)
