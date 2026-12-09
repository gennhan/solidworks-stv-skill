# `tests/` Directory Guide

This directory contains two distinct categories of tests with different execution models and evidence levels:

| Category | Naming | Collected by `pytest` | Requires Live CAD | Evidence Scope |
| --- | --- | --- | --- | --- |
| Unit / contract tests | `test_*.py` | Yes (`testpaths = ["tests"]` in `pyproject.toml`) | No | Offline regression (runs in CI) |
| Live CAD regression scripts | Other `*.py` (`__main__`) | No | Yes | Local Windows machine with licensed CAD only |

```bash
# Offline regression suite (run by hosted CI)
python -m pytest -q

# Live CAD regression script (manual execution only)
python tests/solidworks_golden_workflow.py --case mounting_bracket --output output/run --runs 1
```

---

## Live Regression Scripts

Common prerequisites (unless noted otherwise):

- Windows 10/11 x64 + licensed SolidWorks (2024 / 2026)
- `python -m pip install -r requirements.txt`
- `python scripts/cad_doctor.py` shows `installations.solidworks.registered = true`
- Scripts manage their own SolidWorks session; close other COM clients beforehand

### Golden Acceptance Workflows

| Script | Purpose | Extra Prerequisite | Est. Time |
| --- | --- | --- | --- |
| `solidworks_golden_workflow.py` | Unified Golden runner (`--case`, `--runs 1..5`, `--expected-terminal completed\|blocked`) | `--expected-terminal blocked` requires `--runs 5` | 6–50 min/run |
| `solidworks_golden_mounting_bracket_2026.py` | Mounting plate + 4×Ø7 through holes, dimension/volume verification | — | 6–15 min/run |
| `solidworks_golden_parallel_gripper_2026.py` | Two-finger parallel gripper assembly, mates & DOF verification | — | 10–30 min/run |
| `solidworks_golden_gripper_travel_2026.py` | Mechanical retention + 3×3 static travel + injected over-travel interference | — | 6–40 min/run |

### Modeling & Delivery Regressions

| Script | Purpose | Extra Prerequisite | Est. Time |
| --- | --- | --- | --- |
| `solidworks_add_component_regression.py` | Assembly component insertion & positioning | — | 1–3 min |
| `solidworks_appearance_regression.py` | Appearance/material assignment & readback | — | 1–3 min |
| `solidworks_configuration_family_regression.py` | Configuration family & design table checks | — | 2–5 min |
| `solidworks_model_health_regression.py` | Rebuild and feature health diagnostics | — | 1–2 min |
| `solidworks_sheet_metal_regression.py` | Sheet metal modeling & flat-pattern export | — | 2–5 min |
| `solidworks_sketch_selection_regression.py` | Semantic sketch edge/face selection | — | 1–3 min |
| `solidworks_spur_gear_regression.py` | Standard external involute spur gear solid | — | 1–3 min |
| `solidworks_sprocket_live.py` | Approximate roller sprocket solid, bore & reopen | — | 1–3 min |
| `solidworks_rename_copy_live.py` | Property rename preview & standalone part copy | — | 1–3 min |
| `solidworks_nested_mate_probe.py` / `solidworks_assembly_copy_live.py` | Two-level assembly copy with mate preservation | Run `nested_mate_probe.py` first, pass output path via `--root` | 2–5 min |
| `solidworks_spring_live.py` | Open-end helical spring solid, hand readback & reopen | — | 1–3 min |
| `solidworks_weldment_regression.py` | Weldment frame & cut list CSV | — | 2–5 min |
| `solidworks_week3_delivery_regression.py` | Multi-capability delivery pipeline | — | 5–15 min |
| `solidworks_week4_drawing_regression.py` | Engineering drawing + BOM | Requires A3 sheet format (`*.slddrt`) | 5–15 min |
| `solidworks_drawing_version_matrix.py` | Cross-version drawing matrix | Multiple SolidWorks versions | 10–30 min |
| `solidworks_loadfile4_import_regression.py` | External CAD import via `LoadFile4` | STEP/IGES input file | 2–5 min |
| `solidworks_pack_worker_regression.py` | Pack and Go packaging | — | 2–5 min |
| `solidworks_reliability_b_regression.py` | Scheme B state & recovery regression | — | 5–15 min |
| `solidworks_addin_host_regression.py` | C# Add-in host & 37 COM callbacks | Build `dotnet/` Add-in DLL first | 3–8 min |
| `cad_studio_weekly_regression.py` | CAD Studio CLI weekly orchestration | — | 5–15 min |
| `live_smoke_new_tools.py` | Per-tool live smoke checks | — | 3–10 min |

### AutoCAD & CalculiX (FEA)

| Script | Purpose | Extra Prerequisite | Est. Time |
| --- | --- | --- | --- |
| `autocad_week4_drawing_regression.py` | DWG drafting, layers, dimensions, previews | AutoCAD 2024 + .NET plugin | 5–15 min |
| `calculix_nonlinear_regression.py` | Nonlinear static FEA solve & audit | `ccx.exe` (`CADSTUDIO_SOLVER_DIRS`) | 2–10 min |
| `calculix_nonlinear_convergence_regression.py` | Mesh convergence sequence | Same as above | 5–20 min |

### MCP Native Wire Sweep (One-Off Manual Acceptance)

`manual_native_wire_2026.py` validates SW2026 native wire sweep tools through the MCP server. Close all running SolidWorks instances beforehand and pass `<repo-root>` and a non-existent output directory:

```powershell
python tests\manual_native_wire_2026.py "$PWD" "$PWD\output\native-wire-$(Get-Date -Format yyyyMMddHHmm)"
```

---

## Relationship to CI

| Job | Runner | Required Check | Scope |
| --- | --- | --- | --- |
| `test-and-build` (`windows-release.yml`) | GitHub-hosted `windows-2022` | **Yes** | Governance tests + `pytest` + offline evals + frontend/Rust build + release contract |
| `authorize` / `cad-regression` (`windows-cad-regression.yml`) | `ubuntu-24.04` + `[self-hosted, Windows, CAD]` | **No** (manual `workflow_dispatch`) | Governance admission + live CAD Golden |

## Reporting Boundaries

- A green `pytest` run verifies offline logic only—it does **not** prove live SolidWorks execution.
- A passing live script verifies the **local** machine only—it does **not** guarantee cross-machine deployment.
- Neither equals remote live-CAD CI; report each layer separately.
