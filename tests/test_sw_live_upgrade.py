"""Tests for the Live Modeling & STV 2026 Drawing upgrades (Steps 1-4)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
MCP_DIR = REPO_ROOT / "mcp-server"
for p in (str(REPO_ROOT), str(SCRIPTS_DIR), str(MCP_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from scripts import sw_connect, sw_drawing_stv, sw_part


def test_stv_templates_meta_loaded():
    meta = sw_connect.load_stv_templates_meta()
    assert meta["drafting_standard"] == "ISO-MODIFIED"
    assert meta["decimal_separator"] == ","
    for paper in ("A2", "A3", "A4"):
        spec = meta["templates"][paper]
        assert spec["safe_view_zone_mm"]["y_min"] > spec["title_block_mm"]["y_max"]


def test_configure_silent_automation_disables_dim_popup():
    calls = []
    sw = SimpleNamespace(
        GetUserPreferenceToggle=lambda pref: True,
        SetUserPreferenceToggle=lambda pref, val: calls.append((pref, val)),
    )
    with sw_connect.silent_com_mode(sw, restore=True) as prev:
        assert prev["swInputDimValOnCreate"] is True
        assert calls == [(10, False)]
    assert calls == [(10, False), (10, True)]


def test_validate_profile_segments_closed_and_invalid():
    closed_rect = [
        {"type": "line", "p1": [0, 0], "p2": [10, 0]},
        {"type": "line", "p1": [10, 0], "p2": [10, 5]},
        {"type": "line", "p1": [10, 5], "p2": [0, 5]},
        {"type": "line", "p1": [0, 5], "p2": [0, 0]},
        {"type": "centerline", "p1": [0, 0], "p2": [0, 10]},
    ]
    res = sw_part.validate_profile_segments(closed_rect, expect_closed=True)
    assert res["ok"] is True
    assert res["contour_segment_count"] == 4

    # Open contour must fail Gate 1 when expect_closed=True
    open_loop = closed_rect[:3]
    res_open = sw_part.validate_profile_segments(open_loop, expect_closed=True)
    assert res_open["ok"] is False
    assert any("unmatched endpoint" in e for e in res_open["errors"])

    # Mismatched arc radii must fail Gate 1
    bad_arc = [{"type": "arc", "center": [0, 0], "start": [10, 0], "end": [0, 15]}]
    res_arc = sw_part.validate_profile_segments(bad_arc)
    assert res_arc["ok"] is False
    assert any("radii mismatch" in e for e in res_arc["errors"])


def test_model_to_sketch_xy_row_vector_and_off_plane():
    # Right Plane style transform: sx = -pz, sy = py, sz = px (meters)
    xform = SimpleNamespace(ArrayData=[
        0.0, 0.0, 1.0,
        0.0, 1.0, 0.0,
        -1.0, 0.0, 0.0,
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0, 0.0,
    ])
    sk = SimpleNamespace(ModelToSketchTransform=xform)
    model = SimpleNamespace(SketchManager=SimpleNamespace(ActiveSketch=sk))

    sx, sy = sw_part.model_to_sketch_xy(model, 0.0, 40.0, 25.0)
    assert sx == pytest.approx(-0.025, abs=1e-6)
    assert sy == pytest.approx(0.040, abs=1e-6)

    with pytest.raises(ValueError, match="off active sketch plane"):
        sw_part.model_to_sketch_xy(model, 10.0, 40.0, 25.0)


def test_query_stv_fit_runtime_lookup():
    fit = sw_drawing_stv.query_stv_fit(25, "H7")
    assert fit["normalized_upper_mm"] == pytest.approx(0.021, abs=1e-6)
    assert fit["normalized_lower_mm"] == pytest.approx(0.0, abs=1e-6)


def test_plan_view_layout_stays_inside_safe_zone():
    layout = sw_drawing_stv.plan_view_layout(
        {"dx": 120.0, "dy": 140.0, "dz": 50.0},
        paper_size="A3",
        num_views=2,
    )
    assert layout["paper_size"] == "A3"
    assert len(layout["views"]) == 2
    zone = layout["safe_view_zone_mm"]
    for v in layout["views"]:
        assert zone["x_min"] <= v["x_mm"] <= zone["x_max"]
        assert zone["y_min"] <= v["y_mm"] <= zone["y_max"]


def test_set_tolerance_safe_uses_set_values_not_none():
    recorded = {}

    class FakeTol:
        Type = 0

        def SetFitValues(self, hole, shaft):
            recorded["fit"] = (hole, shaft)

        def SetValues(self, mn, mx):
            recorded["values"] = (mn, mx)

        def SetValues2(self, *args):
            raise AssertionError("Must not call SetValues2 with None")

    class FakeDispDim:
        def GetDimension2(self, _idx):
            return SimpleNamespace(Tolerance=FakeTol())

        def SetPrecision3(self, *args):
            recorded["prec"] = args

    builder = sw_drawing_stv.STVDrawingBuilder(sw=None, drawing_doc=None, paper_size="A3")
    res = builder.set_tolerance_safe(FakeDispDim(), fit_class="H7", nominal_mm=25, primary_prec=0, tol_prec=3)
    assert res["ok"] is True
    assert recorded["fit"] == ("H7", "")
    assert recorded["values"] == (pytest.approx(0.0), pytest.approx(0.000021))
    assert recorded["prec"] == (0, -1, 3, -1)


def test_audit_drawing_pdf_on_real_output():
    pdf = REPO_ROOT / "output" / "LJT05.06.pdf"
    if not pdf.exists():
        pytest.skip("Sample output/LJT05.06.pdf not present")
    report = sw_drawing_stv.audit_drawing_pdf(
        pdf,
        paper_size="A3",
        expected_tokens=["LJT05.06", "1:1", "25", "16"],
    )
    assert report["missing_tokens"] == []
    assert report["page_size_mm"] == (420.0, 297.0)
    # Must NOT falsely flag nominal '25' + fit 'H7' as overlapping
    assert all(
        not ({ov["text_a"], ov["text_b"]} == {"25", "H7"})
        for ov in report["overlaps"]
    )


def test_mcp_live_tools_registered_and_discoverable():
    import server

    expected = [
        "solidworks_live_connect",
        "solidworks_live_create_ref_plane",
        "solidworks_live_sketch_feature",
        "solidworks_live_cosmetic_thread",
        "solidworks_live_edge_feature",
        "solidworks_live_apply_stv_material",
        "solidworks_live_plan_stv_layout",
        "solidworks_live_new_stv_drawing",
        "solidworks_live_add_stv_view",
        "solidworks_live_add_stv_annotations",
        "solidworks_live_patch_drawing_annotation",
        "solidworks_live_export_and_audit_stv",
    ]
    for name in expected:
        desc = server._gate.describe(name)
        assert desc is not None, f"Tool missing: {name}"
        assert desc["effect"] in ("read", "write")

    search = json.loads(server.sw_search_tools("live sketch revolve", 3))
    assert search["results"][0]["name"] == "solidworks_live_sketch_feature"


def test_antigravity_skills_registered():
    for rel in (
        ".agents/skills/solidworks-live-modeling/SKILL.md",
        ".agents/skills/solidworks-automation/SKILL.md",
    ):
        p = REPO_ROOT / rel
        assert p.is_file(), f"Missing Antigravity skill file: {rel}"
        txt = p.read_text(encoding="utf-8")
        assert txt.startswith("---\nname: ")
        assert "description:" in txt[:600]
