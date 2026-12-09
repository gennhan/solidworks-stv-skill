# Examples

This directory contains runnable SolidWorks automation scripts and CAD-free data-driven examples, from basic parts to assemblies, engineering drawings, Motion Study, DFM, and FEA.

## Live SolidWorks Scripts

### `01_basic_part.py`
Create a basic part (cylinder): connect to SolidWorks, create a new part document, sketch a circle, extrude a boss, and save to `C:\temp\`.

### `02_complex_part.py`
Create a multi-feature part (rectangular plate with holes): multiple sketches, extruded cuts, chamfers, fillets, and face selection.

### `03_assembly.py`
Create an assembly from `C:\parts\base.sldprt` and `C:\parts\shaft.sldprt`, add Coincident and Concentric mates, and list components.

### `04_batch_export.py`
Batch-export `.sldprt` files from `C:\parts\` to STEP format with error handling.

### `05_drawing.py`
Create an engineering drawing from `C:\parts\mypart.sldprt` with standard 3-views, dimensions, notes, and PDF export.

### `06_friendly_api.py`
Use the high-level `SolidWorksSession` and `with sketch(...)` context manager to create, save, and export parts with minimal boilerplate.

### `07_motion_study_rotary_motor.py`
Add a 60 RPM constant-speed rotary motor to an existing fan assembly via Motion Study, calculate, and play back (requires an unlocked Concentric mate and floating impeller).

### `08_mini_fan_motion_assembly.py`
End-to-end stability benchmark: generates 4 parts (base, stand, bladed impeller, front guard), builds the assembly with mates, adds a 60 RPM Motion Study rotary motor, and exports a self-review report to `C:\temp\solidworks_mini_fan_demo\`.

---

## Data-Driven Examples (No SolidWorks Required)

These files run directly via the headless backend or CLI without SolidWorks installed:

| File | Purpose | Command |
|---|---|---|
| `part.cadstudio.json` | Minimal `NeutralCadDocument` (box + cylindrical boss + manufacturing metadata) | `python scripts\cad_studio.py write-open-format --input examples\part.cadstudio.json --out-dir output --formats cadstudio step stl` |
| `supplier-profile.json` | Supplier DFM capability profile (`cadstudio.dfm-profile` 1.0) | See `check-dfm` below |
| `fea_tetra_static.json` | Tetrahedral linear static FEA request | `python scripts\cad_studio.py prepare-fea --input examples\fea_tetra_static.json --out-dir output\fea` |
| `ocp_loft_adapter.json` | Constrained closed ruled Loft request for OCP | Consumed by `scripts/headless_cad_writer.py` |
| `weldment/coremark_hss1x1x16ga.json` | HSS rectangular weldment frame request | See header comments in file |
| `generate_fea_convergence_example.py` | Generate mesh convergence FEA case | `python examples\generate_fea_convergence_example.py` |

### `part.cadstudio.json` Schema Overview

```jsonc
{
  "documentId": "example-mounting-plate",   // Required, non-empty
  "units": "mm",
  "metadata": { "manufacturing": {
      "process": "machining",               // Used by check-dfm --process auto
      "material": "AL6061-T6",              // Required for DFM
      "wallThickness": 8                    // Required for DFM (in document units)
  }},
  "features": [                             // Required array
    { "id": "plate", "type": "box",      "operation": "add", "parameters": { "length": 60, "width": 40, "height": 8 } },
    { "id": "boss",  "type": "cylinder", "operation": "add", "parameters": { "radius": 8, "height": 14, "segments": 64 } }
  ]
}
```

The headless mesh backend supports `add` / `new` / `union` for `box` and `cylinder`; unsupported Boolean operations such as `subtract` return `blocked` with explicit `limitations`.

### DFM Check Example

```powershell
python scripts\cad_studio.py check-dfm `
  --input .\examples\part.cadstudio.json `
  --output .\output\dfm.json `
  --profile "$PWD\examples\supplier-profile.json"
```

> `--profile` requires an absolute path to an existing `.json` file (relative paths are rejected with `dfm_invalid_profile`).

Expected result: `review_required` (12 checks: 8 pass / 2 warning / 1 fail), intentionally demonstrating supplier profile constraint enforcement:

| Status | Check | Reason |
|---|---|---|
| fail | `profile_internal_corner_tooling` | Box internal corner radius is below `minimumInternalCornerRadius: 1.5` |
| warning | `machining_internal_corner_radius` | Model does not declare internal corner / tool radius |
| warning | `hole_diameter_inventory` | Sample contains no hole features |

---

## Running Live Examples

1. Install dependencies: `pip install -r requirements.txt`
2. Launch SolidWorks 2024 (or let the script start it)
3. Run a script: `python examples\01_basic_part.py`

## Troubleshooting

- **Cannot connect to SolidWorks**: Ensure SolidWorks is installed/running and Python bitness matches SolidWorks (64-bit).
- **Reference plane not found**: `scripts/sw_part.py` supports both English (`Front Plane`, `Top Plane`, `Right Plane`) and localized Chinese SolidWorks plane names.
- **Feature creation failed**: Check that the sketch is closed, dimensions use `mm()` (SolidWorks API uses meters), and entities are selected properly.

See [`references/troubleshooting.md`](../references/troubleshooting.md) for more details.
