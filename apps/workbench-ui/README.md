# CAD Studio Desktop Workbench

Official React + Tauri desktop client for **CAD Studio**.

## Design Direction

Light desktop engineering workbench with floating appearance controls, local wallpaper import, right-hand Inspector panel, explicit P0 delivery gates, and executable automation workflows.

Two runtime modes are supported:

- **Vite browser preview** for fast UI iteration.
- **Tauri desktop app** for building native Windows `.exe` binaries.

## Key Capabilities

- Appearance popover supporting local image, GIF, and video wallpapers with brightness, blur, and vignette controls.
- Persistent local settings remembering active/recent wallpapers and recently imported model paths.
- Local automation queue persisting CAD creation, model import, and delivery-package jobs as JSON.
- Agent Bridge converting visual job configuration into Codex, Claude Code, Gemini CLI, or OpenCode tasks.
- CC Switch integration reading local SQLite/JSON route config without reading or displaying API keys.
- Auto-selection mode inferring task type, manufacturing process, material, formats, and checks when unspecified.
- Policy Gate requiring explicit approval before high-risk tasks execute.
- Artifact Ledger tracking file existence, size, SHA-256, and current-run freshness.
- Embedded Python worker start/stop controls, PID display, Worker Health heartbeats, and Reviewer Gate.
- Local-first mechanical engineering knowledge base with optional HTTPS Cloud RAG (explicitly approved only; token read from environment variables).
- Project search, archive/restore, duplicate, delete, and terminal job history cleanup (metadata only—CAD deliverables on disk are never deleted).

For complete user instructions, see [CAD Studio User Manual](../../docs/CAD_STUDIO_USER_MANUAL.md).

## Development & Build Commands

```powershell
cd apps\workbench-ui
npm install          # Install dependencies
npm run dev          # Vite browser preview
npm run desktop:dev  # Tauri desktop dev mode
npm run build        # Build web assets
npm run desktop:build   # Build standalone .exe
npm run desktop:bundle  # Build Windows installer
```

Built desktop executable output:

```text
apps\workbench-ui\src-tauri\target\release\cad-studio.exe
```

## Local Automation Queue

Protocol specification: `apps\workbench-ui\docs\automation-queue-protocol.md`

Desktop jobs are stored under the Tauri app data `queue` directory. Run the Python worker manually:

```powershell
python -m apps.desktop.cad_workbench.queue_worker --queue-dir "<queue-dir>"
python -m apps.desktop.cad_workbench.queue_worker --watch --queue-dir "<queue-dir>"
```

Production desktop builds use the unified Agent handler (mock handlers require `--enable-mock` and are strictly for queue protocol development):

```powershell
python -m apps.desktop.cad_workbench.queue_worker --watch --enable-codex --queue-dir "<queue-dir>"
```

### Agent Bridge Boundaries

- **UI**: Collects visual configuration, engineering rules, target outputs, and prompt preview.
- **Queue**: Persists jobs as JSON with `.lock`, leases, stale recovery, quarantine, Worker Health, Artifact Ledger, and Reviewer Gate.
- **Worker**: Validates jobs, enforces Policy Gate, constrains workspaces/output paths, and invokes the configured Agent CLI.
- **Agent**: Executes skills, drives local CAD, runs verification, and returns structured results.

High-risk capabilities (`git push`, `danger-full-access`, CAD macros, external network, cross-workspace writes, file deletion) transition to `approval_required` until explicitly approved in the UI.

Enterprise control-plane documentation: `docs\agent-framework\enterprise-agent-control-plane.md`.
