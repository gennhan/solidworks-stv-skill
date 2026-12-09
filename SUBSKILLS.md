# SolidWorks Automation Subskill Matrix

This repository uses a "monorepo + multi-subskill" layout. The root skill `solidworks-automation` provides SolidWorks connection, document management, modeling APIs, export, self-review, and the MCP Server; domain-specific capabilities reside under `subskills/`, where each subskill is self-contained with its own `SKILL.md`, `README.md`, `manifest.yaml`, scripts, references, and examples.

This structure follows multi-skill repository conventions: the root README serves as the main entry point, installation guide, capability map, and invocation router, while each subskill owns a stable domain workflow.

## Skill Index

| Subskill | Status | Purpose | Entry Point |
|---|---|---|---|
| `solidworks-live-modeling` | stable | Live step-by-step 3D modeling + STV 2026 2D drawing directly on SolidWorks 2024 via `solidworks_live_*` MCP tools (4-Gate workflow, incremental patching, PyMuPDF audit) | `.agents/skills/solidworks-live-modeling/SKILL.md` |
| `solidworks-vibecad` | experimental | Natural language requirements -> parametric design plan, manufacturability rule checks, execution summary, review gates | `subskills/solidworks-vibecad/SKILL.md` |
| `solidworks-fillet-chamfer-cnc` | stable | CNC mounting brackets, parameter/collision pre-checks, semantic edge selection, bounded dimension fallback, holes/slots, and filleted pockets | `subskills/solidworks-fillet-chamfer-cnc/SKILL.md` |
| `solidworks-threaded-holes` | stable | M3-M12 threaded holes, tap drill holes, hole-edge Chamfers, thread properties, and STEP export | `subskills/solidworks-threaded-holes/SKILL.md` |
| `solidworks-engineering-drawing` | pilot | GB/T first-angle projection part/assembly drawings, dimension chains, hole tables, BOM, PDF/BMP evidence, and manufacturing delivery review | `subskills/solidworks-engineering-drawing/SKILL.md` |
| `autocad-automation` | stable | AutoCAD DWG/DXF 2D drafting, line-art vectorization, layer/text/dimension handling, export, and drawing self-checks | `subskills/autocad-automation/SKILL.md` |

## Recommended Routing

```text
Natural language requirements
  -> solidworks-vibecad
  -> Structured design_plan.json
  -> Route to specialized subskill by part type
  -> Connect solidworks-engineering-drawing for 2D drawings
  -> Execute SolidWorks COM via parent skill scripts/sw_*.py
  -> Review with sw_review.run_review()
```

## When to Use Which Subskill

### solidworks-vibecad

When the user says:

- "Parameterize this requirement"
- "Build a text-to-CAD workflow"
- "Codify domain knowledge base and prompt templates"
- "Don't model yet—produce a design plan first"

Use:

```text
subskills/solidworks-vibecad/SKILL.md
```

### solidworks-fillet-chamfer-cnc

When the user says:

- "CNC mounting bracket"
- "Connector block / bracket"
- "Many Fillets and Chamfers"
- "Weight-reduction pockets / straight slots / counterbore plate"

Use:

```text
subskills/solidworks-fillet-chamfer-cnc/SKILL.md
```

### solidworks-threaded-holes

When the user says:

- "M6 threaded hole"
- "Tapped hole"
- "Tap drill hole"
- "Hole Wizard / ThreadFeatureData / CosmeticThread"

Use:

```text
subskills/solidworks-threaded-holes/SKILL.md
```

### autocad-automation

When the user says:

- "Draw this in AutoCAD"
- "Generate/modify DWG or DXF"
- "Convert this line-art image into CAD"
- "Batch-check layers, text, blocks, and Xrefs"
- "Export native AutoCAD previews and review"

Use:

```text
subskills/autocad-automation/SKILL.md
```

### solidworks-engineering-drawing

When the user says:

- "Generate part drawing / assembly drawing / engineering drawing"
- "Create drawings per GB/T and first-angle projection"
- "Add dimension chains, hole tables, BOM, and title block"
- "Review whether an engineering drawing is ready for manufacturing delivery"

Use:

```text
subskills/solidworks-engineering-drawing/SKILL.md
```

This subskill can be linked on demand by the root skill, VibeCAD, hole/slot/CNC subskills, or the engineering orchestrator; other subskills do not need reverse dependencies on it.

Note: For standard "trace-image-to-CAD" final deliverables, keep only vectorized curves from the original image—do not retain hand-guessed outer contours, facial feature ovals, logo triangle lines, wave lines, placeholder text, or in-drawing review notes.

## Subskill Directory Convention

When adding a new subskill, maintain this layout:

```text
subskills/<skill-name>/
├── SKILL.md             # AI invocation entry point and workflow
├── README.md            # Human-readable overview
├── manifest.yaml        # Index metadata
├── scripts/             # Reusable automation scripts
├── references/          # Verified practices, pitfalls, and API notes
├── examples/            # Sample inputs/outputs
└── agents/              # Optional client-specific configuration
```

## Quality Gates

Every subskill must document:

- Applicable and non-applicable scenarios.
- Which parent-skill `scripts/sw_*.py` modules are recommended.
- Stable strategies and fallback strategies for SolidWorks APIs.
- Output files and review requirements.
- Newly encountered pitfalls must be recorded under `references/`.
