---
name: solidworks-live-modeling
description: >-
  Live interactive 3D modeling and STV 2026 (TCVN/ISO) 2D engineering drawing directly on
  SolidWorks 2024 via Feature-Level MCP tools (solidworks_live_*). Use whenever the user asks
  to draw a part directly/live on SolidWorks ("vẽ trực tiếp trên SW", "vẽ live 3D", "dựng 3D
  và xuất bản vẽ 2D chuẩn STV"), reverse-model from a drawing image, or incrementally patch
  annotations on an open .SLDDRW without rebuilding from scratch.
---

# SolidWorks Live Modeling & STV 2026 2D Drawing Skill

Fast, deterministic, **4-Gate Live Workflow** targeting **SolidWorks 2024** (`Visible=True`, `UserControl=True`, document kept open + `ViewZoomtofit2()` after every milestone). Designed to finish a full mechanical part + STV A3 2D drawing in **~10–15 minutes (~15–20 turns)** instead of 60 minutes of monolithic throwaway scripts.

---

## Mandatory Engineering Standards (STV / TCVN / ISO)
1. **Standards**: Follow `standards/SKILL.md` (STV Mechanical Standard) — First-Angle Projection, `MMGS`, `ISO-MODIFIED`, **comma decimal separator** (`,`), `tangent edges` hidden (STV C10 B9), longitudinal ribs **unhatched** (STV C03 §4.5).
2. **Never Guess Tolerances**: Always resolve ISO fits (`H7`, `h6`, `k6`, etc.) via `solidworks_live_plan_stv_layout(fit_lookups=...)` or `python standards/scripts/fit_lookup.py <D> <cls> --json`.
3. **Company 2D Templates**: Use `A2 / A3 / A4 STV 2026.SLDDRW` via `solidworks_live_new_stv_drawing` (safe copy-before-open). Read pre-audited frame/title-block zones from `config/stv_templates_meta.json` — **never open a template copy just to measure coordinates**.
4. **Silent COM & No Full Rebuilds**: Never use `SetValues2(..., None)`. For minor 2D text/dimension adjustments, always use `solidworks_live_patch_drawing_annotation(action="move")` on the open `.SLDDRW` (~2 s) instead of recreating the drawing.

---

## The 4-Gate Live Workflow

### Gate 1 — Spec & Math Pre-Check (Before Touching SolidWorks)
1. Extract all key geometry from the user brief or drawing image into a concise structured spec:
   - Coordinate origin & principal axes, base solid (`Revolve` or `Extrude`), secondary bosses/ribs/slots, holes & threads, fillets/chamfers, material, and required 2D views + dimension list.
2. Call **`solidworks_live_plan_stv_layout`** (pure Python, instant) with expected `bbox_mm`, `paper_size` (`A2`/`A3`/`A4`), `num_views`, and `fit_lookups` to lock exact STV tolerances and verify sheet scale + safe view coordinates clear of the title block.
3. Call **`solidworks_live_connect`** (`version=2024`, `silent_mode=True`) to attach cleanly, surface any zombie `SLDWORKS.exe` processes or blocking modal dialogs, and ensure the SolidWorks 2024 window is visible.

### Gate 2 — Feature-Level Live 3D Modeling (Visible Step-by-Step)
Build feature-by-feature directly on screen using `solidworks_live_*` MCP tools (each call runs pure-Python contour validation before COM, rebuilds, zooms to fit, and returns `body_count`, `bbox_mm`, `unhealthy_features`):
1. Create a new part via `solidworks_new_document(doc_type="part")` (or operate on active part).
2. **Base Body**: Call **`solidworks_live_sketch_feature`** (`operation="revolve_boss"` or `"extrude_boss"`/`"extrude_midplane"`). Pass the entire closed profile (`line`, `arc`, `tangent_arc`, `circle`, `centerline`) in one call. Verify `body_count == 1` and `bbox_mm` matches Spec.
3. **Offset/Angled Planes**: Call **`solidworks_live_create_ref_plane`** when sketches sit on offset or tilted planes; set `use_model_coords=True` in `solidworks_live_sketch_feature` to transform 3D `[x, y, z]` mm points automatically via `IMathTransform`.
4. **Secondary Bosses, Ribs, Cuts & Holes**: Call **`solidworks_live_sketch_feature`** (`extrude_boss`, `extrude_cut`, `rib`) or `solidworks_create_hole_feature`.
5. **Cosmetic Threads**: Call **`solidworks_live_cosmetic_thread`** (SW2024-safe, prevents `Type mismatch -2147352571`).
6. **Fillets & Chamfers**: Call **`solidworks_live_edge_feature`** using 3D geometry queries (`curve_type`, `edge_radius_mm`, `x_mm/y_mm/z_mm`, `min_length_mm`).

### Gate 3 — Material, Mass & STV `$PRPSHEET` Gate
1. Save the part under its official drawing code (e.g., `output/LJT05.06.SLDPRT`) via `solidworks_save_document`.
2. Call **`solidworks_live_apply_stv_material`** to assign SolidWorks material and write `Description`, `Material`, `Weight` (`"SW-Mass@<filename>"`) for automatic title-block linking.
3. Verify `mass_kg`, `body_count == 1`, `unhealthy_features == []`.

### Gate 4 — 2-Pass Live STV 2D Drawing + Automated PyMuPDF Audit
1. **Pass 1 (Views & Batch Annotations)**:
   - Call **`solidworks_live_new_stv_drawing`** (`paper_size="A3"`, `scale` from Gate 1, title-block `$PRP` values).
   - Call **`solidworks_live_add_stv_view`** for each view (`model`, `projected`, `section` with `aligned=True` or `slice_only=True`, `broken_out`, `rib_unhatch`). Each call returns the visible **edge catalog** (`center_mm`, `radius_mm`, `mid_mm`) so you select edges deterministically.
   - Call **`solidworks_live_add_stv_annotations`** to place native associative dimensions (with `fit_class` + `nominal_mm` auto-resolved from STV), `Ra` surface roughness symbols, and Vietnamese technical notes in 1–2 calls.
2. **Pass 2 (Export, PyMuPDF Audit & Incremental Patch)**:
   - Call **`solidworks_live_export_and_audit_stv`** with `pdf_path`, `png_path` (`dpi=180`), and `expected_tokens`.
   - Inspect `audit`: check `missing_tokens`, `dot_decimal_warnings`, `zero_tol_warnings`, `overlaps`, `title_block_intrusions`, and `border_intrusions`.
   - If any annotation overlaps or intrudes, call **`solidworks_live_patch_drawing_annotation`** (`action="move"`, using `suggested_shift_mm`) right on the open `.SLDDRW`, then re-run `solidworks_live_export_and_audit_stv`.
   - Visually inspect the single high-res A3 PNG once before reporting completion. Keep both `.SLDPRT` and `.SLDDRW` open and zoomed to fit in SolidWorks 2024.

---

## Live MCP Tool Quick Reference (12 Tools)

| Stage | Tool Name | Purpose |
|---|---|---|
| Connect | `solidworks_live_connect` | Visible SW2024 attach, silent mode, zombie/modal dialog check |
| Gate 1 | `solidworks_live_plan_stv_layout` | Pure-Python A2/A3/A4 scale + view layout + `fit_lookup.py` |
| 3D Plane | `solidworks_live_create_ref_plane` | Offset or angled reference plane |
| 3D Feature | `solidworks_live_sketch_feature` | Multi-segment profile + extrude/cut/midplane/revolve/rib + Gate 1 & 2 |
| 3D Thread | `solidworks_live_cosmetic_thread` | SW2024-safe Cosmetic Thread on circular edge by geometry |
| 3D Finish | `solidworks_live_edge_feature` | Fillet or Chamfer selected by 3D geometry query |
| Gate 3 | `solidworks_live_apply_stv_material` | Material + STV `$PRPSHEET` properties + mass verification |
| 2D Init | `solidworks_live_new_stv_drawing` | Safe copy-open `A2/A3/A4 STV 2026`, First-Angle, comma decimals |
| 2D Views | `solidworks_live_add_stv_view` | Model/projected/section/aligned/slice/broken-out/rib-unhatch + edge catalog |
| 2D Dims | `solidworks_live_add_stv_annotations` | Batch native dimensions + STV fits + `Ra` roughness + technical notes |
| 2D Patch | `solidworks_live_patch_drawing_annotation` | List or move annotations incrementally on open `.SLDDRW` (~2 s) |
| Gate 4 | `solidworks_live_export_and_audit_stv` | Save `.SLDDRW`, export PDF/PNG, run `PyMuPDF` collision & STV audit |

> **Python Fallback Rule**: Only fall back to a Python script when a specialized SolidWorks API (e.g., complex 3D sweep/loft) is not yet covered by `solidworks_live_*` — and always import `sw_connect.connect_solidworks_live`, `sw_part`, and `sw_drawing_stv.STVDrawingBuilder` instead of re-implementing COM boilerplate.
