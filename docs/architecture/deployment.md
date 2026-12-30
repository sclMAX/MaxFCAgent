---
title: Deployment
owner: sclMAX
sources:
  - .github/workflows/ci.yml
  - bandit.yaml
  - ci/**
  - package.xml
  - tools/freecad-dev.py
  - tools/freecadcmd-locked
verified: 6479ff1
status: current
---

# Deployment

MaxFCAgent has no servers to deploy. "Deployed" means that the addon folder is in FreeCAD's `Mod` folder on the user's computer.

```mermaid
flowchart LR
    dev["Developer"] -->|"push, pull request"| gh["GitHub repository"]
    gh --> host["CI: host suite<br/>Python 3.11"]
    gh --> ban["CI: Bandit<br/>security check"]
    gh --> fc["CI: FreeCAD 26.3 suite<br/>Linux x86_64"]
    gh -->|"branch release, tag"| rel["GitHub Release"]
    gh -->|"branch release"| am["FreeCAD Addon Manager<br/>custom repository"]
    gh -.->|"planned"| idx["FreeCAD Addon Index"]
    rel --> mod["User's FreeCAD Mod folder"]
    am --> mod
    idx -.-> am
```

Dotted lines are decided but not built yet.

| Environment | Where it runs | FreeCAD | Profile |
|---|---|---|---|
| Development | The developer's computer, `python3 tools/freecad-dev.py` | 26.3 extracted in `.freecad-test/26.3/` | `.freecad-test/26.3-profile/`, apart from the user's |
| CI | GitHub Actions, `ubuntu-latest`; one job on `windows-latest` and `macos-latest` | The AppImage pinned in `ci/targets.json`; none on Windows and macOS | The runner's |
| User | The user's computer | 26.3 or later | The user's |

## CI

`.github/workflows/ci.yml` runs with read-only permissions and no secrets: what its changes need on a pull request into `main`; everything on a pull request into another branch, on `main`, `release` and the tags ([when and what](../development.md#ci)).

| Job | What it proves | Skips |
|---|---|---|
| `host-parts`, in 3 parts | The host suite on Python 3.11, against a real FreeCAD | Any skip fails the job |
| `host-other-systems`, on Windows and on macOS | The host suite on Python 3.11, without FreeCAD. It does not prove the window, the sign-in of an agent or the addon inside FreeCAD | Allowed: the tests that need FreeCAD, or a feature only Linux has, skip |
| `bandit` | Bandit 1.9.4 finds nothing, with the settings of `bandit.yaml` ([how to run it](../development.md#tests)). Any finding fails the job | Does not apply: it runs no tests |
| `freecad-parts`, in 4 parts | The FreeCAD suite, with MaxProFrame at a pinned commit | Any skip fails the job |

Each part stops after 15 minutes. One that uses FreeCAD checks the AppImage's sha256 on every run, also when it comes from the cache. To move to another FreeCAD version, update all four fields of `ci/targets.json`.

CI builds and publishes nothing.

## Distribution

Decided by the project owner on 2026-12-24: the first release goes out both as a **GitHub Release** (tag and download) and through the **FreeCAD Addon Manager**. Users get the branch `release`, never `main`: it holds the last published version, and each version has a tag and a GitHub release on it. Until the addon is in the index of the Addon Manager, the README tells users to add the repository there by hand, with that branch.

## Open questions

- Which files go into the download? The repository also holds `tests/`, `odd/`, `design/` and `ci/`. (owner: sclMAX)
- Will CI run FreeCAD on Windows and macOS before they are announced as supported? Today it runs only the host suite there. See [Supported platforms](c4-context.md#supported-platforms). (owner: sclMAX)
