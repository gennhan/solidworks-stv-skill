"""Feature-Level Live 3D Modeling & STV 2026 2D Drawing MCP Tools.

Registers 12 stateful, verified SolidWorks 2024 live tools with the MCP server
so an agent can build real mechanical parts and STV 2D drawings incrementally
right on the visible SolidWorks screen—without writing monolithic throwaway
Python scripts or triggering modal pop-ups.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field


class _LiveBase(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    response_format: Literal["json", "markdown"] = "json"


class LiveConnectInput(_LiveBase):
    version: int = Field(default=2024, ge=2010, le=2035)
    wait_seconds: float = Field(default=10.0, gt=0.1, le=60.0)
    allow_attach_fallback: bool = True
    silent_mode: bool = True
    visible: bool = True
    user_control: bool = True


class LiveRefPlaneInput(_LiveBase):
    base_plane: str = Field(default="Front Plane", min_length=1)
    offset_mm: Optional[float] = None
    flip_offset: bool = False
    angle_deg: Optional[float] = None
    axis_name: Optional[str] = None
    name: Optional[str] = None


class LiveSketchFeatureInput(_LiveBase):
    plane_name: str = Field(default="Front Plane", min_length=1)
    segments: List[Dict[str, Any]] = Field(min_length=1)
    operation: Literal[
        "extrude_boss",
        "extrude_cut",
        "extrude_midplane",
        "revolve_boss",
        "rib",
    ] = "extrude_boss"
    depth_mm: Optional[float] = Field(default=None, gt=0)
    angle_deg: float = Field(default=360.0, gt=0, le=360.0)
    thickness_mm: Optional[float] = Field(default=None, gt=0)
    direction: bool = True
    merge: bool = True
    flip_cut: bool = False
    both_directions: bool = False
    start_offset_mm: float = 0.0
    unit: Literal["mm", "m"] = "mm"
    use_model_coords: bool = False
    expect_closed: bool = True
    axis_segment: Optional[Dict[str, Any]] = None
    feature_name: Optional[str] = None


class LiveCosmeticThreadInput(_LiveBase):
    edge_radius_mm: float = Field(gt=0)
    edge_radius_tol_mm: float = Field(default=0.25, gt=0)
    x_mm: Optional[float] = None
    y_mm: Optional[float] = None
    z_mm: Optional[float] = None
    pos_tol_mm: float = Field(default=1.0, gt=0)
    major_diameter_mm: float = Field(gt=0)
    blind_depth_mm: Optional[float] = Field(default=None, gt=0)
    callout: str = ""


class LiveEdgeFeatureInput(_LiveBase):
    operation: Literal["fillet", "chamfer"] = "fillet"
    radius_or_distance_mm: float = Field(gt=0)
    angle_deg: float = Field(default=45.0, gt=0, lt=90.0)
    curve_type: Optional[Literal["circle", "line"]] = None
    edge_radius_mm: Optional[float] = Field(default=None, gt=0)
    edge_radius_tol_mm: float = Field(default=0.25, gt=0)
    x_mm: Optional[float] = None
    y_mm: Optional[float] = None
    z_mm: Optional[float] = None
    pos_tol_mm: float = Field(default=0.75, gt=0)
    min_length_mm: Optional[float] = Field(default=None, ge=0)
    max_length_mm: Optional[float] = Field(default=None, gt=0)
    feature_name: Optional[str] = None


class LiveMaterialPropsInput(_LiveBase):
    material_name: Optional[str] = None
    material_db: str = ""
    description: Optional[str] = None
    material_label: Optional[str] = None
    part_filename: Optional[str] = None
    extra_properties: Optional[Dict[str, str]] = None


class LivePlanStvLayoutInput(_LiveBase):
    bbox_mm: Dict[str, float]
    paper_size: Literal["A2", "A3", "A4"] = "A3"
    num_views: int = Field(default=2, ge=1, le=3)
    scale: Optional[Tuple[float, float]] = None
    fit_lookups: Optional[List[Dict[str, Any]]] = None


class LiveNewStvDrawingInput(_LiveBase):
    output_path: str = Field(min_length=1)
    paper_size: Literal["A2", "A3", "A4"] = "A3"
    scale: Tuple[float, float] = (1.0, 1.0)
    template_path: Optional[str] = None
    overwrite: bool = True
    roughness: Optional[List[str]] = None
    default_chamfer: Optional[str] = None
    rev: Optional[str] = None
    date: Optional[str] = None
    description: Optional[str] = None
    designer: Optional[str] = None
    checker: Optional[str] = None
    approver: Optional[str] = None
    extra_properties: Optional[Dict[str, str]] = None


class LiveAddStvViewInput(_LiveBase):
    view_kind: Literal["model", "projected", "section", "broken_out", "rib_unhatch"] = "model"
    part_path: Optional[str] = None
    model_view_name: str = "*Front"
    parent_view_name: Optional[str] = None
    x_mm: float = 150.0
    y_mm: float = 180.0
    scale: Optional[Tuple[float, float]] = None
    label: str = "A"
    line_segments_mm: Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]] = None
    aligned: bool = False
    slice_only: bool = False
    flip_direction: bool = False
    spline_points_mm: Optional[List[Tuple[float, float]]] = None
    depth_mm: Optional[float] = Field(default=None, gt=0)
    polygon_points_mm: Optional[List[Tuple[float, float]]] = None
    hide_tangent_edges: bool = True
    display_mode: Literal["WIREFRAME", "HLV", "HLR", "SHADED_EDGES", "SHADED"] = "HLR"
    import_cosmetic_threads: bool = False
    paper_size: Literal["A2", "A3", "A4"] = "A3"


class LiveAddStvAnnotationsInput(_LiveBase):
    paper_size: Literal["A2", "A3", "A4"] = "A3"
    dimensions: List[Dict[str, Any]] = Field(default_factory=list)
    surface_finishes: List[Dict[str, Any]] = Field(default_factory=list)
    technical_notes: Optional[List[str]] = None
    notes_x_mm: Optional[float] = None
    notes_y_mm: Optional[float] = None


class LivePatchAnnotationInput(_LiveBase):
    action: Literal["list", "move"] = "list"
    paper_size: Literal["A2", "A3", "A4"] = "A3"
    identifier: Optional[str] = None
    new_x_mm: Optional[float] = None
    new_y_mm: Optional[float] = None
    dx_mm: float = 0.0
    dy_mm: float = 0.0


class LiveExportAuditStvInput(_LiveBase):
    paper_size: Literal["A2", "A3", "A4"] = "A3"
    pdf_path: str = Field(min_length=1)
    png_path: Optional[str] = None
    dpi: int = Field(default=180, ge=72, le=400)
    expected_tokens: Optional[List[str]] = None


# Persistent live state kept in-process for the MCP server (reduces per-step overhead to ~1-3s)
_LIVE_STATE: Dict[str, Any] = {
    "drawing_builder": None,
    "drawing_path": None,
    "views": {},
}


def _live_part_gate(model) -> Dict[str, Any]:
    """Gate 2: rebuild, zoom-to-fit on screen, and return body count, bbox_mm, feature health."""
    from scripts.sw_connect import get_com_member, zoom_document_to_fit
    from scripts.sw_measure import collect_bounding_box
    from scripts.sw_review import collect_model_summary

    try:
        model.ForceRebuild3(False)
    except Exception:
        pass
    zoom_document_to_fit(model)
    bodies = get_com_member(model, "GetBodies2", 0, True, default=None) or []
    summary = collect_model_summary(model)
    unhealthy = [
        {"name": f["name"], "type": f["type"], "error_code": f.get("error_code"), "is_warning": f.get("is_warning")}
        for f in summary.get("features", [])
        if f.get("health_status") != "healthy"
    ]
    bbox = None
    try:
        bbox = collect_bounding_box(model)
    except Exception:
        pass
    return {
        "body_count": len(bodies),
        "feature_count": summary.get("feature_count", 0),
        "unhealthy_features": unhealthy,
        "bbox_mm": bbox,
    }


def _active_part_live():
    from scripts.sw_connect import connect_solidworks_live, get_com_member

    sw, model, _ = connect_solidworks_live(version=2024, wait_seconds=5, return_metadata=True)
    if model is None or get_com_member(model, "GetType") != 1:
        raise RuntimeError("Active SolidWorks document must be a Part (.SLDPRT) for live 3D modeling.")
    return sw, model


def _active_drawing_builder(paper_size: str = "A3"):
    from scripts.sw_connect import connect_solidworks_live, get_com_member
    from scripts.sw_drawing_stv import STVDrawingBuilder

    sw, model, _ = connect_solidworks_live(version=2024, wait_seconds=5, return_metadata=True)
    if model is None or get_com_member(model, "GetType") != 3:
        raise RuntimeError("Active SolidWorks document must be a Drawing (.SLDDRW).")

    doc_path = str(get_com_member(model, "GetPathName", default="") or get_com_member(model, "GetTitle", default=""))
    cached = _LIVE_STATE.get("drawing_builder")
    if cached is not None and _LIVE_STATE.get("drawing_path") == doc_path:
        return cached
    builder = STVDrawingBuilder.from_open_drawing(sw, model, paper_size=paper_size)
    _LIVE_STATE["drawing_builder"] = builder
    _LIVE_STATE["drawing_path"] = doc_path
    return builder


def _find_view_by_name(drawing_doc, name: str):
    from scripts.sw_connect import get_com_member

    cached = _LIVE_STATE["views"].get(name)
    if cached is not None:
        return cached
    view = get_com_member(drawing_doc, "GetFirstView", default=None)
    while view is not None:
        vname = str(get_com_member(view, "Name", default=""))
        if vname.lower() == name.lower():
            _LIVE_STATE["views"][vname] = view
            return view
        view = get_com_member(view, "GetNextView", default=None)
    raise ValueError(f"Drawing view {name!r} not found in active drawing.")


def register_live_tools(mcp, run_locked, response_enum) -> None:
    """Register all 12 Feature-Level Live 3D & 2D STV tools onto the FastMCP server."""

    @mcp.tool(
        name="solidworks_live_connect",
        title="Connect SolidWorks 2024 Live Session",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    )
    def solidworks_live_connect(params: LiveConnectInput) -> str:
        """Connect to SolidWorks 2024 for visible, silent, popup-free live modeling with zombie/modal dialog diagnostics."""

        def op():
            from scripts.sw_connect import connect_solidworks_live, get_com_member

            sw, model, meta = connect_solidworks_live(
                version=params.version,
                wait_seconds=params.wait_seconds,
                allow_attach_fallback=params.allow_attach_fallback,
                silent_mode=params.silent_mode,
                visible=params.visible,
                user_control=params.user_control,
                return_metadata=True,
            )
            active_title = get_com_member(model, "GetTitle", default=None) if model is not None else None
            return {
                "status": "ok",
                "metadata": meta,
                "active_document": active_title,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_create_ref_plane",
        title="Create Reference Plane Live",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_create_ref_plane(params: LiveRefPlaneInput) -> str:
        """Create an offset or angled reference plane in the active SolidWorks part."""

        def op():
            from scripts.sw_connect import get_com_member
            from scripts.sw_part import create_ref_plane

            _, model = _active_part_live()
            feat = create_ref_plane(
                model,
                params.base_plane,
                offset_mm=params.offset_mm,
                flip_offset=params.flip_offset,
                angle_deg=params.angle_deg,
                axis_name=params.axis_name,
                name=params.name,
            )
            return {
                "status": "ok",
                "plane_name": str(get_com_member(feat, "Name", default=params.name or "")),
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_sketch_feature",
        title="Build 3D Sketch + Feature Live (Multi-Segment)",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_sketch_feature(params: LiveSketchFeatureInput) -> str:
        """Draw a multi-segment profile (lines, arcs, circles, centerlines, 3D-to-sketch coords) and execute extrude/revolve/rib live with Gate 1 math pre-check and Gate 2 health check."""

        def op():
            from scripts.sw_connect import get_com_member, mm
            from scripts.sw_part import (
                extrude_boss,
                extrude_cut,
                extrude_midplane,
                revolve_profile_on_plane,
                rib,
                sketch,
                sketch_profile_segments,
                validate_profile_segments,
            )

            # Gate 1: pure-Python validation BEFORE touching SolidWorks
            all_segs = list(params.segments)
            if params.axis_segment is not None:
                ax = dict(params.axis_segment)
                ax.setdefault("type", "centerline")
                all_segs.append(ax)
            val = validate_profile_segments(
                all_segs,
                expect_closed=(params.expect_closed and params.operation != "rib"),
            )
            if not val["ok"]:
                return {"status": "blocked", "gate": "math_pre_check", "validation": val}

            _, model = _active_part_live()
            if params.operation == "revolve_boss":
                feat, sk_ref = revolve_profile_on_plane(
                    model,
                    params.plane_name,
                    params.segments,
                    angle_deg=params.angle_deg,
                    axis_segment=params.axis_segment,
                    feature_name=params.feature_name,
                    unit=params.unit,
                    use_model_coords=params.use_model_coords,
                )
            else:
                with sketch(model, params.plane_name, add_to_db=True) as sk_ref:
                    sketch_profile_segments(
                        model,
                        all_segs,
                        unit=params.unit,
                        use_model_coords=params.use_model_coords,
                        expect_closed=(params.expect_closed and params.operation != "rib"),
                    )
                if params.operation == "extrude_boss":
                    if params.depth_mm is None:
                        raise ValueError("extrude_boss requires depth_mm")
                    feat = extrude_boss(
                        model,
                        sk_ref,
                        mm(params.depth_mm),
                        direction=params.direction,
                        merge=params.merge,
                        start_offset=mm(params.start_offset_mm),
                    )
                elif params.operation == "extrude_cut":
                    if params.depth_mm is None:
                        raise ValueError("extrude_cut requires depth_mm")
                    feat = extrude_cut(
                        model,
                        sk_ref,
                        mm(params.depth_mm),
                        direction=params.direction,
                        flip=params.flip_cut,
                        both_directions=params.both_directions,
                    )
                elif params.operation == "extrude_midplane":
                    if params.depth_mm is None:
                        raise ValueError("extrude_midplane requires depth_mm")
                    feat = extrude_midplane(model, sk_ref, mm(params.depth_mm))
                elif params.operation == "rib":
                    if params.thickness_mm is None:
                        raise ValueError("rib requires thickness_mm")
                    feat = rib(model, sk_ref, mm(params.thickness_mm), direction=params.direction)
                else:
                    raise ValueError(f"Unsupported operation: {params.operation}")

                if feat is None:
                    return {"status": "error", "operation": params.operation, "sketch": str(sk_ref)}
                if params.feature_name:
                    try:
                        feat.Name = params.feature_name
                    except Exception:
                        pass

            gate2 = _live_part_gate(model)
            return {
                "status": "ok",
                "operation": params.operation,
                "feature_name": str(get_com_member(feat, "Name", default=params.feature_name or "")),
                "sketch_name": str(sk_ref),
                "gate2": gate2,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_cosmetic_thread",
        title="Add Cosmetic Thread Live (SW2024 Safe)",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_cosmetic_thread(params: LiveCosmeticThreadInput) -> str:
        """Select a circular hole edge by 3D geometry and apply a Cosmetic Thread safely without COM Type Mismatch."""

        def op():
            from scripts.sw_connect import get_com_member
            from scripts.sw_part import add_cosmetic_thread_safe, find_edges_by_geometry

            _, model = _active_part_live()
            matched = find_edges_by_geometry(
                model,
                curve_type="circle",
                radius_mm=params.edge_radius_mm,
                radius_tol_mm=params.edge_radius_tol_mm,
                x_mm=params.x_mm,
                y_mm=params.y_mm,
                z_mm=params.z_mm,
                pos_tol_mm=params.pos_tol_mm,
            )
            if not matched:
                return {"status": "error", "error": "No circular edge matched geometry query."}
            feat = add_cosmetic_thread_safe(
                model,
                matched[0]["edge"],
                major_diameter_mm=params.major_diameter_mm,
                blind_depth_mm=params.blind_depth_mm,
                callout=params.callout,
            )
            gate2 = _live_part_gate(model)
            return {
                "status": "ok" if feat is not None else "error",
                "feature_name": str(get_com_member(feat, "Name", default="")) if feat is not None else None,
                "matched_edge_center_mm": matched[0]["center_mm"],
                "gate2": gate2,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_edge_feature",
        title="Apply Fillet or Chamfer by 3D Geometry Query",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_edge_feature(params: LiveEdgeFeatureInput) -> str:
        """Select edges by exact 3D curve type, radius, coordinates, or length and apply Fillet or Chamfer live."""

        def op():
            from scripts.sw_connect import get_com_member, mm
            from scripts.sw_part import chamfer, fillet, select_edges_by_geometry

            _, model = _active_part_live()
            count, matched = select_edges_by_geometry(
                model,
                curve_type=params.curve_type,
                radius_mm=params.edge_radius_mm,
                radius_tol_mm=params.edge_radius_tol_mm,
                x_mm=params.x_mm,
                y_mm=params.y_mm,
                z_mm=params.z_mm,
                pos_tol_mm=params.pos_tol_mm,
                min_length_mm=params.min_length_mm,
                max_length_mm=params.max_length_mm,
            )
            if count == 0:
                return {"status": "error", "selected_edges": 0, "error": "No edges matched geometry filter."}
            if params.operation == "fillet":
                feat = fillet(model, mm(params.radius_or_distance_mm))
            else:
                feat = chamfer(model, mm(params.radius_or_distance_mm), angle_deg=params.angle_deg)
            if feat is not None and params.feature_name:
                try:
                    feat.Name = params.feature_name
                except Exception:
                    pass
            gate2 = _live_part_gate(model)
            return {
                "status": "ok" if feat is not None else "error",
                "selected_edges": count,
                "feature_name": str(get_com_member(feat, "Name", default="")) if feat is not None else None,
                "gate2": gate2,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_apply_stv_material",
        title="Apply Material & STV Title Block Properties (Gate 3)",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    )
    def solidworks_live_apply_stv_material(params: LiveMaterialPropsInput) -> str:
        """Apply SolidWorks material and STV 2026 $PRPSHEET properties, rebuild, and return Gate 3 mass/volume verification."""

        def op():
            from scripts.sw_measure import collect_mass_properties
            from scripts.sw_part import apply_material_and_stv_properties

            _, model = _active_part_live()
            applied = apply_material_and_stv_properties(
                model,
                material_name=params.material_name,
                material_db=params.material_db,
                description=params.description,
                material_label=params.material_label,
                part_filename=params.part_filename,
                extra_properties=params.extra_properties,
            )
            gate2 = _live_part_gate(model)
            mass_props = None
            try:
                mass_props = collect_mass_properties(model)
            except Exception:
                pass
            return {"status": "ok", "applied": applied, "mass_properties": mass_props, "gate2": gate2}

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_plan_stv_layout",
        title="Plan STV 2026 2D Layout & Lookup Fits (Pure Python)",
        annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    )
    def solidworks_live_plan_stv_layout(params: LivePlanStvLayoutInput) -> str:
        """Deterministically compute STV A2/A3/A4 sheet scale, safe view positions clear of the title block, and exact ISO/STV fit deviations via fit_lookup.py."""
        from scripts.sw_drawing_stv import plan_view_layout, query_stv_fit

        def op():
            layout = plan_view_layout(
                params.bbox_mm,
                paper_size=params.paper_size,
                num_views=params.num_views,
                scale=params.scale,
            )
            fits = []
            for req in (params.fit_lookups or []):
                fits.append(query_stv_fit(float(req["nominal_mm"]), str(req["fit_class"])))
            return {"status": "ok", "layout": layout, "fits": fits}

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_new_stv_drawing",
        title="Create STV 2026 Drawing From Company Template Live",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_new_stv_drawing(params: LiveNewStvDrawingInput) -> str:
        """Safely copy-and-open company A2/A3/A4 STV 2026 .SLDDRW template, configure First-Angle + comma decimals + silent mode, and fill title block properties."""

        def op():
            from scripts.sw_connect import connect_solidworks_live
            from scripts.sw_drawing_stv import STVDrawingBuilder

            sw, _, _ = connect_solidworks_live(version=2024, wait_seconds=10, return_metadata=True)
            builder = STVDrawingBuilder.from_template(
                sw,
                params.output_path,
                paper_size=params.paper_size,
                scale=params.scale,
                template_path=params.template_path,
                overwrite=params.overwrite,
            )
            props_written = builder.set_title_block_properties(
                roughness=params.roughness,
                default_chamfer=params.default_chamfer,
                rev=params.rev,
                date=params.date,
                description=params.description,
                designer=params.designer,
                checker=params.checker,
                approver=params.approver,
                extra=params.extra_properties,
            )
            _LIVE_STATE["drawing_builder"] = builder
            _LIVE_STATE["drawing_path"] = str(params.output_path)
            _LIVE_STATE["views"] = {}
            return {
                "status": "ok",
                "output_path": str(params.output_path),
                "paper_size": params.paper_size,
                "scale": list(params.scale),
                "template_spec": builder.template_spec,
                "title_block_properties": props_written,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_add_stv_view",
        title="Add STV Drawing View / Section / Rib Unhatch Live",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_add_stv_view(params: LiveAddStvViewInput) -> str:
        """Add a model, projected, full/aligned/removed-slice section, broken-out section, or rib-unhatch mask to the active STV drawing and return its visible edge catalog summary."""

        def op():
            from scripts.sw_connect import get_com_member

            builder = _active_drawing_builder(params.paper_size)
            kind = params.view_kind
            if kind == "model":
                if not params.part_path:
                    raise ValueError("view_kind='model' requires part_path")
                view = builder.add_model_view(
                    params.part_path,
                    view_name=params.model_view_name,
                    x_mm=params.x_mm,
                    y_mm=params.y_mm,
                    scale=params.scale,
                    hide_tangent_edges=params.hide_tangent_edges,
                    display_mode=params.display_mode,
                )
            elif kind == "projected":
                if not params.parent_view_name:
                    raise ValueError("view_kind='projected' requires parent_view_name")
                parent = _find_view_by_name(builder.doc, params.parent_view_name)
                view = builder.add_projected_view(
                    parent,
                    x_mm=params.x_mm,
                    y_mm=params.y_mm,
                    hide_tangent_edges=params.hide_tangent_edges,
                    display_mode=params.display_mode,
                )
            elif kind == "section":
                if not params.parent_view_name or not params.line_segments_mm:
                    raise ValueError("view_kind='section' requires parent_view_name and line_segments_mm")
                parent = _find_view_by_name(builder.doc, params.parent_view_name)
                view = builder.add_section_view(
                    parent,
                    params.line_segments_mm,
                    x_mm=params.x_mm,
                    y_mm=params.y_mm,
                    label=params.label,
                    aligned=params.aligned,
                    slice_only=params.slice_only,
                    flip_direction=params.flip_direction,
                    hide_tangent_edges=params.hide_tangent_edges,
                    display_mode=params.display_mode,
                )
            elif kind == "broken_out":
                if not params.parent_view_name or not params.spline_points_mm or params.depth_mm is None:
                    raise ValueError("view_kind='broken_out' requires parent_view_name, spline_points_mm, depth_mm")
                view = _find_view_by_name(builder.doc, params.parent_view_name)
                builder.add_broken_out_section(view, params.spline_points_mm, depth_mm=params.depth_mm)
            elif kind == "rib_unhatch":
                if not params.parent_view_name or not params.polygon_points_mm:
                    raise ValueError("view_kind='rib_unhatch' requires parent_view_name and polygon_points_mm")
                view = _find_view_by_name(builder.doc, params.parent_view_name)
                builder.mask_longitudinal_rib_hatch(view, params.polygon_points_mm)
            else:
                raise ValueError(f"Unsupported view_kind: {kind}")

            if params.import_cosmetic_threads:
                builder.import_cosmetic_threads()

            vname = str(get_com_member(view, "Name", default=""))
            _LIVE_STATE["views"][vname] = view
            catalog = builder.get_view_edge_catalog(view, force_refresh=True)
            catalog_preview = [
                {k: v for k, v in item.items() if k != "entity"}
                for item in catalog[:60]
            ]
            return {
                "status": "ok",
                "view_name": vname,
                "edge_count": len(catalog),
                "edges_sample": catalog_preview,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_add_stv_annotations",
        title="Batch-Add Native STV Dimensions, Roughness & Notes Live",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_add_stv_annotations(params: LiveAddStvAnnotationsInput) -> str:
        """Batch-add native associative dimensions (with auto STV fit_lookup tolerances), Ra surface finish symbols, and Vietnamese technical notes to the open STV drawing without popups."""

        def op():
            builder = _active_drawing_builder(params.paper_size)
            dim_results = []
            for spec in params.dimensions:
                vname = spec["view_name"]
                view = _find_view_by_name(builder.doc, vname)
                catalog = builder.get_view_edge_catalog(view)
                entities = []
                for q in spec.get("edge_queries", []):
                    ent = builder.find_view_edge(
                        catalog,
                        kind=q.get("kind"),
                        radius_mm=q.get("radius_mm"),
                        center_mm=q.get("center_mm"),
                        mid_mm=q.get("mid_mm"),
                        min_length_mm=q.get("min_length_mm"),
                        tol_mm=float(q.get("tol_mm", 0.6)),
                    )
                    if ent is not None:
                        entities.append(ent)
                if not entities:
                    dim_results.append({"label": spec.get("label", ""), "ok": False, "error": "edge_query matched nothing"})
                    continue
                disp = builder.add_native_dim(
                    view,
                    entities,
                    float(spec["x_mm"]),
                    float(spec["y_mm"]),
                    kind=spec.get("kind", "auto"),
                    prefix=spec.get("prefix"),
                    suffix=spec.get("suffix"),
                    lower_text=spec.get("lower_text"),
                    fit_class=spec.get("fit_class"),
                    nominal_mm=spec.get("nominal_mm"),
                    min_tol_mm=spec.get("min_tol_mm"),
                    max_tol_mm=spec.get("max_tol_mm"),
                    primary_prec=spec.get("primary_prec"),
                    tol_prec=spec.get("tol_prec"),
                    label=spec.get("label", ""),
                )
                dim_results.append({"label": spec.get("label", ""), "ok": disp is not None})

            sf_results = []
            for sf in params.surface_finishes:
                view = _find_view_by_name(builder.doc, sf["view_name"])
                catalog = builder.get_view_edge_catalog(view)
                q = sf.get("edge_query")
                ent = (
                    builder.find_view_edge(
                        catalog,
                        kind=q.get("kind"),
                        radius_mm=q.get("radius_mm"),
                        center_mm=q.get("center_mm"),
                        mid_mm=q.get("mid_mm"),
                        tol_mm=float(q.get("tol_mm", 0.6)),
                    )
                    if q
                    else None
                )
                sym = builder.add_surface_finish(
                    view,
                    ent,
                    float(sf["x_mm"]),
                    float(sf["y_mm"]),
                    str(sf["ra_text"]),
                    symbol_type=int(sf.get("symbol_type", 1)),
                )
                sf_results.append({"ra_text": sf["ra_text"], "ok": sym is not None})

            notes_ok = None
            if params.technical_notes:
                note = builder.add_technical_notes(
                    params.technical_notes,
                    x_mm=params.notes_x_mm,
                    y_mm=params.notes_y_mm,
                )
                notes_ok = note is not None

            return {
                "status": "ok",
                "dimensions": dim_results,
                "surface_finishes": sf_results,
                "technical_notes_ok": notes_ok,
            }

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_patch_drawing_annotation",
        title="List or Incrementally Move Drawing Annotations Live",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_patch_drawing_annotation(params: LivePatchAnnotationInput) -> str:
        """List all annotations on the open drawing or move a dimension/note incrementally in ~2 seconds without rebuilding."""

        def op():
            builder = _active_drawing_builder(params.paper_size)
            if params.action == "list":
                items = [
                    {k: v for k, v in item.items() if k != "annotation"}
                    for item in builder.list_annotations()
                ]
                return {"status": "ok", "count": len(items), "annotations": items}
            if not params.identifier:
                raise ValueError("action='move' requires identifier")
            return builder.move_annotation(
                params.identifier,
                new_x_mm=params.new_x_mm,
                new_y_mm=params.new_y_mm,
                dx_mm=params.dx_mm,
                dy_mm=params.dy_mm,
            )

        return run_locked(op, response_enum(params.response_format))

    @mcp.tool(
        name="solidworks_live_export_and_audit_stv",
        title="Export STV PDF/PNG & Run Gate-4 PyMuPDF Audit",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    )
    def solidworks_live_export_and_audit_stv(params: LiveExportAuditStvInput) -> str:
        """Save the open STV drawing, export PDF + optional PNG, and run automated PyMuPDF collision, border, title-block, and STV decimal-comma audit (Gate 4)."""

        def op():
            from scripts.sw_drawing_stv import audit_drawing_pdf

            builder = _active_drawing_builder(params.paper_size)
            export_res = builder.save_and_export(
                pdf_path=params.pdf_path,
                png_path=params.png_path,
                dpi=params.dpi,
            )
            audit = None
            if export_res.get("pdf_ok"):
                audit = audit_drawing_pdf(
                    export_res["pdf_path"],
                    paper_size=params.paper_size,
                    expected_tokens=params.expected_tokens,
                )
            return {"status": "ok", "export": export_res, "audit": audit}

        return run_locked(op, response_enum(params.response_format))
