---
title: Deployment
owner: sclMAX
sources:
  - .github/workflows/ci.yml
  - ci/**
  - package.xml
  - tools/freecad-dev.py
  - tools/freecadcmd-locked
verified: ad6c96c
status: current
---

# Deployment

MaxFCAgent has no servers to deploy. "Deployed" means that the addon folder is in FreeCAD's `Mod` folder on the user's computer.

```mermaid
flowchart LR
    dev["Developer"] -->|"push, pull request"| gh["GitHub repository"]
    gh --> host["CI: host suite<br/>Python 3.11"]
    gh --> fc["CI: FreeCAD 26.3 suite<br/>Linux x86_64"]
    gh -.->|"planned"| rel["GitHub Release"]
    gh -.->|"planned"| am["FreeCAD Addon Manager"]
    rel -.-> mod["User's FreeCAD Mod folder"]
    am -.-> mod
```

Dotted lines are decided but not built yet.

| Environment | Where it runs | FreeCAD | Profile |
|---|---|---|---|
| Development | The developer's computer, `python3 tools/freecad-dev.py` | 26.3 extracted in `.freecad-test/26.3/` | `.freecad-test/26.3-profile/`, apart from the user's |
| CI | GitHub Actions, `ubuntu-latest` | The AppImage pinned in `ci/targets.json` | The runner's |
| User | The user's computer | 26.3 or later | The user's |

## CI

`.github/workflows/ci.yml` runs on every push and pull request, with read-only permissions and no secrets.

| Job | What it proves | Skips |
|---|---|---|
| `host` | The code outside FreeCAD works on Python 3.11 | Tests that need FreeCAD skip here |
| `freecad` | The FreeCAD suite, then the host suite against a real FreeCAD, with MaxProFrame at a pinned commit | Any skip fails the job |

The `freecad` job stops after 30 minutes. It checks the AppImage's sha256 on every run, also when it comes from the cache. To move to another FreeCAD version, update all four fields of `ci/targets.json`.

CI builds and publishes nothing.

## Distribution

Decided by the project owner on 2026-12-24: the first release goes out both as a **GitHub Release** (tag and download) and through the **FreeCAD Addon Manager**. Neither exists yet: the repository has no tags and no release workflow. Until then the README tells users to add the repository to FreeCAD's Addon Manager by hand, as a custom repository on the branch `main`, so each merge to `main` can reach them. The steps are in [Deploy and rollback](../operations/deploy-and-rollback.md).

## Open questions

- What version number does the first release get? `package.xml` says `0.0.1`, and the MCP server reports its own `SERVER_VERSION`, `0.1.0`. (owner: sclMAX)
- Which files go into the download? The repository also holds `tests/`, `odd/`, `design/` and `ci/`. (owner: sclMAX)
- Will there be CI for Windows and macOS before they are announced as supported? See [Supported platforms](c4-context.md#supported-platforms). (owner: sclMAX)
