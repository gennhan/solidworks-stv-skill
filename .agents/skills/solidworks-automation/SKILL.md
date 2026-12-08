---
name: solidworks-automation
description: >-
  Main router for the SolidWorks CAD automation repository (STV Mechanical Standard / TCVN / ISO,
  SolidWorks 2024 COM automation, assemblies, Motion Study, DFM/FEA, headless OCCT open-format
  export, and specialized subskills). For live step-by-step 3D modeling and STV 2D drawings,
  prefer the dedicated solidworks-live-modeling skill.
---

# SolidWorks Automation (Antigravity Workspace Entry)

This skill connects Antigravity's native `.agents/skills/` discovery to the full repository skill matrix:

- **Live 3D Modeling & STV 2D Drawings (Recommended Default)**: Activate `solidworks-live-modeling` (`.agents/skills/solidworks-live-modeling/SKILL.md`).
- **Full Repository Skill & Capability Governance**: Read root `SKILL.md`, `capabilities.yaml`, and `SUBSKILLS.md`.
- **Mandatory Engineering Standards**: Read `references/tcvn_mechanical.md`, `references/stv-drawing-templates.md`, and `standards/SKILL.md`.
- **Pre-Audited STV Template Geometry**: Read `config/stv_templates_meta.json` and `standards/config/site.local.json`.
- **Specialized Subskills**:
  - `subskills/solidworks-vibecad/SKILL.md` — Natural language to parametric `design_plan.json`
  - `subskills/solidworks-fillet-chamfer-cnc/SKILL.md` — CNC brackets & multi-fillet/chamfer parts
  - `subskills/solidworks-threaded-holes/SKILL.md` — M3–M12 tapped & threaded holes
  - `subskills/solidworks-engineering-drawing/SKILL.md` — Engineering drawing review & GD&T packages
  - `subskills/autocad-automation/SKILL.md` — AutoCAD DWG/DXF 2D drafting
