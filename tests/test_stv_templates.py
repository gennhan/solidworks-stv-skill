"""Unit tests for STV Mechanical Standard integration and A2/A3/A4 2D drawing template helpers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import sw_connect
from scripts.sw_drawing import select_drawing_template

ROOT = Path(__file__).resolve().parents[1]


def test_list_and_find_company_drawing_templates_from_site_config(tmp_path):
    """site.local.json mapping resolves A2, A3, A4 .SLDDRW templates reliably."""
    tpl_dir = tmp_path / "Template Solidworks"
    tpl_dir.mkdir()
    created = {}
    for size in ("A2", "A3", "A4"):
        p = tpl_dir / f"{size} STV 2026.SLDDRW"
        p.write_bytes(b"fake-slddrw-" + size.encode("ascii"))
        created[size] = str(p.resolve())

    site_cfg = tmp_path / "site.local.json"
    site_cfg.write_text(
        json.dumps(
            {
                "solidworks": {
                    "thu_muc_template_ban_ve": str(tpl_dir),
                    "template_ban_ve_theo_kho": created,
                }
            }
        ),
        encoding="utf-8",
    )

    found = sw_connect.list_company_drawing_templates(site_config_path=site_cfg)
    assert found == created
    for size in ("A2", "A3", "A4"):
        assert sw_connect.find_drawing_template(size, site_config_path=site_cfg) == created[size]

    with pytest.raises(ValueError, match="Unsupported STV drawing paper size"):
        sw_connect.find_drawing_template("A1", site_config_path=site_cfg)


def test_create_drawing_from_slddrw_template_copies_without_mutating_source(tmp_path, monkeypatch):
    """Creating a drawing from a .SLDDRW template copies it to output_path and opens the copy."""
    tpl = tmp_path / "A3 STV 2026.SLDDRW"
    tpl.write_bytes(b"original-stv-template")
    out = tmp_path / "out" / "part_01.SLDDRW"

    opened = []

    class FakeSW:
        def GetDocuments(self):
            return []

    def fake_open(sw, file_path, **kwargs):
        opened.append((file_path, kwargs))
        return {"opened": file_path}

    monkeypatch.setattr(sw_connect, "open_document", fake_open)

    doc = sw_connect.create_drawing_from_template(
        FakeSW(),
        output_path=out,
        paper_size="A3",
        template_path=tpl,
        overwrite=False,
    )
    assert doc == {"opened": str(out.resolve())}
    assert out.read_bytes() == b"original-stv-template"
    assert tpl.read_bytes() == b"original-stv-template"
    assert len(opened) == 1

    # Refuses to overwrite existing output when overwrite=False
    with pytest.raises(FileExistsError):
        sw_connect.create_drawing_from_template(
            FakeSW(), output_path=out, paper_size="A3", template_path=tpl, overwrite=False
        )

    # Refuses to overwrite the source template file itself
    with pytest.raises(ValueError, match="Refusing to overwrite the source drawing template"):
        sw_connect.create_drawing_from_template(
            FakeSW(), output_path=tpl, paper_size="A3", template_path=tpl, overwrite=True
        )


def test_select_drawing_template_supports_stv_slddrw_when_gbt_not_required(tmp_path):
    """When require_gbt=False, select_drawing_template selects A2/A3/A4 STV .SLDDRW templates."""
    iso_sf = tmp_path / "a3 - iso.slddrt"
    stv_a2 = tmp_path / "A2 STV 2026.SLDDRW"
    stv_a3 = tmp_path / "A3 STV 2026.SLDDRW"
    stv_a4 = tmp_path / "A4 STV 2026.SLDDRW"
    for p in (iso_sf, stv_a2, stv_a3, stv_a4):
        p.write_text("tpl", encoding="utf-8")

    candidates = [iso_sf, stv_a2, stv_a3, stv_a4]
    res_a3 = select_drawing_template(candidates, paper_size="A3", require_gbt=False)
    assert res_a3["status"] == "pass"
    assert res_a3["selected"] == str(stv_a3.resolve())
    assert res_a3["selected_kind"] == "drawing_file"

    res_a2 = select_drawing_template(candidates, paper_size="A2", require_gbt=False)
    assert res_a2["status"] == "pass"
    assert res_a2["selected"] == str(stv_a2.resolve())

    res_a4 = select_drawing_template(candidates, paper_size="A4", require_gbt=False)
    assert res_a4["status"] == "pass"
    assert res_a4["selected"] == str(stv_a4.resolve())


def test_stv_submodule_and_adapter_present():
    """Verify STV Mechanical Standard submodule and references/tcvn_mechanical.md adapter exist."""
    assert (ROOT / "standards" / "SKILL.md").is_file()
    assert (ROOT / "standards" / "VERSION").read_text(encoding="utf-8").strip() >= "1.1.0"
    adapter = (ROOT / "references" / "tcvn_mechanical.md").read_text(encoding="utf-8")
    assert "STV Mechanical Standard" in adapter
    assert "standards/SKILL.md" in adapter
