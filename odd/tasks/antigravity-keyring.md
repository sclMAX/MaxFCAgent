# Antigravity in the sandbox: keyring sign-in and its working state

Antigravity's chat session fails inside the bwrap sandbox. Fix its sign-in through a filtered D-Bus proxy and undo the
read-only bind over its working state that `security-followups` (PR #115) added. Branch `fix/antigravity-keyring` from main `1ad9124`.

## Specs

- S1: The user's report (screenshot): Antigravity in the chat, sandbox on, shows "⚠ session/new failed: Authentication required (-32000)". With the fix, a sandboxed Antigravity session signs in and becomes ready.
- S2: The user chose "Proxy D-Bus solo del keyring (Recomendado)": "xdg-dbus-proxy (ya instalado) le deja ver únicamente org.freedesktop.secrets, sin systemd ni el resto del bus. Contra: el agente podría leer cualquier secreto del keyring desbloqueado, no solo el suyo. Solo para Antigravity."
  - Refined: for the antigravity provider only, with the sandbox on, the chat starts `xdg-dbus-proxy <session bus address> <socket> --filter --talk=org.freedesktop.secrets` outside the sandbox and binds its socket at `$XDG_RUNTIME_DIR/bus` inside. The proxy stops when the agent session ends (and when FreeCAD exits: `--fd`). Other names (for example `org.freedesktop.systemd1`) stay unreachable. Without `xdg-dbus-proxy` or a session bus, Antigravity starts as today and the chat says why it may not sign in.
- S3: Regression from PR #115: `~/.gemini/antigravity-cli` is bound read-only as a whole, but it holds Antigravity's working state (`brain/`, conversations, databases, logs): "mkdir /home/max/.gemini/antigravity-cli/brain/...: read-only file system". Only its config stays read-only: `settings.json`, `mcp_config.json`, `plugins`, `skills`, `mcp`, `bin`, and `builtin` (L5: it holds built-in plugins with JavaScript that runs outside the sandbox).

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1-S3 | worker: `chat/sandbox.py`, controller cleanup hook, tests | cb5649a, correction round next commit |
| T2 | S1-S3 | inline: docs, translations, probe + GUI check, verify, review, PR | |

## Log

- L1: User report: a screenshot of the chat with Antigravity: "Iniciando el agente: /home/max/.local/bin/agy acp ...", the sandbox line, then "⚠ session/new failed: Authentication required (-32000)".
- L2: Reproduced with a probe that builds the chat's sandbox argv (`sandbox.prepare`): without the sandbox session/new is ok; with it "Authentication required" (agy stderr: "Silent sign-in failed"), also with `antigravity-cli` writable. Binding the real session bus makes it sign in. agy reads its token from the keyring (log: "ChainedAuth: authenticated via keyring"); the sandbox hides `$XDG_RUNTIME_DIR` (the bus) since PR #114. A probe with `xdg-dbus-proxy --filter --talk=org.freedesktop.secrets` bound at `$XDG_RUNTIME_DIR/bus` and the chat's environment (no `DBUS_SESSION_BUS_ADDRESS`) signed in; `busctl --user call org.freedesktop.systemd1 ...` through it failed with ServiceUnknown; the proxy exited when its `--fd` closed (it warned "Can't write to sync socket" with a pipe: use a socketpair, it writes when ready).
- L3: User chose S2's option after being told the full bus would allow `systemd-run --user` (an escape).
- L4: T1 (worker): `prepare`/`for_chat` return `(argv, line, stop)`; for antigravity with the sandbox on, `xdg-dbus-proxy --fd` (socketpair, 5 s ready wait) in a 0700 `maxfcagent-dbus-*` folder under `$XDG_RUNTIME_DIR`, bound at `$XDG_RUNTIME_DIR/bus`; controller calls `stop` in `_drop_process`. CI installs xdg-dbus-proxy and dbus-daemon and runs the freecad job's host suite under dbus-run-session. 4 new strings translated es/pt. Host 853 OK, 0 skipped. Real probe through `sandbox.prepare` + agy: session/new ok, no read-only errors, proxy and folder gone after `stop`.
- L5: Native review review-431fd09280e24acb approved with advisories R1-001, R3-001..R3-004, R4 (stale bus address). Verify: S1 met (real GUI: Antigravity "Session ready.", answered "OK"), S2 met (systemd, portals, Notifications, BecomeMonitor, eavesdrop, RequestName all refused; ListNames shows only the bus driver and org.freedesktop.secrets' owner), S3 met; F1: `antigravity-cli/builtin/` is writable and holds plugins agy runs outside the sandbox -> added to the read-only list. A1: through the keyring daemon's unique name other interfaces of that daemon (KWallet compat, quit) are reachable -> documented. A3 empty folder after a crash, A4 up to 5 s GUI block on a hung proxy.
- L6: Correction round (worker): F1 builtin read-only; R3-001 all proxy start failures cleaned up; R3-002/A3 empty leftover `maxfcagent-dbus-*` folders removed at start (residual: could remove a second FreeCAD's brand-new empty folder in the instant before its proxy binds; it then shows the existing ChatError); R4 a stale `unix:path=` bus address falls back; R3-003 regression test; two real-bus tests (driver escapes refused, proxy exits when its fd holder is killed). Host 860 OK, 0 skipped. Not changed: R1-001 (missing config entries can be created, documented limit), R3-004 (secrets allowance proven only by the real GUI check), A4.
