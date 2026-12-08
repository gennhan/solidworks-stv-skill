"""
STV 2026 2D Engineering Drawing Builder, Incremental Patcher & Automated PDF Audit.

Distills battle-tested SolidWorks 2024 COM patterns (verified on LJT04.22 & LJT05.06):
- Safe copy-before-open for company A2/A3/A4 STV 2026 .SLDDRW templates
- Silent COM guards (swInputDimValOnCreate=False, AddToDB lifecycle, VARIANT arrays)
- Full/Aligned/Removed-Slice/Broken-Out section views + longitudinal rib unhatching (STV C03 §4.5)
- Native associative dimensions with runtime STV fit_lookup.py tolerance resolution
- Safe SetValues(min, max) tolerance setter avoiding COM SetValues2(..., None) failures
- Incremental live patching (move/update annotations on an open drawing without full rebuild)
- Automated PyMuPDF PDF audit (completeness, STV comma/tolerance check, text & title-block collision detection)
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from .sw_connect import (
        SKILL_ROOT,
        configure_silent_automation,
        create_drawing_from_template,
        create_empty_dispatch_variant,
        get_com_member,
        load_stv_templates_meta,
        mm,
        save_document,
        zoom_document_to_fit,
    )
    from .sw_preflight import import_com_dependencies
except ImportError:
    from sw_connect import (
        SKILL_ROOT,
        configure_silent_automation,
        create_drawing_from_template,
        create_empty_dispatch_variant,
        get_com_member,
        load_stv_templates_meta,
        mm,
        save_document,
        zoom_document_to_fit,
    )
    from sw_preflight import import_com_dependencies


PREFERRED_STV_SCALES: Tuple[Tuple[float, float], ...] = (
    (2.0, 1.0),
    (1.0, 1.0),
    (1.0, 2.0),
    (1.0, 2.5),
    (1.0, 5.0),
    (1.0, 10.0),
    (1.0, 20.0),
)

PT_TO_MM = 25.4 / 72.0


def _com_variant_r8_array(values: Sequence[float]):
    pythoncom, _, VARIANT = import_com_dependencies()
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


def _get_template_spec(paper_size: str = "A3", meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = meta if meta is not None else load_stv_templates_meta()
    key = str(paper_size or "A3").strip().upper()
    templates = data.get("templates", {})
    if key not in templates:
        raise ValueError(f"Unsupported STV paper size {paper_size!r}; expected one of {sorted(templates)}")
    return templates[key]


def query_stv_fit(nominal_mm: float, fit_class: str, *, python_exe: Optional[str] = None) -> Dict[str, Any]:
    """Query exact ISO/TCVN/STV limit deviations via ``standards/scripts/fit_lookup.py --json``.

    Never guesses tolerance values from memory. Returns parsed JSON dict with
    ``es_mm``/``ei_mm`` (or ``ES_mm``/``EI_mm``) plus normalized ``upper_mm`` and ``lower_mm``.
    """
    script = SKILL_ROOT / "standards" / "scripts" / "fit_lookup.py"
    if not script.exists():
        raise FileNotFoundError(f"STV fit_lookup.py not found at {script}")
    exe = python_exe or sys.executable
    proc = subprocess.run(
        [exe, str(script), str(nominal_mm), str(fit_class), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"fit_lookup.py failed for {nominal_mm}{fit_class}: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    payload = json.loads(proc.stdout)
    # Normalize upper/lower deviation in mm across possible output schemas
    upper_mm = None
    lower_mm = None
    for up_key, lo_key, scale in (
        ("upper_mm", "lower_mm", 1.0),
        ("upper_um", "lower_um", 0.001),
        ("ES_mm", "EI_mm", 1.0),
        ("es_mm", "ei_mm", 1.0),
        ("ES_um", "EI_um", 0.001),
        ("es_um", "ei_um", 0.001),
        ("ES", "EI", 0.001),
        ("es", "ei", 0.001),
    ):
        if up_key in payload and lo_key in payload:
            upper_mm = float(payload[up_key]) * scale
            lower_mm = float(payload[lo_key]) * scale
            break
    if upper_mm is not None and lower_mm is not None:
        payload["normalized_upper_mm"] = round(upper_mm, 6)
        payload["normalized_lower_mm"] = round(lower_mm, 6)
    return payload


def plan_view_layout(
    bbox_mm: Dict[str, float],
    *,
    paper_size: str = "A3",
    num_views: int = 2,
    scale: Optional[Tuple[float, float]] = None,
    dim_margin_mm: float = 28.0,
    inter_view_gap_mm: float = 48.0,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Deterministically plan STV drawing scale and view centers inside safe_view_zone_mm.

    Pure-Python (zero COM needed) so layout is verified before touching SolidWorks.
    ``bbox_mm`` accepts ``{"dx": ..., "dy": ..., "dz": ...}`` or
    ``{"x_min": ..., "x_max": ..., "y_min": ..., "y_max": ..., "z_min": ..., "z_max": ...}``.
    """
    spec = _get_template_spec(paper_size, meta=meta)
    zone = spec["safe_view_zone_mm"]
    avail_w = float(zone["x_max"]) - float(zone["x_min"])
    avail_h = float(zone["y_max"]) - float(zone["y_min"])

    dx = float(bbox_mm["dx"]) if "dx" in bbox_mm else abs(float(bbox_mm["x_max"]) - float(bbox_mm["x_min"]))
    dy = float(bbox_mm["dy"]) if "dy" in bbox_mm else abs(float(bbox_mm["y_max"]) - float(bbox_mm["y_min"]))
    dz = float(bbox_mm["dz"]) if "dz" in bbox_mm else abs(float(bbox_mm["z_max"]) - float(bbox_mm["z_min"]))

    n_views = max(1, min(3, int(num_views)))
    # Horizontal span of 2 side-by-side views: Front (dx) + Side/Section (dz)
    # For 3 views: Front + Section + Removed/Top
    raw_w = dx if n_views == 1 else (dx + dz if n_views == 2 else dx + dz + max(dz * 0.6, 40.0))
    raw_h = max(dy, 1.0)

    chosen = scale
    if chosen is None:
        usable_w = max(40.0, avail_w - 2.0 * dim_margin_mm - (n_views - 1) * inter_view_gap_mm)
        usable_h = max(40.0, avail_h - 2.0 * dim_margin_mm)
        for num, den in PREFERRED_STV_SCALES:
            ratio = num / den
            if raw_w * ratio <= usable_w and raw_h * ratio <= usable_h:
                chosen = (num, den)
                break
        if chosen is None:
            chosen = PREFERRED_STV_SCALES[-1]

    ratio = float(chosen[0]) / float(chosen[1])
    w1 = dx * ratio
    w2 = dz * ratio
    h1 = dy * ratio
    y_center = 0.5 * (float(zone["y_min"]) + float(zone["y_max"]))

    # Keep view bottoms comfortably above the title block top edge
    min_y_center = float(zone["y_min"]) + 0.5 * h1 + 12.0
    max_y_center = float(zone["y_max"]) - 0.5 * h1 - 10.0
    if min_y_center <= max_y_center:
        y_center = max(min_y_center, min(max_y_center, y_center))

    views = []
    if n_views == 1:
        xc = 0.5 * (float(zone["x_min"]) + float(zone["x_max"]))
        views.append({"role": "primary", "x_mm": round(xc, 2), "y_mm": round(y_center, 2), "w_mm": round(w1, 2), "h_mm": round(h1, 2)})
    elif n_views == 2:
        total_w = w1 + inter_view_gap_mm + w2
        x_start = 0.5 * (float(zone["x_min"]) + float(zone["x_max"]) - total_w)
        x1 = x_start + 0.5 * w1
        x2 = x_start + w1 + inter_view_gap_mm + 0.5 * w2
        views.append({"role": "primary", "x_mm": round(x1, 2), "y_mm": round(y_center, 2), "w_mm": round(w1, 2), "h_mm": round(h1, 2)})
        views.append({"role": "secondary", "x_mm": round(x2, 2), "y_mm": round(y_center, 2), "w_mm": round(w2, 2), "h_mm": round(h1, 2)})
    else:
        w3 = max(dz * 0.6, 35.0) * ratio
        total_w = w1 + w2 + w3 + 2.0 * inter_view_gap_mm
        x_start = max(float(zone["x_min"]) + 16.0, 0.5 * (float(zone["x_min"]) + float(zone["x_max"]) - total_w))
        x1 = x_start + 0.5 * w1
        x2 = x_start + w1 + inter_view_gap_mm + 0.5 * w2
        x3 = min(float(zone["x_max"]) - 0.5 * w3 - 10.0, x2 + 0.5 * w2 + inter_view_gap_mm + 0.5 * w3)
        views.append({"role": "primary", "x_mm": round(x1, 2), "y_mm": round(y_center, 2), "w_mm": round(w1, 2), "h_mm": round(h1, 2)})
        views.append({"role": "section", "x_mm": round(x2, 2), "y_mm": round(y_center, 2), "w_mm": round(w2, 2), "h_mm": round(h1, 2)})
        views.append({"role": "detail_or_removed", "x_mm": round(x3, 2), "y_mm": round(y_center, 2), "w_mm": round(w3, 2), "h_mm": round(h1, 2)})

    return {
        "paper_size": str(paper_size).upper(),
        "scale": [float(chosen[0]), float(chosen[1])],
        "scale_label": f"{int(chosen[0]) if float(chosen[0]).is_integer() else chosen[0]}:{int(chosen[1]) if float(chosen[1]).is_integer() else chosen[1]}",
        "safe_view_zone_mm": zone,
        "views": views,
    }


def _boxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def _point_in_box(x: float, y: float, box: Dict[str, float], pad: float = 0.0) -> bool:
    return (
        float(box["x_min"]) - pad <= x <= float(box["x_max"]) + pad
        and float(box["y_min"]) - pad <= y <= float(box["y_max"]) + pad
    )


def audit_drawing_pdf(
    pdf_path: str | Path,
    *,
    paper_size: str = "A3",
    expected_tokens: Optional[Sequence[str]] = None,
    meta: Optional[Dict[str, Any]] = None,
    overlap_pad_mm: float = 0.2,
) -> Dict[str, Any]:
    """Automated Gate-4 drawing audit using PyMuPDF.

    Checks:
    1. Expected dimension/GD&T/title tokens presence.
    2. STV decimal comma convention & COM zero-tolerance artifacts (e.g. ``+0.000``).
    3. Text-to-text collisions outside the title block and notes zone, plus border/title-block intrusions.
    Returns structured report with exact mm coordinates (bottom-left SolidWorks sheet origin).
    """
    import pymupdf

    pdf_file = Path(pdf_path)
    if not pdf_file.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_file}")

    spec = _get_template_spec(paper_size, meta=meta)
    title_block = spec["title_block_mm"]
    border = spec["border_mm"]
    notes_zone = spec["technical_notes_zone_mm"]

    doc = pymupdf.open(str(pdf_file))
    try:
        page = doc[0]
        page_w_mm = page.rect.width * PT_TO_MM
        page_h_mm = page.rect.height * PT_TO_MM
        raw_dict = page.get_text("dict")
    finally:
        doc.close()

    spans = []
    full_text_parts = []
    for block in raw_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                text = (sp.get("text") or "").strip()
                if not text:
                    continue
                full_text_parts.append(text)
                x0_pt, y0_pt, x1_pt, y1_pt = sp["bbox"]
                # Convert PDF top-left origin -> SolidWorks sheet bottom-left origin (mm)
                x0 = x0_pt * PT_TO_MM
                x1 = x1_pt * PT_TO_MM
                y_bot = (page_h_mm - y1_pt * PT_TO_MM)
                y_top = (page_h_mm - y0_pt * PT_TO_MM)
                cx = 0.5 * (x0 + x1)
                cy = 0.5 * (y_bot + y_top)
                in_title = _point_in_box(cx, cy, title_block, pad=1.0)
                in_notes = _point_in_box(cx, cy, notes_zone, pad=1.0)
                spans.append(
                    {
                        "text": text,
                        "bbox_mm": (round(x0, 2), round(y_bot, 2), round(x1, 2), round(y_top, 2)),
                        "center_mm": (round(cx, 2), round(cy, 2)),
                        "in_title_block": in_title,
                        "in_notes_zone": in_notes,
                    }
                )

    full_text = "\n".join(full_text_parts)
    normalized_full = re.sub(r"\s+", " ", full_text)

    # 1. Token completeness
    missing_tokens = []
    matched_tokens = []
    for tok in (expected_tokens or []):
        t = str(tok).strip()
        if not t:
            continue
        if t in full_text or t in normalized_full or t.replace(",", ".") in normalized_full:
            matched_tokens.append(t)
        else:
            missing_tokens.append(t)

    # 2. STV decimal comma & zero-tolerance checks (outside title block)
    dot_decimal_warnings = []
    zero_tol_warnings = []
    dim_spans = [s for s in spans if not s["in_title_block"] and not s["in_notes_zone"]]
    for s in dim_spans:
        txt = s["text"]
        if re.search(r"(?<![A-Za-z0-9])\d+\.\d+(?![A-Za-z0-9])", txt):
            # Ignore drawing codes like LJT04.22 or ISO 2768
            if not re.search(r"[A-Za-z]\d+\.\d+", txt):
                dot_decimal_warnings.append({"text": txt, "center_mm": s["center_mm"]})
        if re.search(r"[+-]0[,.]000", txt):
            zero_tol_warnings.append({"text": txt, "center_mm": s["center_mm"]})

    # 3. Collisions among drawing-area text spans & border/title-block intrusions
    overlaps = []
    border_intrusions = []
    title_block_intrusions = []

    tb_box = (
        float(title_block["x_min"]),
        float(title_block["y_min"]),
        float(title_block["x_max"]),
        float(title_block["y_max"]),
    )
    for i, s in enumerate(dim_spans):
        b = s["bbox_mm"]
        # Skip single-character border zone indices (A-F, 1-8) outside border
        if len(s["text"]) <= 2 and (b[0] < float(border["x_min"]) or b[2] > float(border["x_max"]) or b[1] < float(border["y_min"]) or b[3] > float(border["y_max"])):
            continue
        if b[0] < float(border["x_min"]) - 0.5 or b[2] > float(border["x_max"]) + 0.5 or b[1] < float(border["y_min"]) - 0.5 or b[3] > float(border["y_max"]) + 0.5:
            border_intrusions.append({"text": s["text"], "bbox_mm": b})
        if _boxes_overlap(b, tb_box, pad=0.0):
            title_block_intrusions.append(
                {
                    "text": s["text"],
                    "bbox_mm": b,
                    "suggested_shift_mm": (0.0, round(tb_box[3] - b[1] + 6.0, 2)),
                }
            )
        for j in range(i + 1, len(dim_spans)):
            s2 = dim_spans[j]
            b2 = s2["bbox_mm"]
            # Skip stacked upper/lower tolerance pairs or nominal + ISO fit class (e.g., 25 + H7)
            same_dim_stack = abs(s["center_mm"][0] - s2["center_mm"][0]) < 10.0 and abs(s["center_mm"][1] - s2["center_mm"][1]) < 8.5
            is_fit_pair = (
                (re.match(r"^[A-Za-z]{1,2}\d{1,2}$", s["text"]) and re.search(r"\d", s2["text"]))
                or (re.match(r"^[A-Za-z]{1,2}\d{1,2}$", s2["text"]) and re.search(r"\d", s["text"]))
            )
            if same_dim_stack and (
                is_fit_pair
                or abs(s["center_mm"][1] - s2["center_mm"][1]) < 4.5
                and (re.match(r"^[+-]?\d", s["text"]) or re.match(r"^[+-]?\d", s2["text"]))
            ):
                continue
            if _boxes_overlap(b, b2, pad=overlap_pad_mm):
                dy = (b[3] - b2[1] + 4.0) if s2["center_mm"][1] >= s["center_mm"][1] else -(b2[3] - b[1] + 4.0)
                overlaps.append(
                    {
                        "text_a": s["text"],
                        "text_b": s2["text"],
                        "center_a_mm": s["center_mm"],
                        "center_b_mm": s2["center_mm"],
                        "suggested_shift_b_mm": (0.0, round(dy, 2)),
                    }
                )

    has_fail = bool(missing_tokens or title_block_intrusions or zero_tol_warnings)
    has_review = bool(overlaps or border_intrusions or dot_decimal_warnings)
    status = "fail" if has_fail else ("review_required" if has_review else "pass")

    return {
        "status": status,
        "pdf_path": str(pdf_file),
        "paper_size": str(paper_size).upper(),
        "page_size_mm": (round(page_w_mm, 2), round(page_h_mm, 2)),
        "span_count": len(spans),
        "drawing_span_count": len(dim_spans),
        "matched_tokens": matched_tokens,
        "missing_tokens": missing_tokens,
        "dot_decimal_warnings": dot_decimal_warnings,
        "zero_tol_warnings": zero_tol_warnings,
        "overlaps": overlaps,
        "title_block_intrusions": title_block_intrusions,
        "border_intrusions": border_intrusions,
    }


class STVDrawingBuilder:
    """High-level SolidWorks 2024 2D drawing builder tailored to STV 2026 templates."""

    def __init__(self, sw, drawing_doc, *, paper_size: str = "A3", scale: Tuple[float, float] = (1.0, 1.0)):
        self.sw = sw
        self.doc = drawing_doc
        self.paper_size = str(paper_size).upper()
        self.scale = (float(scale[0]), float(scale[1]))
        self.meta = load_stv_templates_meta()
        self.template_spec = _get_template_spec(self.paper_size, meta=self.meta)
        self.placed_dimensions: List[Dict[str, Any]] = []
        self._edge_catalog_cache: Dict[str, List[Dict[str, Any]]] = {}

    @classmethod
    def from_template(
        cls,
        sw,
        output_path: str | Path,
        *,
        paper_size: str = "A3",
        scale: Tuple[float, float] = (1.0, 1.0),
        template_path: Optional[str | Path] = None,
        overwrite: bool = True,
    ) -> "STVDrawingBuilder":
        configure_silent_automation(sw, disable_dim_input_dialog=True)
        doc = create_drawing_from_template(
            sw,
            output_path=str(output_path),
            paper_size=paper_size,
            template_path=str(template_path) if template_path else None,
            overwrite=overwrite,
        )
        builder = cls(sw, doc, paper_size=paper_size, scale=scale)
        builder.apply_stv_preferences()
        builder.enforce_sheet_scale(*scale, update_views=True)
        return builder

    @classmethod
    def from_open_drawing(cls, sw, drawing_doc, *, paper_size: str = "A3") -> "STVDrawingBuilder":
        """Attach to an already-open .SLDDRW for fast incremental live edits."""
        configure_silent_automation(sw, disable_dim_input_dialog=True)
        sheet = get_com_member(drawing_doc, "GetCurrentSheet")
        props = list(get_com_member(sheet, "GetProperties2", default=(0, 0, 1.0, 1.0)) or (0, 0, 1.0, 1.0))
        scale = (float(props[2]), float(props[3])) if len(props) >= 4 and props[3] else (1.0, 1.0)
        return cls(sw, drawing_doc, paper_size=paper_size, scale=scale)

    def apply_stv_preferences(self) -> None:
        """Apply STV A01 §6.1 preferences (comma decimal separator, cosmetic threads, silent mode)."""
        configure_silent_automation(self.sw, disable_dim_input_dialog=True)
        ext = self.doc.Extension
        for fn, args in (
            (ext.SetUserPreferenceToggle, (41, 0, True)),   # swDisplayCosmeticThreads = True
            (ext.SetUserPreferenceString, (46, 0, ",")),    # swSeparatorCharacterForDims = ","
            (ext.SetUserPreferenceInteger, (625, 0, 1)),    # swGtolDecimalSeparatorType = Comma
        ):
            try:
                fn(*args)
            except Exception:
                pass

    def enforce_sheet_scale(self, num: float, den: float, *, update_views: bool = False) -> None:
        self.scale = (float(num), float(den))
        sheet = get_com_member(self.doc, "GetCurrentSheet")
        sheet.SetScale(float(num), float(den), bool(update_views), False)

    def set_title_block_properties(
        self,
        *,
        roughness: Optional[Sequence[str]] = None,
        default_chamfer: Optional[str] = None,
        rev: Optional[str] = None,
        date: Optional[str] = None,
        description: Optional[str] = None,
        designer: Optional[str] = None,
        checker: Optional[str] = None,
        approver: Optional[str] = None,
        extra: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Populate STV 2026 Drawing Custom Properties ($PRP) for the title block."""
        props: Dict[str, str] = {}
        if roughness:
            keys = ["Độ Nhám 0", "Độ Nhám 1", "Độ Nhám 2", "Độ Nhám 3", "Độ Nhám 4"]
            for idx, val in enumerate(roughness[: len(keys)]):
                if val is not None:
                    props[keys[idx]] = str(val)
        if default_chamfer is not None:
            props["Vát cạnh"] = str(default_chamfer)
        if rev is not None:
            props["Rev 1"] = str(rev)
        if date is not None:
            props["Ngày 1"] = str(date)
        if description is not None:
            props["Mô Tả 1"] = str(description)
        if designer is not None:
            props["Thiết Kế 1"] = str(designer)
        if checker is not None:
            props["Kiểm tra 1"] = str(checker)
        if approver is not None:
            props["Xác nhận 1"] = str(approver)
        if extra:
            props.update({str(k): str(v) for k, v in extra.items()})

        cpm = self.doc.Extension.CustomPropertyManager("")
        written = {}
        for k, v in props.items():
            try:
                written[k] = cpm.Add3(k, 30, v, 1)
            except Exception:
                try:
                    cpm.Set2(k, v)
                    written[k] = "set2"
                except Exception as exc:
                    written[k] = f"error: {exc}"
        return written

    def set_view_scale_and_pos(
        self,
        view,
        x_mm: float,
        y_mm: float,
        *,
        scale: Optional[Tuple[float, float]] = None,
        hide_tangent_edges: bool = True,
        display_mode: Optional[str] = "HLR",
    ) -> None:
        num, den = scale if scale is not None else self.scale
        try:
            view.PositionLocked = False
        except Exception:
            pass
        try:
            view.UseSheetScale = 1 if (num, den) == self.scale else 0
        except Exception:
            pass
        try:
            view.ScaleRatio = _com_variant_r8_array([num, den])
        except Exception:
            pass
        try:
            view.Position = _com_variant_r8_array([mm(x_mm), mm(y_mm)])
        except Exception:
            pass
        if hide_tangent_edges:
            try:
                # 2 = swDisplayTangentEdges_Removed (STV C10 B9)
                view.SetDisplayTangentEdges2(2)
            except Exception:
                pass
        if display_mode:
            mode_map = {"WIREFRAME": 0, "HLV": 1, "HLR": 2, "SHADED_EDGES": 3, "SHADED": 4}
            code = mode_map.get(str(display_mode).upper())
            if code is not None:
                try:
                    view.SetDisplayMode4(False, code, False, True)
                except Exception:
                    pass
        self._edge_catalog_cache.pop(str(get_com_member(view, "Name", default="")), None)

    def add_model_view(
        self,
        part_path: str | Path,
        *,
        view_name: str = "*Front",
        x_mm: float,
        y_mm: float,
        scale: Optional[Tuple[float, float]] = None,
        hide_tangent_edges: bool = True,
        display_mode: str = "HLR",
    ):
        view = self.doc.CreateDrawViewFromModelView3(str(part_path), str(view_name), mm(x_mm), mm(y_mm), 0.0)
        if view is None:
            raise RuntimeError(f"CreateDrawViewFromModelView3 failed for {part_path} ({view_name})")
        self.set_view_scale_and_pos(
            view, x_mm, y_mm, scale=scale, hide_tangent_edges=hide_tangent_edges, display_mode=display_mode
        )
        self.enforce_sheet_scale(*self.scale, update_views=False)
        return view

    def add_projected_view(
        self,
        parent_view,
        *,
        x_mm: float,
        y_mm: float,
        hide_tangent_edges: bool = True,
        display_mode: str = "HLR",
    ):
        self.doc.ClearSelection2(True)
        parent_name = str(get_com_member(parent_view, "Name"))
        self.doc.Extension.SelectByID2(parent_name, "DRAWINGVIEW", 0, 0, 0, False, 0, create_empty_dispatch_variant(), 0)
        view = self.doc.CreateUnfoldedViewAt3(mm(x_mm), mm(y_mm), 0.0, False)
        if view is None:
            raise RuntimeError(f"CreateUnfoldedViewAt3 failed from {parent_name}")
        self.set_view_scale_and_pos(view, x_mm, y_mm, hide_tangent_edges=hide_tangent_edges, display_mode=display_mode)
        self.enforce_sheet_scale(*self.scale, update_views=False)
        return view

    def add_section_view(
        self,
        parent_view,
        line_segments_mm: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
        *,
        x_mm: float,
        y_mm: float,
        label: str = "A",
        aligned: bool = False,
        slice_only: bool = False,
        flip_direction: bool = False,
        hide_tangent_edges: bool = True,
        display_mode: str = "HLR",
    ):
        """Create Full, Aligned (options=2), or Removed-Slice (options=33) section view.

        ``line_segments_mm`` are in the parent view's sketch space (mm), e.g.
        ``[((0, 110), (0, -110))]`` for vertical cut A-A or 2 segments for aligned cut E-E.
        """
        parent_name = str(get_com_member(parent_view, "Name"))
        self.doc.ActivateView(parent_name)
        sm = self.doc.SketchManager
        prev_db = bool(get_com_member(sm, "AddToDB", default=False))
        sm.AddToDB = True
        created_segs = []
        try:
            for (x1, y1), (x2, y2) in line_segments_mm:
                seg = sm.CreateLine(mm(x1), mm(y1), 0.0, mm(x2), mm(y2), 0.0)
                if seg is None:
                    raise RuntimeError(f"Failed to sketch section line ({x1},{y1})->({x2},{y2})")
                created_segs.append(seg)
        finally:
            sm.AddToDB = prev_db

        self.doc.ClearSelection2(True)
        for idx, seg in enumerate(created_segs):
            seg.Select4(idx > 0, create_empty_dispatch_variant())

        options = 0
        if aligned:
            options |= 2
        if slice_only:
            options |= 33  # swCreateSectionViewAt_Slice | Auto-slice removed section

        sec_view = self.doc.CreateSectionViewAt5(mm(x_mm), mm(y_mm), 0.0, str(label), int(options), None, 0.0)
        if sec_view is None:
            raise RuntimeError(f"CreateSectionViewAt5 failed for section {label!r}")

        dr_sec = get_com_member(sec_view, "GetSection", default=None)
        if dr_sec is not None:
            if flip_direction:
                try:
                    dr_sec.SetReversedCutDirection(True)
                except Exception:
                    pass
            if slice_only:
                try:
                    dr_sec.SetSlice(True)
                except Exception:
                    pass

        self.doc.ForceRebuild3(False)
        self.set_view_scale_and_pos(sec_view, x_mm, y_mm, hide_tangent_edges=hide_tangent_edges, display_mode=display_mode)
        self.enforce_sheet_scale(*self.scale, update_views=False)
        return sec_view

    def add_broken_out_section(
        self,
        view,
        spline_points_mm: Sequence[Tuple[float, float]],
        *,
        depth_mm: float,
    ):
        """Create a closed spline on ``view`` and apply ``CreateBreakOutSection``."""
        view_name = str(get_com_member(view, "Name"))
        self.doc.ActivateView(view_name)
        sm = self.doc.SketchManager
        prev_db = bool(get_com_member(sm, "AddToDB", default=False))
        sm.AddToDB = True
        coords: List[float] = []
        pts = list(spline_points_mm)
        if pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        for px, py in pts:
            coords.extend([mm(px), mm(py), 0.0])
        try:
            spl = sm.CreateSpline3(_com_variant_r8_array(coords), None, None, True, None)
        except Exception:
            spl = sm.CreateSpline(_com_variant_r8_array(coords))
        finally:
            sm.AddToDB = prev_db
        if spl is None:
            raise RuntimeError("Failed to create broken-out section spline")
        self.doc.ClearSelection2(True)
        spl.Select4(False, create_empty_dispatch_variant())
        bo = self.doc.CreateBreakOutSection(mm(depth_mm))
        self.doc.ForceRebuild3(False)
        self._edge_catalog_cache.pop(view_name, None)
        return bo

    def mask_longitudinal_rib_hatch(
        self,
        view,
        polygon_points_mm: Sequence[Tuple[float, float]],
    ):
        """Mask cross-hatching over a longitudinal rib per STV C03 §4.5 / C10 B5."""
        view_name = str(get_com_member(view, "Name"))
        self.doc.ActivateView(view_name)
        sm = self.doc.SketchManager
        prev_db = bool(get_com_member(sm, "AddToDB", default=False))
        sm.AddToDB = True
        segs = []
        pts = list(polygon_points_mm)
        try:
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                sg = sm.CreateLine(mm(x1), mm(y1), 0.0, mm(x2), mm(y2), 0.0)
                if sg is not None:
                    segs.append(sg)
        finally:
            sm.AddToDB = prev_db
        self.doc.ClearSelection2(True)
        for idx, sg in enumerate(segs):
            sg.Select4(idx > 0, create_empty_dispatch_variant())
        hatch = self.doc.InsertSketchHatch()
        if hatch is not None:
            try:
                hatch.SolidFill = True
                hatch.Color = 16777215  # White RGB(255,255,255)
            except Exception:
                pass
        return hatch

    def import_cosmetic_threads(self) -> None:
        try:
            # 16 = swInsertAnnotation_CosmeticThreads
            self.doc.InsertModelAnnotations3(0, 16, True, True, False, True)
        except Exception:
            pass

    def get_view_edge_catalog(self, view, *, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Extract visible line and circle entities in a drawing view with model-space mm coords."""
        view_name = str(get_com_member(view, "Name", default=""))
        if not force_refresh and view_name in self._edge_catalog_cache:
            return self._edge_catalog_cache[view_name]

        comps = get_com_member(view, "GetVisibleComponents", default=None) or []
        catalog: List[Dict[str, Any]] = []
        for comp in comps:
            # 1 = swViewEntityType_Edge
            entities = get_com_member(view, "GetVisibleEntities2", comp, 1, default=None) or []
            for ent in entities:
                try:
                    curve = get_com_member(ent, "GetCurve", default=None)
                    if curve is None:
                        continue
                    is_circle = bool(get_com_member(curve, "IsCircle", default=False))
                    is_line = bool(get_com_member(curve, "IsLine", default=False))
                    if is_circle:
                        cp = get_com_member(curve, "CircleParams", default=None)
                        if cp and len(cp) >= 7:
                            catalog.append(
                                {
                                    "entity": ent,
                                    "kind": "circle",
                                    "center_mm": (round(cp[0] * 1000.0, 3), round(cp[1] * 1000.0, 3), round(cp[2] * 1000.0, 3)),
                                    "axis": (round(cp[3], 4), round(cp[4], 4), round(cp[5], 4)),
                                    "radius_mm": round(cp[6] * 1000.0, 3),
                                }
                            )
                    elif is_line:
                        cparams = get_com_member(ent, "GetCurveParams3", default=None)
                        if cparams is not None:
                            sp = list(get_com_member(cparams, "StartPoint"))
                            ep = list(get_com_member(cparams, "EndPoint"))
                            p1 = (round(sp[0] * 1000.0, 3), round(sp[1] * 1000.0, 3), round(sp[2] * 1000.0, 3))
                            p2 = (round(ep[0] * 1000.0, 3), round(ep[1] * 1000.0, 3), round(ep[2] * 1000.0, 3))
                            length = math.sqrt(sum((p2[i] - p1[i]) ** 2 for i in range(3)))
                            catalog.append(
                                {
                                    "entity": ent,
                                    "kind": "line",
                                    "p1_mm": p1,
                                    "p2_mm": p2,
                                    "mid_mm": (round(0.5 * (p1[0] + p2[0]), 3), round(0.5 * (p1[1] + p2[1]), 3), round(0.5 * (p1[2] + p2[2]), 3)),
                                    "length_mm": round(length, 3),
                                }
                            )
                except Exception:
                    continue
        self._edge_catalog_cache[view_name] = catalog
        return catalog

    @staticmethod
    def find_view_edge(
        catalog: Sequence[Dict[str, Any]],
        *,
        kind: Optional[str] = None,
        radius_mm: Optional[float] = None,
        center_mm: Optional[Sequence[Optional[float]]] = None,
        mid_mm: Optional[Sequence[Optional[float]]] = None,
        min_length_mm: Optional[float] = None,
        tol_mm: float = 0.6,
    ):
        """Find the best-matching edge entity from ``get_view_edge_catalog()``."""
        for item in catalog:
            if kind and item.get("kind") != kind:
                continue
            if radius_mm is not None:
                if item.get("radius_mm") is None or abs(item["radius_mm"] - float(radius_mm)) > tol_mm:
                    continue
            if center_mm is not None:
                c = item.get("center_mm")
                if not c:
                    continue
                if any(v is not None and abs(c[i] - float(v)) > tol_mm for i, v in enumerate(center_mm)):
                    continue
            if mid_mm is not None:
                m = item.get("mid_mm")
                if not m:
                    continue
                if any(v is not None and abs(m[i] - float(v)) > tol_mm for i, v in enumerate(mid_mm)):
                    continue
            if min_length_mm is not None and float(item.get("length_mm", 0.0)) < float(min_length_mm):
                continue
            return item["entity"]
        return None

    def set_tolerance_safe(
        self,
        disp_dim,
        *,
        fit_class: Optional[str] = None,
        nominal_mm: Optional[float] = None,
        min_tol_mm: Optional[float] = None,
        max_tol_mm: Optional[float] = None,
        primary_prec: Optional[int] = None,
        tol_prec: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set dimension tolerance safely on SW2024 using ``SetValues(min_m, max_m)``.

        Resolves ISO/STV fit classes via ``standards/scripts/fit_lookup.py`` automatically
        when ``fit_class`` and ``nominal_mm`` are provided.
        """
        resolved_fit = None
        if fit_class and nominal_mm is not None and (min_tol_mm is None or max_tol_mm is None):
            resolved_fit = query_stv_fit(nominal_mm, fit_class)
            if "normalized_upper_mm" in resolved_fit and "normalized_lower_mm" in resolved_fit:
                max_tol_mm = resolved_fit["normalized_upper_mm"]
                min_tol_mm = resolved_fit["normalized_lower_mm"]

        dim = get_com_member(disp_dim, "GetDimension2", 0, default=None)
        if dim is None:
            return {"ok": False, "error": "GetDimension2 returned None"}
        tol = get_com_member(dim, "Tolerance", default=None)
        if tol is None:
            return {"ok": False, "error": "Dimension.Tolerance unavailable"}

        if fit_class and min_tol_mm is not None and max_tol_mm is not None:
            # 10 = swTolFITWITHTOL (Fit with tolerance, e.g. Ø25H7 (+0,021/0))
            tol.Type = 10
            try:
                if fit_class[0].isupper():
                    tol.SetFitValues(str(fit_class), "")
                else:
                    tol.SetFitValues("", str(fit_class))
            except Exception:
                pass
            tol.SetValues(mm(min_tol_mm), mm(max_tol_mm))
        elif min_tol_mm is not None and max_tol_mm is not None:
            if abs(float(min_tol_mm) + float(max_tol_mm)) < 1e-9:
                # 3 = swTolSYMMETRIC
                tol.Type = 3
                tol.SetValues(mm(abs(float(max_tol_mm))), mm(abs(float(max_tol_mm))))
            else:
                # 2 = swTolBILAT
                tol.Type = 2
                tol.SetValues(mm(min_tol_mm), mm(max_tol_mm))

        if primary_prec is not None or tol_prec is not None:
            p_prec = -1 if primary_prec is None else int(primary_prec)
            t_prec = -1 if tol_prec is None else int(tol_prec)
            try:
                # SetPrecision3(Primary, Dual, PrimaryTol, DualTol)
                disp_dim.SetPrecision3(p_prec, -1, t_prec, -1)
            except Exception:
                pass

        return {
            "ok": True,
            "fit": resolved_fit,
            "min_tol_mm": min_tol_mm,
            "max_tol_mm": max_tol_mm,
        }

    def add_native_dim(
        self,
        view,
        entities: Sequence[Any],
        x_mm: float,
        y_mm: float,
        *,
        kind: str = "auto",
        prefix: Optional[str] = None,
        suffix: Optional[str] = None,
        lower_text: Optional[str] = None,
        fit_class: Optional[str] = None,
        nominal_mm: Optional[float] = None,
        min_tol_mm: Optional[float] = None,
        max_tol_mm: Optional[float] = None,
        primary_prec: Optional[int] = None,
        tol_prec: Optional[int] = None,
        label: str = "",
    ):
        """Place a native associative dimension in ``view`` without triggering modal dialogs."""
        sm = self.doc.SketchManager
        try:
            sm.AddToDB = False
        except Exception:
            pass
        configure_silent_automation(self.sw, disable_dim_input_dialog=True)

        self.doc.ClearSelection2(True)
        for idx, ent in enumerate(entities):
            try:
                view.SelectEntity(ent, idx > 0)
            except Exception:
                ent.Select4(idx > 0, create_empty_dispatch_variant())

        k = str(kind or "auto").strip().lower()
        xm, ym = mm(x_mm), mm(y_mm)
        if k == "vertical":
            disp = self.doc.AddVerticalDimension2(xm, ym, 0.0)
        elif k == "horizontal":
            disp = self.doc.AddHorizontalDimension2(xm, ym, 0.0)
        elif k == "diameter":
            disp = self.doc.AddDiameterDimension2(xm, ym, 0.0)
        elif k == "radial":
            disp = self.doc.AddRadialDimension2(xm, ym, 0.0)
        else:
            disp = self.doc.AddDimension2(xm, ym, 0.0)

        self.doc.ClearSelection2(True)
        if disp is None:
            return None

        if prefix is not None:
            try:
                disp.SetText(1, str(prefix))  # swDimensionTextPrefix = 1
            except Exception:
                pass
        if suffix is not None:
            try:
                disp.SetText(2, str(suffix))  # swDimensionTextSuffix = 2
            except Exception:
                pass
        if lower_text is not None:
            try:
                disp.SetText(4, str(lower_text))  # swDimensionTextCalloutBelow = 4
            except Exception:
                pass
        if any(v is not None for v in (fit_class, min_tol_mm, max_tol_mm, primary_prec, tol_prec)):
            self.set_tolerance_safe(
                disp,
                fit_class=fit_class,
                nominal_mm=nominal_mm,
                min_tol_mm=min_tol_mm,
                max_tol_mm=max_tol_mm,
                primary_prec=primary_prec,
                tol_prec=tol_prec,
            )

        self.placed_dimensions.append(
            {
                "label": label or str(prefix or "") + str(nominal_mm or ""),
                "x_mm": float(x_mm),
                "y_mm": float(y_mm),
                "kind": k,
                "disp_dim": disp,
            }
        )
        return disp

    def add_surface_finish(
        self,
        view,
        entity,
        x_mm: float,
        y_mm: float,
        ra_text: str,
        *,
        symbol_type: int = 1,
    ):
        """Attach an ISO/STV surface roughness symbol (Ra) using InsertSurfaceFinishSymbol3."""
        self.doc.ClearSelection2(True)
        if entity is not None:
            try:
                view.SelectEntity(entity, False)
            except Exception:
                entity.Select4(False, create_empty_dispatch_variant())
        sym = self.doc.Extension.InsertSurfaceFinishSymbol3(
            int(symbol_type),  # 1 = MachiningRequired
            0,                 # LeaderType = Auto
            mm(x_mm),
            mm(y_mm),
            0.0,
            0,                 # LaySymbol = None
            0,                 # ArrowStyle
            "",                # MaxRoughness
            str(ra_text),      # MinRoughness / Ra value
            "",                # ProcessingMethod
            "",                # SamplingLength
            "",                # OtherRoughness
            "",                # MachiningAllowance
        )
        self.doc.ClearSelection2(True)
        return sym

    def add_technical_notes(
        self,
        lines: Sequence[str],
        *,
        x_mm: Optional[float] = None,
        y_mm: Optional[float] = None,
        header: str = "YÊU CẦU KỸ THUẬT:",
    ):
        """Insert Vietnamese STV C08 §4 Technical Notes in the designated notes zone."""
        zone = self.template_spec["technical_notes_zone_mm"]
        nx = float(zone["x_min"]) + 2.0 if x_mm is None else float(x_mm)
        ny = float(zone["y_max"]) - 4.0 if y_mm is None else float(y_mm)
        body = "\r\n".join([header] + [f"{idx}. {line}" for idx, line in enumerate(lines, 1)])
        note = self.doc.InsertNote(body)
        if note is not None:
            ann = get_com_member(note, "GetAnnotation", default=None)
            if ann is not None:
                try:
                    ann.SetPosition2(mm(nx), mm(ny), 0.0)
                except Exception:
                    pass
        return note

    def list_annotations(self) -> List[Dict[str, Any]]:
        """List all dimensions and notes on the active drawing with current sheet mm positions."""
        items: List[Dict[str, Any]] = []
        view = get_com_member(self.doc, "GetFirstView", default=None)
        while view is not None:
            vname = str(get_com_member(view, "Name", default=""))
            dd = get_com_member(view, "GetFirstDisplayDimension5", default=None)
            while dd is not None:
                ann = get_com_member(dd, "GetAnnotation", default=None)
                pos = get_com_member(ann, "GetPosition", default=(0, 0, 0)) if ann is not None else (0, 0, 0)
                dim = get_com_member(dd, "GetDimension2", 0, default=None)
                name = str(get_com_member(dim, "FullName", default="")) if dim is not None else ""
                val = get_com_member(dim, "GetSystemValue2", "", default=None) if dim is not None else None
                items.append(
                    {
                        "type": "dimension",
                        "view": vname,
                        "name": name,
                        "value_mm": round(float(val) * 1000.0, 3) if isinstance(val, (int, float)) else None,
                        "x_mm": round(float(pos[0]) * 1000.0, 2) if pos else 0.0,
                        "y_mm": round(float(pos[1]) * 1000.0, 2) if pos else 0.0,
                        "annotation": ann,
                    }
                )
                dd = get_com_member(dd, "GetNext5", default=None)
            note = get_com_member(view, "GetFirstNote", default=None)
            while note is not None:
                ann = get_com_member(note, "GetAnnotation", default=None)
                pos = get_com_member(ann, "GetPosition", default=(0, 0, 0)) if ann is not None else (0, 0, 0)
                txt = str(get_com_member(note, "GetText", default="") or "")
                items.append(
                    {
                        "type": "note",
                        "view": vname,
                        "name": str(get_com_member(ann, "GetName", default="")) if ann is not None else "",
                        "text": txt[:80],
                        "x_mm": round(float(pos[0]) * 1000.0, 2) if pos else 0.0,
                        "y_mm": round(float(pos[1]) * 1000.0, 2) if pos else 0.0,
                        "annotation": ann,
                    }
                )
                note = get_com_member(note, "GetNext", default=None)
            view = get_com_member(view, "GetNextView", default=None)
        return items

    def move_annotation(
        self,
        identifier: str,
        *,
        new_x_mm: Optional[float] = None,
        new_y_mm: Optional[float] = None,
        dx_mm: float = 0.0,
        dy_mm: float = 0.0,
    ) -> Dict[str, Any]:
        """Incrementally move a dimension or note on the currently open drawing (no full rebuild!)."""
        needle = str(identifier).strip().lower()
        for item in self.list_annotations():
            haystack = f"{item.get('name', '')} {item.get('text', '')} {item.get('value_mm', '')}".lower()
            if needle in haystack:
                ann = item["annotation"]
                tx = item["x_mm"] + float(dx_mm) if new_x_mm is None else float(new_x_mm)
                ty = item["y_mm"] + float(dy_mm) if new_y_mm is None else float(new_y_mm)
                ok = bool(ann.SetPosition2(mm(tx), mm(ty), 0.0))
                self.doc.GraphicsRedraw2()
                return {
                    "ok": ok,
                    "matched": item.get("name") or item.get("text"),
                    "old_pos_mm": (item["x_mm"], item["y_mm"]),
                    "new_pos_mm": (round(tx, 2), round(ty, 2)),
                }
        return {"ok": False, "error": f"No annotation matching {identifier!r}"}

    def save_and_export(
        self,
        *,
        pdf_path: Optional[str | Path] = None,
        png_path: Optional[str | Path] = None,
        dpi: int = 180,
    ) -> Dict[str, Any]:
        """Rebuild, save .SLDDRW, export PDF, optionally rasterize PNG, and zoom to fit."""
        self.enforce_sheet_scale(*self.scale, update_views=False)
        self.doc.ForceRebuild3(False)
        saved = save_document(self.doc, None, zoom_to_fit=True)
        result: Dict[str, Any] = {"saved": bool(saved)}

        if pdf_path:
            pdf_out = Path(pdf_path).resolve()
            pdf_out.parent.mkdir(parents=True, exist_ok=True)
            pythoncom, _, VARIANT = import_com_dependencies()
            errors = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warnings = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            ok_pdf = bool(
                self.doc.Extension.SaveAs(
                    str(pdf_out), 0, 1, create_empty_dispatch_variant(), errors, warnings
                )
            )
            result["pdf_ok"] = ok_pdf
            result["pdf_path"] = str(pdf_out)
            if ok_pdf and png_path:
                import pymupdf

                png_out = Path(png_path).resolve()
                png_out.parent.mkdir(parents=True, exist_ok=True)
                pdf_doc = pymupdf.open(str(pdf_out))
                try:
                    pix = pdf_doc[0].get_pixmap(dpi=int(dpi))
                    pix.save(str(png_out))
                    result["png_path"] = str(png_out)
                    result["png_size_px"] = (pix.width, pix.height)
                finally:
                    pdf_doc.close()
        zoom_document_to_fit(self.doc)
        return result
