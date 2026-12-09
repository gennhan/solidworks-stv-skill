# SolidWorks MCP Server

This directory provides a local MCP Server exposing both CAD-free open-format tools and allowlisted SolidWorks COM automation tools. The MCP server shares the same capability registry (`capabilities.yaml`) and data contracts as CAD Studio, Skill, and CLI.

SolidWorks is a single-user Windows desktop COM application not suited for concurrent multi-client writes; therefore, this server defaults to `stdio` transport and serializes all SolidWorks operations behind an internal global lock.

In addition to `stdio`, pass `--transport streamable-http` to expose the same tools over HTTP for MCP clients on another machine (for example, a Linux agent driving SolidWorks on a Windows host). The global serialization lock remains active—connect only one client at a time.

## Requirements

- Windows 10/11 (not required when calling only `cadstudio_write_open_format`)
- Locally installed and licensed **SolidWorks 2024** (default for STV live modeling) or **SolidWorks 2026**; launch SolidWorks at least once after installation to complete COM registration
- Python 3.10+
- Python dependencies:

```powershell
pip install -r mcp-server\requirements.txt
```

## Startup

From the repository root:

```powershell
python mcp-server\server.py
```

Normally the MCP client spawns this command as a child process—no manual background daemon is needed.

## Tool Discovery Mode (Default)

By default (`SW_MCP_DISCOVERY=search`), `tools/list` exposes only 3 discovery entry points while all registered native tools (including the 12 `solidworks_live_*` STV tools) remain searchable and callable on demand.
Discovery mode trusts that the client has already obtained task-level user authorization and does not prompt per call on the server; switch to `SW_MCP_APPROVAL=server` for stricter local per-call approval. Verify initial list size via `python -m pytest -q tests/test_mcp_discovery_quality.py`.

| Entry Point | Purpose |
| --- | --- |
| `sw_search_tools` | Search candidate tools by English or Chinese CAD keywords; returns names, descriptions, scores, and side-effect levels without executing |
| `sw_describe_tool` | Return a tool's full input schema, side-effect level, and approval requirement |
| `sw_call_tool` | Execute a tool by name through policy checks and the configured approval mode |

Direct calls to hidden native tools still pass through the same gate; unknown tools are rejected.

Set `SW_MCP_DISCOVERY=full` to expose all named tools directly in `tools/list`. Both modes share the same execution checks across `stdio` and `--transport streamable-http`.

### Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `SW_MCP_DISCOVERY` | `search` | `search` = 3-tool discovery mode; `full` = expose all named tools |
| `SW_MCP_APPROVAL` | `auto` | `auto` (`task` in search mode, `client` in full mode); `task` (trust client task authorization); `server` (local per-call approval ledger); `client` (delegate per-tool prompts to client, full mode only); `elicit` (MCP elicitation); `off` (disable server approval) |
| `SW_MCP_APPROVAL_DIR` | `%LOCALAPPDATA%\SolidWorksMCP\approvals` | Approval ledger directory |
| `SW_API_LOOKUP_NETWORK` | `on` | Set `off` to disable official SolidWorks docs network lookup |
| `SW_API_LOOKUP_AUTO_INSTALL` | `on` | Set `off` to disable automatic dependency/help provisioning in API lookup |
| `SW_AUTO_INSTALL_DEPENDENCIES` | `on` | Set `off` to disable automatic COM dependency installation in preflight |

`solidworks_lookup_api` accepts `interface` + `member` or a natural-language `task`, verifying against local type libraries, API Help, and official docs. Results distinguish version evidence, source, and fetch timestamp and never substitute for live-machine verification. `solidworks_connect` and `solidworks_live_connect` support an explicit `version` year (default `2024` for live STV workflows) and verify the actual connected revision.

### Task Authorization & Optional Per-Call Approval

In default `task` mode, the client/user defines task scope; the MCP server still rejects unregistered tools, validates parameters, and serializes SolidWorks COM access.

For active-document write operations on saved files, you may pass `document_target` (`path` + SolidWorks `process_id`) to bind and verify the target document.

When `SW_MCP_APPROVAL=server` is explicitly enabled, blocked write operations return a request ID to approve locally via:

```powershell
python scripts\sw_mcp_approve.py list
python scripts\sw_mcp_approve.py approve <REQUEST_ID>
```

Approvals are bound to tool + parameter digest + server session + TTL (default 15 minutes) and are single-use. Request and grant ledgers each cap at 1,000 entries.

### Switching Back to Full Mode

Add environment variables to your MCP client configuration:

```jsonc
{
  "command": "python",
  "args": ["C:\\path\\to\\mcp-server\\server.py"],
  "env": { "SW_MCP_DISCOVERY": "full", "SW_MCP_APPROVAL": "client" }
}
```

### Protocol Validation

```powershell
python scripts\validate_mcp.py            # Validate both full and search modes
python scripts\validate_mcp.py --mode search
```

## HTTP Transport (`streamable-http`)

When the MCP client and SolidWorks run on different machines:

```powershell
python -m pip install uvicorn
$env:SW_MCP_TOKEN = "<replace-with-random-shared-secret>"
python mcp-server\server.py --transport streamable-http --host 0.0.0.0 --port 8000 `
  --allow-host "192.168.1.10:*" --output-root "C:\cad-output"
```

- Endpoint: `http://<host-ip>:8000/mcp`
- `--host` defaults to `127.0.0.1`; `--port` defaults to `8000` (also configurable via `SW_MCP_HOST` / `SW_MCP_PORT`)
- Non-loopback binding requires `SW_MCP_TOKEN` and explicit `--allow-host`
- Clients send `Authorization: Bearer <shared-secret>`; browser clients also require `--allow-origin`
- Always place a TLS reverse proxy or controlled tunnel in front when traversing untrusted networks

### Retrieving Previews & Delivery Artifacts

Files written under `--output-root` (or `SW_MCP_OUTPUT_ROOT`) attach `artifact_refs` with opaque `artifact_id`, `uri`, byte size, and SHA-256:

- Call `cadstudio_read_artifact` with `{"params":{"artifact_id":"<id>"}}` for inline PNG previews or chunked base64 reads (`as_preview: false`, `offset`, `max_bytes`).
- Use `resources/read` on `cad-artifact://delivery/...` URIs for raw binary files up to 8 MiB.

## Windows MCPB Extension

Desktop clients supporting MCPB (such as Claude Desktop) can import the published `SolidWorks-Automation-Skill-<version>.mcpb` bundle via **Install Extension...**.

The launcher looks for `uv` and prepares Python 3.12 from `uv.lock`. If `uv` is missing:

```powershell
winget install --id astral-sh.uv -e
```

Building locally from a Git checkout:

```powershell
$version = (Get-Content package.json -Raw | ConvertFrom-Json).version
python .\scripts\build_mcpb.py
python .\scripts\build_smithery_mcpb.py `
  ".\release-output\SolidWorks-Automation-Skill-$version.mcpb" `
  ".\release-output\SolidWorks-Automation-Skill-$version-smithery.mcpb" --repo-root .
```

## Multi-Client Auto-Registration

Register the SolidWorks MCP server automatically across Codex, Claude Code, Claude Desktop, Cursor, and Windsurf:

```powershell
powershell -ExecutionPolicy Bypass -File .\mcp-server\register_all_ai_mcp.ps1 -InstallDependencies
```

Target specific clients:

```powershell
powershell -ExecutionPolicy Bypass -File .\mcp-server\register_all_ai_mcp.ps1 -InstallDependencies -Clients codex,claude-code,cursor
```

Node.js equivalent:

```powershell
node .\mcp-server\register_all_ai_mcp.js --install-dependencies
```

## Manual Configuration

Replace the path with your local checkout path (for Antigravity, update `~/.gemini/antigravity/mcp_config.json`):

```json
{
  "mcpServers": {
    "solidworks-mcp": {
      "command": "D:\\path\\to\\solidworks-stv-skill\\.venv\\Scripts\\python.exe",
      "args": [
        "-B",
        "D:\\path\\to\\solidworks-stv-skill\\mcp-server\\server.py"
      ],
      "env": {
        "SW_MCP_DISCOVERY": "search",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1"
      }
    }
  }
}
```

## Exposed Tools

### Live STV 2026 Modeling & 2D Drawing Tools (SolidWorks 2024)

| Tool | Description | Modifies SolidWorks |
|---|---|---|
| `solidworks_live_connect` | Visible, silent SolidWorks 2024 attach with zombie/modal dialog diagnostics | Yes |
| `solidworks_live_plan_stv_layout` | Pure-Python A2/A3/A4 scale + safe view coordinates + `fit_lookup.py` ISO fits | No |
| `solidworks_live_create_ref_plane` | Create offset or angled reference planes in the active part | Yes |
| `solidworks_live_sketch_feature` | Multi-segment profile + extrude/cut/midplane/revolve/rib with Gate 1 & 2 health checks | Yes |
| `solidworks_live_cosmetic_thread` | SW2024-safe Cosmetic Thread on circular hole edge selected by 3D geometry | Yes |
| `solidworks_live_edge_feature` | Select edges by 3D geometry query and apply Fillet or Chamfer | Yes |
| `solidworks_live_apply_stv_material` | Apply material + STV `$PRPSHEET` properties + Gate 3 mass verification | Yes |
| `solidworks_live_new_stv_drawing` | Safe copy-open `A2/A3/A4 STV 2026.SLDDRW`, First-Angle, comma decimals, title block | Yes |
| `solidworks_live_add_stv_view` | Model/projected/section/aligned/slice/broken-out/rib-unhatch views + edge catalog | Yes |
| `solidworks_live_add_stv_annotations` | Batch native associative dimensions, STV tolerances, `Ra` symbols, technical notes | Yes |
| `solidworks_live_patch_drawing_annotation` | List or move drawing annotations incrementally (~2s) without rebuilding | Yes |
| `solidworks_live_export_and_audit_stv` | Save `.SLDDRW`, export PDF/PNG, run PyMuPDF collision & STV decimal-comma audit | Yes |

### Core SolidWorks & CAD Studio Tools

| Tool | Description | Modifies SolidWorks |
|---|---|---|
| `cadstudio_resolve_backend` | Select Python/C#/C++/SWBasic/OCCT backend from `capabilities.yaml` | No |
| `cadstudio_write_open_format` | Headless STEP/IGES/BREP/STL/OBJ/GLB/DXF/SVG/PDF/PNG writing with SHA-256 evidence | No |
| `cadstudio_build_dxf_preview_scene` | Read-only DXF conversion to `.scene.json` without overwriting existing files | No |
| `cadstudio_read_artifact` | Read verified artifact PNG preview or bounded binary chunk with SHA-256 check | No |
| `cadstudio_check_dfm` | Declarative DFM checks for machining, sheet metal, laser, 3D printing, and molding | No |
| `cadstudio_check_routing` | Neutral Routing endpoint, length, bend radius, collision, support, and BOM audit | No |
| `cadstudio_routing_preflight` | Probe SolidWorks Routing type library, add-in registration, and license evidence | No |
| `solidworks_addin_host_status` | Read-only status check of C# Add-in assembly, registry, and diagnostics | No |
| `solidworks_lookup_api` | Version-aware SolidWorks API verification against local typelib and official docs | Optional env install |
| `cadstudio_fea_preflight` / `prepare_fea` / `run_fea` / `run_fea_convergence` | CalculiX/Elmer solver probing, `.inp` generation, constrained solve, and mesh convergence | No |
| `cadstudio_review_advanced_geometry` / `create_ocp_loft` / `create_ocp_surface` | Constrained OCCT Loft/Sweep/Knit/Thicken with continuity sampling evidence | No |
| `solidworks_health_check` | Check Python dependencies, SolidWorks COM registration, and Motion typelib | No |
| `solidworks_connect` / `new_document` / `open_document` / `save_document` / `close_documents` | SolidWorks session and document lifecycle management | Yes (except connect) |
| `solidworks_create_basic_part` / `create_hole_feature` / `inspect_hole_features` | Basic solids, blind/through/counterbore/countersink/slot holes, and B-Rep verification | Yes (except inspect) |
| `solidworks_add_component` / `set_component_fixed` / `add_*_mate` / `interference_check` | Assembly placement, mates, and interference checks | Yes (except check) |
| `solidworks_set_appearance` / `export_active` / `batch_export_files` / `pack_and_go` | Appearance, multi-format export, and Pack and Go delivery | Yes |
| `solidworks_inspect_configurations` / `create_configuration` / `activate_configuration` / `update_dimension` / `set_custom_properties` | Configuration families, named dimensions, and custom properties | Yes (except inspect) |
| `solidworks_export_assembly_bom` / `review_active` / `generate_drawing` / `review_drawing` / `inspect_drawing` | BOM CSV, multi-view review, and structured drawing generation/audit | Yes (except inspect) |
| `solidworks_add_rotary_motor` / `inspect_motion_studies` / `validate_motion_study` | Motion Study rotary motor setup and delivery gating | Yes (except inspect/validate) |

## Design Principles

- No arbitrary Python or VBA execution tools are exposed over MCP.
- Headless/gating tools use the `cadstudio_` prefix; native SolidWorks tools use the `solidworks_` prefix.
- All COM calls execute serially behind a global lock to protect the desktop SolidWorks session.
- Structured error payloads include actionable remediation steps for agents.

## Native Round-Section Wire Sweep Tools

Five guarded experimental tools support native sweeps, STEP import, solid review/exclusion, and position-preserving component replacement. See [docs/native-wire-tools.md](../docs/native-wire-tools.md).
