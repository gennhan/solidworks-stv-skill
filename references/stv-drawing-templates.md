# STV 2026 Standard 2D Drawing Templates (A2, A3, A4)

This skill uses the company's standardized SolidWorks 2D drawing templates (`A2`, `A3`, `A4`) configured in `standards/config/site.local.json` and stored at:

```text
D:\Antigravity\CAD-CAM-CAE\Template\Template Solidworks\
├── A2 STV 2026.SLDDRW
├── A3 STV 2026.SLDDRW
└── A4 STV 2026.SLDDRW
```

> **Priority rule (STV Mechanical Standard):** Company template → functional requirement → STV Mechanical Standard (`standards/SKILL.md`) → SolidWorks defaults. Never modify or overwrite the original template files in `D:\Antigravity\CAD-CAM-CAE\Template\Template Solidworks\`.

---

## 1. Verified Template Matrix (SolidWorks 2024 COM Audit)

| Paper Size | Template File | Sheet Size (mm) | Orientation | Projection | Drafting Standard | Default Sheet Scale | Title Block Area (mm, bottom-right) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A2** | `A2 STV 2026.SLDDRW` | `594 × 420` | Landscape | First Angle | `ISO-MODIFIED` (`ISO`) | `1:10` | `X: 449..589, Y: 10..64` (~`140 × 58`) |
| **A3** | `A3 STV 2026.SLDDRW` | `420 × 297` | Landscape | First Angle | `ISO-MODIFIED` (`ISO`) | `1:5` | `X: 275..415, Y: 10..64` (~`140 × 58`) |
| **A4** | `A4 STV 2026.SLDDRW` | `297 × 210` | Landscape | First Angle | `ISO-MODIFIED` (`ISO`) | `1:20` | `X: 152..292, Y: 10..64` (~`140 × 58`) |

- All 3 templates open cleanly in SolidWorks 2024 (`0` errors, `0` warnings) with trailing zeros removed on linear and angular dimensions (`swDimRemoveTrailingZeroes = 2`).
- Adjust the sheet scale (`sheet.SetScale(num, den, False, False)`) to a preferred STV/ISO scale (`standards/references/C_trinh-bay-ban-ve/C02_ti-le-net-ve-chu-viet.md`) fitting the model views cleanly outside the `140 × 58 mm` bottom-right title block.

---

## 2. Title Block Custom Property Mapping (`STV / Mechanical`)

### 2.1 Model Properties (`$PRPSHEET` — set on the `.SLDPRT` / `.SLDASM`)

| Title Block Cell | Sheet Format Link | Required Model Property |
| :--- | :--- | :--- |
| **Mã bản vẽ** (Drawing No.) | `$PRPSHEET:"SW-File Name(File Name)"` | Model filename (save part/assembly with official drawing code) |
| **Tên bản vẽ** (Part/Assembly Title) | `$PRPSHEET:"Description"` | `Description` |
| **Vật liệu** (Material) | `$PRPSHEET:"Material"` | `Material` (prefer `"SW-Material@<part>.SLDPRT"` or exact material designation per STV `F01` / `C08 §5`) |
| **Khối lượng** (Weight, unit `Kg`) | `$PRPSHEET:"Weight"` | `Weight` (prefer `"SW-Mass@<part>.SLDPRT"` linked in kg) |

### 2.2 Drawing Properties (`$PRP` — set on the `.SLDDRW`)

| Title Block Cell | Drawing Custom Property | Notes |
| :--- | :--- | :--- |
| **Khổ giấy** (Sheet Size) | `SW-Sheet Format Size(Sheet Format Size)` | Automatic (`A2` / `A3` / `A4`) |
| **Tỉ lệ** (Scale) | `SW-Sheet Scale(Sheet Scale)` | Automatic from sheet scale |
| **Độ nhám** (Surface Roughness) | `Độ Nhám 0`, `Độ Nhám 1`, `Độ Nhám 2`, `Độ Nhám 3`, `Độ Nhám 4` | Note: on `A3`/`A4` the custom property key is `"Độ nhám 4"` (lowercase `nhám`) while the note links `$PRP:"Độ Nhám 4"` — SolidWorks property lookup is case-insensitive, verify after rebuild. |
| **Vát cạnh** (Default Chamfer) | `Vát cạnh` | Default `0.5` |
| **Revision & Sign-off** | `Rev 1`, `Ngày 1`, `Mô Tả 1`, `Thiết Kế 1`, `Kiểm tra 1`, `Xác nhận 1` | On `A4 STV 2026.SLDDRW`, designer/checker/approver cells are static text unless edited in sheet format. |

---

## 3. Safe Programmatic Usage (Copy-Before-Open)

Because `A2/A3/A4 STV 2026.SLDDRW` are native `.SLDDRW` template files (not `.drwdot`), **never** pass them directly to `sw.NewDocument()` and **never** save over the template directory. Use the verified helpers in `scripts/sw_connect.py` and `scripts/sw_session.py`:

```python
from sw_session import SolidWorksSession

with SolidWorksSession(version=2024, visible=True, keep_open=True, zoom_to_fit=True) as session:
    # Copies D:\Antigravity\CAD-CAM-CAE\Template\Template Solidworks\A3 STV 2026.SLDDRW
    # to output_path and opens the copy safely without modifying the original template.
    drawing = session.new_drawing(
        paper_size="A3",  # supports "A2", "A3", "A4"
        output_path=r"D:\Antigravity\CAD-CAM-CAE\CAD-Workspace\SolidWorks\demo\part.SLDDRW",
        overwrite=True,
    )
```

Or resolve template paths directly:

```python
from sw_connect import find_drawing_template, list_company_drawing_templates

templates = list_company_drawing_templates()  # {"A2": "...", "A3": "...", "A4": "..."}
a3_template = find_drawing_template("A3")
```

Resolution priority:
1. Explicit `template_path` argument.
2. `standards/config/site.local.json` → `solidworks.template_ban_ve_theo_kho[paper_size]` (or `thu_muc_template_ban_ve`).
3. Environment variable `SW_DRAWING_TEMPLATE_DIR`.
4. Default company directory `D:\Antigravity\CAD-CAM-CAE\Template\Template Solidworks`.

---

## 4. STV Mechanical Standard Task Routing (`standards/INTEGRATION.md` §5)

All numeric values come from `standards/references/` and `standards/scripts/*.py --json` — never from memory.

| Automation Step | STV Reference (`standards/references/`) | Script (`python standards/scripts/... --json`) |
| :--- | :--- | :--- |
| Shafts, steps, shoulders, fillets, chamfers | `E_nguyen-ly-thiet-ke/E03`, `E10`, `D_tra-cuu/D06`, `D07 §4`, `A_dung-sai/A06` | – |
| Keyways, tapped holes, bolt holes, counterbores | `D_tra-cuu/D03`, `A_dung-sai/A07`, `D01`, `D02`, `C_trinh-bay-ban-ve/C05` | `fit_lookup.py b N9` |
| Dimensional tolerances & fits | `A_dung-sai/A01`–`A04`, `A06`, `A07` | `fit_lookup.py D cls` |
| Metric threads | `A_dung-sai/A09`, `C_trinh-bay-ban-ve/C05` | `thread_tol.py M10 6H/6g L` |
| GD&T frames & values | `B_hinh-hoc-nham/B01`, `B02`, `A_dung-sai/A06 §6` | `geom_tol.py kind D grade` |
| Surface roughness | `B_hinh-hoc-nham/B03` (fit-specific tables in `A06`/`A07`/`A10` take priority) | – |
| Spur gear data table | `A_dung-sai/A10`, `C_trinh-bay-ban-ve/C07` | `gear_w.py m z` |
| Title block, material, mass | `C_trinh-bay-ban-ve/C01`, `C08 §5`, `F_vat-lieu/F01` | – |
| Technical notes & general tolerances | `C_trinh-bay-ban-ve/C08 §4`, `A_dung-sai/A05` | – |
| **Pre-release drawing checklist** | `C_trinh-bay-ban-ve/C10_checklist-kiem-tra-ban-ve.md` | – |
| Preliminary strength checks | `E_nguyen-ly-thiet-ke/E01`–`E09` | `design_calc.py ...` |
