# Runtime Configuration Template

`config/runtime.example.json` is an optional runtime configuration template for Golden workflows. Copy it to any location, customize as needed, and pass `--runtime-config <path>` to the runner script:

```bash
python tests/solidworks_golden_workflow.py \
  --case parallel_gripper_retention_travel \
  --output output/verify \
  --runs 1 \
  --runtime-config config/runtime.example.json
```

## Field Allowlist

Only the fields listed below are permitted. **Any unknown field is rejected (`BLOCKED`)** by design—this file cannot override the SolidWorks version, geometric tolerances, or review gates.

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `part_template` | string \| null | `null` | Part template `.prtdot`; `null` auto-detects from SolidWorks user preferences |
| `assembly_template` | string \| null | `null` | Assembly template `.asmdot`; accepted only by assembly workflows (`native_extension=SLDASM`) |
| `material_database` | string \| null | `null` | Material library `.sldmat`; `null` auto-detects from the installation directory |
| `connect_timeout_seconds` | int | `60` | SolidWorks connection timeout (`5..120`) |
| `cleanup_timeout_seconds` | int | `30` | Close and cleanup timeout (`5..60`) |

## Path Resolution Rules

- **Relative paths** resolve relative to the directory containing the config file.
- **Absolute paths** are used as-is.
- Any non-`null` template or material database path must exist on disk with a matching extension; otherwise the run immediately returns `BLOCKED` without silent fallback.

Default values are `null` ("auto-detect everything"), which works on any standard SolidWorks installation. Set explicit paths only when auto-detection fails.

## Example Configuration

```jsonc
{
  "part_template": "relative/to/this/file/templates/part.prtdot",
  "assembly_template": "C:\\ProgramData\\SolidWorks\\SOLIDWORKS 2024\\templates\\Assembly.ASMDOT",
  "material_database": "C:\\Program Files\\SOLIDWORKS Corp\\SOLIDWORKS\\lang\\english\\sldmaterials\\solidworks materials.sldmat",
  "connect_timeout_seconds": 90,
  "cleanup_timeout_seconds": 30
}
```

> Adjust the SolidWorks version directory (`SOLIDWORKS 2024` / `SOLIDWORKS 2026`) to match your local machine.

## Auto-Detection Fallback Order

| Item | Resolution Order |
| --- | --- |
| Templates | Explicit config value -> SolidWorks user preference default template |
| Material library | Explicit config value -> `lang/english/sldmaterials` -> `lang/chinese-simplified/sldmaterials` |
| Type libraries | Registry/shortcut discovery -> `SOLIDWORKS_TYPELIB_DIRS` -> common installation paths |

## Environment Variables

| Variable | Purpose |
| --- | --- |
| `SOLIDWORKS_TYPELIB_DIRS` | Explicit `os.pathsep`-delimited directories for type libraries and templates on non-standard installations |
| `CADSTUDIO_SOLVER_DIRS` | Explicit `os.pathsep`-delimited root directories for CalculiX (`ccx.exe`) |

These variables affect discovery order only and never alter geometry, tolerances, or acceptance gates.
