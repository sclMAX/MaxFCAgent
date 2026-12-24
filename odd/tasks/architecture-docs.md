# Architecture documentation as code

Creates the architecture documentation in `docs/`: map, C4, features, ADRs, security, operations and a generated tool catalog. It is on branch `docs/architecture`, which starts from `main` at `e2ad000`.

## Specs

S1. **User request, verbatim:** `/skill:architecture-docs init`. The user approved the proposed plan: "Plan completo (recomendado)".

S2. **Grounding.** Every statement names the file, symbol or command it comes from, and that code was read. No invented numbers or policy: an unknown is `TBD (owner: sclMAX)` plus a line under `## Open questions`. Anything deduced is written as `> Inferred: ...`.

S3. **Form.**
- English, plain and direct, like the existing docs. One fact in one place: link instead of copying.
- Front matter on every document: `title`, `owner: sclMAX`, `sources` (real repository paths or globs of the code described), `verified: e2ad000`, `status: current` (`draft` when the body is mostly TBD).
- Diagrams are fenced `mermaid` blocks with only `flowchart`, `sequenceDiagram`, `stateDiagram-v2`, `erDiagram` or `classDiagram`; one idea each, under 25 nodes, no emoji. In a `sequenceDiagram`, no `;` inside a message. Quote flowchart labels that hold punctuation.
- Templates: `/home/max/.gentle-shell/agent/git/github.com/ismaelosuna7824/gentle-architecture-docs/skills/architecture-docs/references/templates/`. Skip a file or section with no material.

S4. **Existing documents stay where they are.** `docs/chat.md`, `docs/notes.md`, `docs/security.md`, `docs/phase0-eval.md`, `docs/phase2-eval.md` and `docs/adr/0001-agent-api-v1.md` are linked, never copied, moved or deleted.

S5. **Features** (`docs/features/<name>/`, always a `README.md`; `data.md`, `states.md`, `flows.md` only where there is material): `tool-registry`, `bridge-mcp`, `chat`, `agent-providers`, `api-agent`, `workbench-tools`, `workbench-adapters`, `annotations`.

S6. **ADRs.** The user chose "Sí, como accepted (recomendado)" for the decisions that live only in `odd/tasks`: sandbox, keyring, MCP over HTTP, own API agent. Each cites its record in `odd/tasks`. Alternatives nobody discussed are not invented. File names:
- `docs/adr/0002-mcp-over-http-inside-freecad.md`
- `docs/adr/0003-sandbox-the-agent-process.md`
- `docs/adr/0004-api-keys-in-the-system-keyring.md`
- `docs/adr/0005-own-agent-for-api-models.md`

S7. **Distribution of the first release.** The user chose "Ambas": a tag and release on GitHub, and also the FreeCAD Addon Manager. There is no tag and no written procedure yet.

S8. **Platforms.** The user chose "Las tres" (Linux, Windows and macOS are officially supported): "Documento la falta de CI y de sandbox como brecha conocida". CI tests Linux x86_64 only.

S9. **Tool catalog.** `docs/api/tools.md` is generated from the registry by a small script, starts with the generated marker, and says how to regenerate it.

S10. **System documents:** `docs/README.md` (last), `docs/glossary.md`; `docs/architecture/`: `c4-context.md`, `c4-containers.md`, `deployment.md`, `nfr.md`; `docs/security/`: `auth.md`, `data-classification.md`, `threat-model.md`; `docs/operations/`: `local-setup.md`, `config.md`, `errors.md`, `deploy-and-rollback.md`, `runbooks/bridge-unreachable.md`, `runbooks/agent-does-not-start.md`.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 Features `tool-registry` and `bridge-mcp` | S2-S5 | Worker | |
| T2 Feature `chat` | S2-S5 | Worker | |
| T3 Features `agent-providers` and `api-agent` | S2-S5 | Worker | |
| T4 Features `workbench-tools`, `workbench-adapters`, `annotations` | S2-S5 | Worker | |
| T5 Tool catalog and its generator | S9 | Inline | |
| T6 Architecture documents | S2, S3, S7, S8, S10 | Inline | |
| T7 Security documents and ADRs 0002-0005 | S2-S4, S6, S10 | Worker | |
| T8 Operations documents | S2-S4, S7, S8, S10 | Worker | |
| T9 Glossary, index, front matter of the existing docs, `docs-check` clean | S1, S3, S4, S10 | Inline | |

## Log

L1: 2026-12-24. The user ran `/skill:architecture-docs init`. The parent proposed the plan and asked four questions. Answers, verbatim: "Plan completo (recomendado)"; ADRs "Sí, como accepted (recomendado)"; distribution "Ambas"; platforms "Las tres". No push and no pull request: those stay the user's decision.

L2: 2026-12-24. T5 and T6 done inline. `tools/dump_tools.py` writes `docs/api/tools.md` (385 core tools; adapters are left out because they depend on what is installed).

L3: Finding, not fixed here (documentation only): `os.getuid()` in `freecad/maxfcagent/bridge.py` (`bridge_file_path`, `write_bridge_file`) and `mcp/maxfcagent_mcp.py` does not exist on Windows, so by reading the code the bridge cannot start there with default settings. It contradicts S8 and is recorded in `docs/architecture/c4-context.md`.

L4: 2026-12-24. Another session switched the shared checkout to `feat/release-look`, and the commits of T5 and T6 landed there. They were moved to `docs/architecture`, that branch was put back at `e2ad000`, and the work goes on in the worktree `.worktrees/architecture-docs`. That session then committed `b95a6d9`, which rewrites `README.md`, adds `docs/development.md` and `odd/tasks/release-0.1.md`, and changes `package.xml` and `init_gui.py`. After both branches are merged, run `/skill:architecture-docs update`.

L5: 2026-12-24. T1-T4 done by four workers, documentation only. Their findings about the code are in the documents (`Findings`, `Known gaps`, `Open questions`). The findings 1-5 of `docs/features/chat/states.md` were reproduced with the host tests' fake agent; the rest come from reading the code.

L6: 2026-12-24. T7 done by a worker and read back by the parent. It corrected L3: on Windows `fallback_bridge_file` in `mcp/maxfcagent_mcp.py` runs on every read of the bridge file, so setting `MAXFCAGENT_BRIDGE_FILE` does not help. `docs/security.md` said that only Claude had been checked in the sandbox; the records show Codex (security-followups L7) and Antigravity (antigravity-keyring L5) too, so that sentence was corrected.

L7: 2026-12-24. T8 done by a worker and T9 inline. `docs-check`: 53 documents, no findings. The 52 Mermaid diagrams parse with `mermaid.parse`; nobody has looked at them drawn. Host suite in the worktree: 1355 tests, 5 skipped, OK. `docs/chat.md` said that the agent asks for its sign-in; no code of the chat sends ACP's sign-in request, so that line was corrected.

Commits: T1 `cd451d6`; T2 `3cc997e`; T3 `fae5f2d`; T4 `204a2b2`; T5 `0d85f3a`; T6 `839d10a`, `5adcb8f`; T7 `86131a5`; T8 and T9 in the two commits after it.

L8: 2026-12-24. The native review of the whole branch could not start (`lens_context_budget_exceeded`): the candidate is too large and has to be reviewed in parts. No review was created. `main` then had PR #134 (`feat/release-look`), so it was merged here and the ten documents it affected were checked again.
