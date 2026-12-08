"""
SolidWorks 零件建模工具
提供草图绘制和特征创建的常用函数
"""
import weakref
from dataclasses import dataclass
from contextlib import contextmanager

try:
    from .sw_connect import get_com_member
    from .sw_live_preview import preview_checkpoint
    from .sw_preflight import import_com_dependencies
except ImportError:
    from sw_connect import get_com_member
    from sw_live_preview import preview_checkpoint
    from sw_preflight import import_com_dependencies


def _callout_variant():
    """
    构造 Select4 需要的空 Callout（Dispatch VARIANT）。

    sw_connect.create_empty_dispatch_variant 在测试替身里可能不存在，因此这里做
    防御式导入而不是模块级硬依赖：缺它就退回 None，Select4 仍可用（只是部分版本
    会报类型不匹配，此时 Select2 才是首选路径）。
    """
    try:
        from sw_connect import create_empty_dispatch_variant  # type: ignore
    except ImportError:
        try:
            from .sw_connect import create_empty_dispatch_variant  # type: ignore
        except ImportError:
            return None
    try:
        return create_empty_dispatch_variant()
    except Exception:
        return None

pythoncom, _win32com, VARIANT = import_com_dependencies()

PLANE_NAME_ALIASES = {
    "Front Plane": ["Front Plane", "前视基准面"],
    "Top Plane": ["Top Plane", "上视基准面"],
    "Right Plane": ["Right Plane", "右视基准面"],
    "前视基准面": ["前视基准面", "Front Plane"],
    "上视基准面": ["上视基准面", "Top Plane"],
    "右视基准面": ["右视基准面", "Right Plane"],
}

SKETCH_NAME_PREFIX_ALIASES = {
    "Sketch": "草图",
    "草图": "Sketch",
}


@dataclass
class SketchSelectionRef:
    """
    记录草图对象引用，避免后续只能靠 SelectByID2("SKETCH") 按名称反查。

    SolidWorks 2024 中文版中，按名称选择 SKETCH 可能持续返回 False。创建草图时
    保存对象引用，后续特征创建可直接 Select2 草图、草图特征或轮廓。
    """

    name: str
    sketch: object = None
    feature: object = None
    contours: tuple = ()
    regions: tuple = ()
    segments: tuple = ()
    source: str = ""

    def __str__(self):
        """保持与旧代码中普通草图名称字符串相近的表现。"""
        return self.name

    def __eq__(self, other):
        """与草图名字符串比较时按名称等价，保持向后兼容。"""
        if isinstance(other, SketchSelectionRef):
            return self.name == other.name
        if isinstance(other, str):
            return self.name == other
        return NotImplemented

    def __hash__(self):
        return hash(self.name)


class _SketchCacheEntry:
    """
    单个文档的草图选择缓存条目。

    同时保留 model 的弱引用与 ``_oleobj_`` 的标识，用于判定缓存是否仍然对应当前
    文档。仅用 ``id(ole_object)`` 作键是不可靠的：COM 代理被 GC 后 CPython 会复用
    内存地址，旧条目可能错误命中新文档，从而把草图特征建到错误的文档上。
    """

    __slots__ = ("model_ref", "ole_id", "sketches", "fingerprint")

    def __init__(self, model, ole_id):
        self.model_ref = _weak_model(model)
        self.ole_id = ole_id
        self.sketches = {}
        self.fingerprint = None

    def matches(self, model, ole_id):
        """@brief 判断该条目是否仍对应当前模型。"""
        if ole_id is not None and self.ole_id is not None:
            if ole_id != self.ole_id:
                return False
        if self.model_ref is None:
            # 该版本 COM 代理不支持弱引用，只能依赖 _oleobj_ 标识。
            return ole_id is not None and ole_id == self.ole_id
        alive = self.model_ref()
        if alive is None:
            return False
        return alive is model


def _weak_model(model):
    """@brief 尽力创建模型的弱引用；不支持时返回 None。"""
    try:
        return weakref.ref(model)
    except TypeError:
        return None


def _document_fingerprint(model):
    """
    读取所属文档的指纹（标题 + 路径）。

    用于检测"当前活动文档已经换成别的文档"，此时旧缓存必须整体失效。
    """
    try:
        document = get_com_member(model, "GetTitle"), get_com_member(model, "GetPathName")
    except Exception:
        return None
    return document


_SKETCH_SELECTION_CACHE = {}
_SKETCH_CACHE_LIMIT = 32


def clear_sketch_selection_cache(model=None):
    """
    清理草图选择缓存。

    参数:
        model: 指定文档时只清理该文档的条目；None 时清空全部。

    说明:
        长跑进程（例如常驻 MCP server）必须调用本函数，否则缓存会一直持有已关闭
        文档的 ISketch COM 对象，导致 SolidWorks 侧无法释放文档。
    """
    if model is None:
        _SKETCH_SELECTION_CACHE.clear()
        return
    key = _model_cache_key(model)
    _SKETCH_SELECTION_CACHE.pop(key, None)


def _prune_sketch_cache():
    """@brief 淘汰已失效条目；条目数超限时按插入顺序丢弃最旧项。"""
    for key, entry in list(_SKETCH_SELECTION_CACHE.items()):
        if entry.model_ref is not None and entry.model_ref() is None:
            _SKETCH_SELECTION_CACHE.pop(key, None)
    while len(_SKETCH_SELECTION_CACHE) > _SKETCH_CACHE_LIMIT:
        try:
            _SKETCH_SELECTION_CACHE.pop(next(iter(_SKETCH_SELECTION_CACHE)))
        except StopIteration:
            break


def _get_sketch_cache_entry(model, create=False):
    """@brief 取得（或创建）当前模型的缓存条目，自动识别文档切换。"""
    ole_id = _model_cache_key(model)
    entry = _SKETCH_SELECTION_CACHE.get(ole_id)
    if entry is not None and entry.matches(model, ole_id) and entry.fingerprint == _document_fingerprint(model):
        return entry
    if not create:
        return None
    # 文档已切换或地址已被复用：丢弃旧条目，避免跨文档误命中。
    _prune_sketch_cache()
    entry = _SketchCacheEntry(model, ole_id)
    entry.fingerprint = _document_fingerprint(model)
    _SKETCH_SELECTION_CACHE[ole_id] = entry
    return entry


# ============================================================
# 草图操作
# ============================================================

def _empty_callout():
    """创建兼容 SelectByID2 的空 Callout 参数。"""
    return VARIANT(pythoncom.VT_DISPATCH, None)


def _select_by_id(extension, entity_name, entity_type, append=False, mark=0):
    """
    统一封装 SelectByID2，避免 None 在部分 SolidWorks 版本中触发类型不匹配。

    参数:
        extension: ModelDocExtension 对象
        entity_name: 实体名称
        entity_type: 实体类型字符串
        append: 是否追加选择
        mark: 选择标记

    返回:
        bool
    """
    return extension.SelectByID2(
        entity_name, entity_type, 0, 0, 0, append, mark, _empty_callout(), 0
    )


def _get_plane_name_candidates(plane_name):
    """
    获取基准面的候选名称列表

    参数:
        plane_name: 用户提供的基准面名称

    返回:
        list[str]
    """
    return PLANE_NAME_ALIASES.get(plane_name, [plane_name])


def _get_sketch_name_candidates(sketch_name):
    """
    获取草图名称候选列表，自动兼容中英文前缀。

    参数:
        sketch_name: 草图名称

    返回:
        list[str]
    """
    sketch_name = str(sketch_name)
    candidates = [sketch_name]
    for prefix, alias in SKETCH_NAME_PREFIX_ALIASES.items():
        if sketch_name.startswith(prefix):
            alias_name = alias + sketch_name[len(prefix):]
            if alias_name not in candidates:
                candidates.append(alias_name)
    return candidates


def _as_tuple(value):
    """把 COM 返回的单对象、SAFEARRAY 或 None 统一成 tuple。"""
    if value is None:
        return ()
    if isinstance(value, tuple):
        return tuple(item for item in value if item is not None)
    if isinstance(value, list):
        return tuple(item for item in value if item is not None)
    return (value,)


def _safe_com_member(obj, attr_name, *args, default=None):
    """读取 COM 成员，失败时返回默认值，避免排障路径再次抛 COM 异常。"""
    if obj is None:
        return default
    try:
        value = get_com_member(obj, attr_name, *args)
        return default if value is None else value
    except Exception:
        return default


def _model_cache_key(model):
    """生成仅用于当前 Python 进程的模型缓存键。"""
    ole_object = getattr(model, "_oleobj_", None)
    if ole_object is not None:
        return id(ole_object)
    return id(model)


def _cache_name_variants(sketch_name):
    """生成草图缓存名称，兼容中英文默认草图名前缀。"""
    variants = []
    for candidate in _get_sketch_name_candidates(sketch_name):
        if candidate not in variants:
            variants.append(candidate)
    return variants


def _cache_sketch_ref(model, sketch_ref):
    """缓存草图对象引用，后续可跳过 SelectByID2("SKETCH")。"""
    if not sketch_ref or not sketch_ref.name:
        return sketch_ref
    entry = _get_sketch_cache_entry(model, create=True)
    for candidate in _cache_name_variants(sketch_ref.name):
        entry.sketches[candidate] = sketch_ref
    return sketch_ref


def _find_cached_sketch_ref(model, sketch_name):
    """从当前进程缓存中查找草图对象引用。"""
    if isinstance(sketch_name, SketchSelectionRef):
        return sketch_name

    entry = _get_sketch_cache_entry(model, create=False)
    if entry is None:
        return None
    for candidate in _cache_name_variants(sketch_name):
        cached = entry.sketches.get(candidate)
        if cached:
            return cached
    return None


def _capture_sketch_ref(model, sketch_obj=None, fallback="Sketch1", source=""):
    """从活动草图或给定草图对象中提取可复用的选择引用。"""
    if sketch_obj is None:
        sketch_obj = _safe_com_member(model.SketchManager, "ActiveSketch")
    if sketch_obj is None:
        return None

    sketch_name = _safe_com_member(sketch_obj, "Name", default=fallback) or fallback
    sketch_ref = SketchSelectionRef(
        name=sketch_name,
        sketch=sketch_obj,
        feature=_safe_com_member(sketch_obj, "GetFeature"),
        contours=_as_tuple(_safe_com_member(sketch_obj, "GetSketchContours")),
        regions=_as_tuple(_safe_com_member(sketch_obj, "GetSketchRegions")),
        segments=_as_tuple(_safe_com_member(sketch_obj, "GetSketchSegments")),
        source=source,
    )
    return _cache_sketch_ref(model, sketch_ref)


def _refresh_sketch_ref(sketch_ref):
    """退出草图后再次刷新 Feature/Contour 引用。"""
    if not sketch_ref or sketch_ref.sketch is None:
        return sketch_ref
    feature = _safe_com_member(sketch_ref.sketch, "GetFeature")
    contours = _as_tuple(_safe_com_member(sketch_ref.sketch, "GetSketchContours"))
    regions = _as_tuple(_safe_com_member(sketch_ref.sketch, "GetSketchRegions"))
    segments = _as_tuple(_safe_com_member(sketch_ref.sketch, "GetSketchSegments"))
    if feature is not None:
        sketch_ref.feature = feature
    if contours:
        sketch_ref.contours = contours
    if regions:
        sketch_ref.regions = regions
    if segments:
        sketch_ref.segments = segments
    return sketch_ref


def _select_first_candidate(extension, candidate_names, entity_type, append=False, mark=0):
    """
    按候选名称列表依次尝试选择实体。

    参数:
        extension: ModelDocExtension 对象
        candidate_names: 候选名称列表
        entity_type: 实体类型字符串
        append: 是否追加选择
        mark: 选择标记

    返回:
        str | None
    """
    for candidate_name in candidate_names:
        if _select_by_id(extension, candidate_name, entity_type, append=append, mark=mark):
            return candidate_name
    return None


def _get_selection_count(model):
    """
    获取当前选择集中的对象数量。

    参数:
        model: IModelDoc2 对象

    返回:
        int
    """
    selection_manager = model.SelectionManager
    count_member = getattr(selection_manager, "GetSelectedObjectCount2")
    return count_member(-1) if callable(count_member) else int(count_member)


def _select_com_object(obj, append=False, mark=0):
    """使用对象自身 Select2/Select4 选择，优先避开 SelectByID2 名称解析。"""
    if obj is None:
        return False
    for method_name in ("Select2", "Select4"):
        method = getattr(obj, method_name, None)
        if not method:
            continue
        try:
            if method_name == "Select2":
                if bool(method(append, mark)):
                    return True
            elif bool(method(append, _empty_callout())):
                return True
        except Exception:
            continue
    return False


def _select_any_object(objects, append=False, mark=0):
    """从一组 COM 对象里尽量选择全部对象，至少选中一个即视为成功。"""
    selected_count = 0
    for obj in _as_tuple(objects):
        if _select_com_object(obj, append=(append or selected_count > 0), mark=mark):
            selected_count += 1
    return selected_count > 0


def _select_sketch_ref(model, sketch_ref, mark=0):
    """
    按稳定优先级选择草图引用。

    轮廓/区域更接近 FeatureExtrusion3 需要的预选对象；不可用时再回退草图
    Feature 或 Sketch 对象。
    """
    if not sketch_ref:
        return False
    model.ClearSelection2(True)
    _refresh_sketch_ref(sketch_ref)
    for objects in (
        sketch_ref.feature,
        sketch_ref.sketch,
        sketch_ref.contours,
        sketch_ref.regions,
        sketch_ref.segments,
    ):
        if _select_any_object(objects, append=False, mark=mark):
            return True
        model.ClearSelection2(True)
    return False


def _select_sketch_feature_by_name(model, sketch_name, mark=0):
    """通过 FeatureByName 找到草图特征后对象级选择。"""
    for candidate in _get_sketch_name_candidates(sketch_name):
        feature = _safe_com_member(model, "FeatureByName", candidate)
        if feature and _select_com_object(feature, append=False, mark=mark):
            return candidate
    return None


def _ensure_sketch_selected(model, sketch_name):
    """
    确保拉伸/切除前已有可用的草图选择。

    参数:
        model: IModelDoc2 对象
        sketch_name: 草图名称

    返回:
        str
    """
    if str(sketch_name) == "__current_selection__" and _get_selection_count(model) > 0:
        return "__current_selection__"

    active_ref = _capture_sketch_ref(model, fallback=str(sketch_name), source="active")
    if active_ref and _select_sketch_ref(model, active_ref):
        return active_ref.name

    cached_ref = _find_cached_sketch_ref(model, sketch_name)
    if cached_ref and _select_sketch_ref(model, cached_ref):
        return cached_ref.name

    selected_feature = _select_sketch_feature_by_name(model, sketch_name)
    if selected_feature:
        return selected_feature

    selected_sketch = _select_first_candidate(
        model.Extension, _get_sketch_name_candidates(sketch_name), "SKETCH"
    )
    if not selected_sketch:
        model.ClearSelection2(True)
        raise ValueError(
            f"Unable to select sketch: {sketch_name}. Tried active sketch object, cached sketch object, "
            "FeatureByName, and SelectByID2('SKETCH')."
        )
    return selected_sketch


def start_sketch(model, plane_name="Front Plane"):
    """
    在指定基准面上开始草图

    参数:
        model: IModelDoc2
        plane_name: 基准面名称
            英文: "Front Plane", "Top Plane", "Right Plane"
            中文: "前视基准面", "上视基准面", "右视基准面"
    """
    model.ClearSelection2(True)

    selected_plane = _select_first_candidate(
        model.Extension, _get_plane_name_candidates(plane_name), "PLANE"
    )
    if selected_plane:
        model.SketchManager.InsertSketch(True)
        return selected_plane

    raise ValueError(f"Unable to select reference plane: {plane_name}")


def end_sketch(model):
    """
    退出当前草图，并返回可复用的草图选择引用。

    返回值兼容旧调用：调用者可以忽略它；需要稳定选择时可传给
    `extrude_boss()` / `extrude_cut()` 等特征函数。
    """
    sketch_ref = _capture_sketch_ref(model, source="end_sketch")
    model.SketchManager.InsertSketch(True)
    preview_checkpoint(model)
    return _cache_sketch_ref(model, _refresh_sketch_ref(sketch_ref))


@contextmanager
def add_to_db_context(model, enabled=True):
    """Context manager to temporarily set SketchManager.AddToDB and always restore it."""
    sm = model.SketchManager
    prev = None
    try:
        prev = bool(sm.AddToDB)
    except Exception:
        prev = None
    try:
        sm.AddToDB = bool(enabled)
    except Exception:
        pass
    try:
        yield sm
    finally:
        if prev is not None:
            try:
                sm.AddToDB = prev
            except Exception:
                pass


@contextmanager
def sketch(model, plane_name="Front Plane", *, add_to_db=False):
    """
    草图上下文管理器。

    示例:
        with sketch(model, "Front Plane") as sketch_ref:
            sketch_circle(model, 0, 0, mm(25))
        extrude_boss(model, sketch_ref, mm(50))

    产出值:
        SketchSelectionRef。它保留了草图对象引用和轮廓/区域集合，后续特征可直接
        用对象自身 Select2 建立选择集，无需依赖 SelectByID2 按名称反查——后者在
        中文版或重建后可能持续返回 False。它的 __str__ 返回草图名，所以把它当
        字符串传给旧代码（例如 "Sketch1" 的比较或格式化）同样成立。
    """
    start_sketch(model, plane_name)
    sketch_ref = None
    prev_add_to_db = None
    if add_to_db:
        try:
            prev_add_to_db = bool(model.SketchManager.AddToDB)
            model.SketchManager.AddToDB = True
        except Exception:
            prev_add_to_db = None
    try:
        sketch_ref = _capture_sketch_ref(model, source="context")
        yield sketch_ref if sketch_ref else current_sketch_name(model)
    finally:
        if add_to_db and prev_add_to_db is not None:
            try:
                model.SketchManager.AddToDB = prev_add_to_db
            except Exception:
                pass
        finished_ref = end_sketch(model)
        if sketch_ref and finished_ref:
            sketch_ref.feature = finished_ref.feature
            sketch_ref.contours = finished_ref.contours
            sketch_ref.regions = finished_ref.regions
            sketch_ref.segments = finished_ref.segments
            _cache_sketch_ref(model, sketch_ref)


def current_sketch_name(model, fallback="Sketch1"):
    """
    获取当前草图名称。

    参数:
        model: IModelDoc2
        fallback: 无法读取当前草图时返回的默认名称
    """
    active_sketch = model.SketchManager.ActiveSketch
    if active_sketch:
        return active_sketch.Name
    return fallback


def sketch_line(model, x1, y1, x2, y2):
    """画直线（单位: 米）"""
    return model.SketchManager.CreateLine(x1, y1, 0, x2, y2, 0)


def sketch_rectangle(model, cx, cy, w, h):
    """以中心点画矩形（单位: 米）"""
    return model.SketchManager.CreateCenterRectangle(
        cx, cy, 0, cx + w / 2, cy + h / 2, 0
    )


def sketch_corner_rectangle(model, x1, y1, x2, y2):
    """以对角线画矩形（单位: 米）"""
    return model.SketchManager.CreateCornerRectangle(x1, y1, 0, x2, y2, 0)


def sketch_circle(model, cx, cy, radius):
    """画圆（单位: 米）"""
    return model.SketchManager.CreateCircleByRadius(cx, cy, 0, radius)


def sketch_arc(model, cx, cy, x1, y1, x2, y2, direction=1):
    """
    画圆弧

    参数:
        cx, cy: 圆心坐标（米）
        x1, y1: 起点坐标
        x2, y2: 终点坐标
        direction: 1=逆时针, -1=顺时针
    """
    return model.SketchManager.CreateArc(cx, cy, 0, x1, y1, 0, x2, y2, 0, direction)


def sketch_polygon(model, cx, cy, radius, sides=6):
    """画正多边形（内切圆方式）"""
    return model.SketchManager.CreatePolygon(cx, cy, 0, cx + radius, cy, 0, sides, True)


def sketch_slot(model, x1, y1, x2, y2, radius):
    """画槽口"""
    return model.SketchManager.CreateSketchSlot(
        0,  # swSketchSlotCreationType_e: 0=Straight
        radius, radius,  # 宽度
        x1, y1, 0,
        x2, y2, 0,
        0, 0, 0,
        1, False
    )


def sketch_spline(model, points):
    """
    画样条曲线

    参数:
        points: [(x1,y1), (x2,y2), ...] 控制点列表（单位: 米）
    """
    import array
    point_array = array.array('d')
    for x, y in points:
        point_array.extend([x, y, 0.0])
    return model.SketchManager.CreateSpline2(point_array, False)


def auto_dimension_sketch(model, sketch=None, sketch_segments=None):
    """@brief 按官方 AutoDimension2 流程为当前草图创建真实模型尺寸。

    SolidWorks 的工程图 ``InsertModelAnnotations`` 只能导入模型中已有的
    显示尺寸，不能凭空为拉伸深度或矩形轮廓生成尺寸。该函数在草图编辑态
    选择水平/垂直基准线，再调用 ``ISketch.AutoDimension2``，因此生成的尺寸
    会成为模型的真实 DisplayDimension，可被工程图导入并复核。

    返回值包含 ``status_code``（官方约定 0 表示成功）、选择数量和是否创建
    尺寸的可审计信息。函数不会把失败伪装成成功。
    """
    active = sketch or _safe_com_member(model.SketchManager, "ActiveSketch")
    if active is None:
        return {"status": "blocked", "status_code": None, "error_code": "SKETCH_NOT_ACTIVE", "selected": 0}

    def segments():
        supplied = _as_tuple(sketch_segments)
        if supplied:
            return supplied
        for name in ("GetSketchSegments", "IGetSketchSegments"):
            value = _safe_com_member(active, name)
            result = _as_tuple(value)
            if result:
                return result
        return ()

    horizontal = None
    vertical = None
    for segment in segments():
        try:
            start = get_com_member(segment, "GetStartPoint2")
            end = get_com_member(segment, "GetEndPoint2")
            dx = abs(float(get_com_member(start, "X")) - float(get_com_member(end, "X")))
            dy = abs(float(get_com_member(start, "Y")) - float(get_com_member(end, "Y")))
        except Exception:
            continue
        if dx > dy and horizontal is None:
            horizontal = segment
        elif dy > dx and vertical is None:
            vertical = segment

    model.ClearSelection2(True)
    selected = 0
    # SW2024 swAutodimMark_e：2=水平基准，4=垂直基准。
    # 官方示例要求垂直线作为水平基准、水平线作为垂直基准。
    for segment, mark in ((vertical, 2), (horizontal, 4)):
        if segment is None:
            continue
        try:
            if bool(segment.Select3(selected > 0, mark, _empty_callout())):
                selected += 1
        except Exception:
            try:
                if bool(segment.Select4(selected > 0, _empty_callout())):
                    selected += 1
            except Exception:
                pass

    status_code = None
    try:
        # swAutodimEntitiesAll=1, Baseline=1, Below=-1, Left=-1。
        status_code = int(get_com_member(active, "AutoDimension2", 1, 1, -1, 1, -1))
    except Exception as exc:
        model.ClearSelection2(True)
        return {
            "status": "failed",
            "status_code": None,
            "error_code": "SKETCH_AUTODIMENSION_CALL_FAILED",
            "error": str(exc),
            "selected": selected,
        }
    try:
        model.GraphicsRedraw2()
    except Exception:
        pass
    model.ClearSelection2(True)
    return {
        "status": "pass" if status_code == 0 else "blocked",
        "status_code": status_code,
        "error_code": None if status_code == 0 else "SKETCH_AUTODIMENSION_REJECTED",
        "selected": selected,
    }


def add_dimension(model, x, y):
    """在指定位置添加尺寸标注"""
    return model.AddDimension2(x, y, 0)


def add_sketch_relation(model, relation_type):
    """
    添加草图几何关系

    常用 relation_type:
        "sgFIXED", "sgHORIZONTAL", "sgVERTICAL", "sgCOLINEAR",
        "sgPARALLEL", "sgPERPENDICULAR", "sgTANGENT", "sgCONCENTRIC",
        "sgEQUAL", "sgSYMMETRIC", "sgMIDPOINT", "sgCOINCIDENT"
    """
    return model.SketchAddConstraints(relation_type)


# ============================================================
# 特征操作
# ============================================================

def extrude_boss(model, sketch_name, depth, direction=True, merge=True, start_offset=0.0):
    """
    凸台拉伸

    参数:
        model: IModelDoc2
        sketch_name: 草图名称（如 "Sketch1"）
        depth: 拉伸深度（米）
        direction: True=反转默认方向；凸台默认沿草图法向
        merge: True=合并结果
        start_offset: 从草图法向偏移起点（米）；负数反向，默认保持原行为
    """
    _ensure_sketch_selected(model, sketch_name)
    feature = model.FeatureManager.FeatureExtrusion3(
        True,         # Sd: 单向拉伸
        False,        # Flip
        direction,    # Dir: 拉伸方向
        0,            # T1: Blind
        0,            # T2: Blind
        depth,        # D1
        0.0,          # D2
        False,        # Dchk1
        False,        # Dchk2
        False,        # Ddir1
        False,        # Ddir2
        0.0,          # Dang1
        0.0,          # Dang2
        False,        # OffsetReverse1
        False,        # OffsetReverse2
        False,        # TranslateSurface1
        False,        # TranslateSurface2
        merge,        # Merge
        False,        # UseFeatScope
        True,         # UseAutoSelect
        3 if start_offset else 0,  # swStartOffset=3，SW2026 原厂枚举核对
        abs(start_offset),
        start_offset < 0
    )
    if feature is not None:
        preview_checkpoint(model)
    return feature


def extrude_cut(model, sketch_name, depth, direction=True, flip=False, both_directions=False):
    """
    切除拉伸

    参数:
        model: IModelDoc2
        sketch_name: 草图名称
        depth: 切除深度（米），0 表示完全贯穿
        direction: True=反转默认方向；切除默认逆草图法向
        flip: True=切除轮廓外侧，False=切除轮廓内侧
        both_directions: 两个方向使用同样终止条件，默认保持单向行为
    """
    _ensure_sketch_selected(model, sketch_name)
    if depth == 0:
        # 完全贯穿
        end_condition = 1  # swEndCondThroughAll
        depth = 0.01  # 占位值
    else:
        end_condition = 0  # swEndCondBlind

    feature = model.FeatureManager.FeatureCut4(
        not both_directions, bool(flip), bool(direction),  # Sd, Flip, Dir
        end_condition, end_condition if both_directions else 0, depth, depth if both_directions else 0,
        False, False, False, False, 0.0, 0.0,
        False, False, False, False, False,
        True, True, False, False,  # assembly-scope flags -> False for part docs
        False, 0, 0, False, False
    )
    if feature is not None:
        preview_checkpoint(model)
    return feature


def extrude_midplane(model, sketch_name, total_depth):
    """
    中面拉伸（两侧对称拉伸）

    参数:
        total_depth: 总深度（米），每侧为 total_depth/2
    """
    _ensure_sketch_selected(model, sketch_name)
    return model.FeatureManager.FeatureExtrusion3(
        True,         # Sd: 单向定义，终止条件控制为中面
        False,        # Flip
        True,         # Dir
        6,            # T1: swEndCondMidPlane
        0,            # T2
        total_depth,  # D1
        0.0,          # D2
        False,        # Dchk1
        False,        # Dchk2
        False,        # Ddir1
        False,        # Ddir2
        0.0,          # Dang1
        0.0,          # Dang2
        False,        # OffsetReverse1
        False,        # OffsetReverse2
        False,        # TranslateSurface1
        False,        # TranslateSurface2
        True,         # Merge
        False,        # UseFeatScope
        True,         # UseAutoSelect
        0,            # T0
        0.0,          # StartOffset
        False         # FlipStartOffset
    )


def revolve_boss(model, sketch_name, angle_rad, axis_sketch_name=None):
    """
    旋转凸台

    参数:
        sketch_name: 轮廓草图名称
        angle_rad: 旋转角度（弧度），2*pi 表示 360 度
        axis_sketch_name: 旋转轴草图名称（None 则需预先选择轴线）
    """
    _ensure_sketch_selected(model, sketch_name)
    return model.FeatureManager.FeatureRevolve2(
        True, True, False,
        False, False, False,
        0, 0,
        angle_rad, 0,
        False, False,
        0.0, 0.0,
        0, 0, 0, True, True, True
    )


def fillet(model, radius, edges=None):
    """
    倒圆角（恒定半径）。

    参数:
        model: IModelDoc2
        radius: 圆角半径（米）
        edges: 预先选择的边线列表，None 则使用当前选择集

    返回:
        IFeature 或 None。

    说明:
        IFeatureManager::FeatureFillet 只接受 4 个参数：
        ``(Options, Radius, R1, R2)``。传 7 个参数（在末尾补 None）会在
        SolidWorks 2024/2026 上抛 "非选择性的参数"（0x8002000F），这是旧文档和
        早期封装误导的地方——已在真机实测确认。

        调用前必须先建立边线选择集；选择集为空时 SolidWorks 会对"当前轮廓"
        执行圆角，产生难以排查的错误特征。因此这里显式校验选择集。
    """
    if edges is not None:
        for edge in edges:
            try:
                edge.Select2(True, 0)
            except Exception:
                try:
                    edge.Select4(True, _callout_variant())
                except Exception:
                    continue
    if _get_selection_count(model) <= 0:
        raise ValueError(
            "Fillet requires edges to be selected first. Use select_edges() to filter by geometry, "
            "or call solidworks_list_edges to inspect available edges."
        )
    return model.FeatureManager.FeatureFillet(195, radius, 0, 0)


def chamfer(model, distance, angle_deg=45):
    """
    倒角

    参数:
        distance: 倒角距离（米）
        angle_deg: 倒角角度（度）
    """
    import math
    angle_rad = angle_deg * math.pi / 180.0
    return model.FeatureManager.InsertFeatureChamfer(
        4, 1, distance, angle_rad, 0, 0, 0, 0
    )


def linear_pattern(model, feature_name, d1_x, d1_y, d1_z, d1_spacing, d1_count,
                    d2_x=0, d2_y=0, d2_z=0, d2_spacing=0, d2_count=1):
    """
    线性阵列

    参数:
        feature_name: 要阵列的特征名称
        d1_*: 方向1 的方向向量、间距（米）和数量
        d2_*: 方向2（可选）
    """
    try:
        from .sw_pattern import linear_pattern as create_pattern
    except ImportError:
        from sw_pattern import linear_pattern as create_pattern
    return create_pattern(model, feature_name, (d1_x, d1_y, d1_z), d1_spacing, d1_count,
        (d2_x, d2_y, d2_z), d2_spacing, d2_count)


def circular_pattern(model, feature_name, axis_name, angle_rad, count, equal_spacing=True):
    """
    圆形阵列

    参数:
        feature_name: 要阵列的特征名称
        axis_name: 旋转轴名称
        angle_rad: 总角度（弧度）
        count: 实例数量
        equal_spacing: True=等间距
    """
    try:
        from .sw_pattern import circular_pattern as create_pattern
    except ImportError:
        from sw_pattern import circular_pattern as create_pattern
    return create_pattern(model, feature_name, axis_name, angle_rad, count, equal_spacing)


def shell(model, thickness, faces_to_remove=None):
    """
    抽壳

    参数:
        thickness: 壁厚（米）
        faces_to_remove: 需预先选择要移除的面
    """
    return model.FeatureManager.InsertFeatureShell(thickness, False)


def mirror_feature(model, feature_name, mirror_plane_name):
    """
    镜像特征

    参数:
        feature_name: 要镜像的特征名称
        mirror_plane_name: 镜像基准面名称
    """
    _select_by_id(model.Extension, feature_name, "BODYFEATURE", mark=4)
    _select_by_id(model.Extension, mirror_plane_name, "PLANE", append=True, mark=1)
    return model.FeatureManager.InsertMirrorFeature2(False, False, False, False, 0)


def hole_wizard(model, hole_type, standard, fastener_type, size, depth, x, y, z):
    """
    异型孔向导（简化版）
    注意：完整的异型孔向导参数复杂，建议参考 API 文档调整
    """
    # 异型孔向导需要通过 FeatureManager.HoleWizard5 调用
    # 具体参数取决于孔类型，此处提供框架
    pass


def rib(model, sketch_name, thickness, direction=True):
    """
    筋特征

    参数:
        sketch_name: 筋轮廓草图名称
        thickness: 筋厚度（米）
        direction: 是否采用双侧厚度（Is2Sided）；历史参数名保留，不表示材料方向

    返回:
        本次新增的 Rib 特征；未创建时返回 None。InsertRib 本身返回 VOID。
    """
    def rib_features():
        features = {}
        feature = get_com_member(model, "FirstFeature")
        while feature is not None:
            if get_com_member(feature, "GetTypeName2") == "Rib":
                features[str(feature.Name)] = feature
            feature = get_com_member(feature, "GetNextFeature")
        return features

    _ensure_sketch_selected(model, sketch_name)
    previous = set(rib_features())
    model.FeatureManager.InsertRib(
        direction, False, thickness, 0, False, False, False, 0, False, False
    )
    created = [feature for name, feature in rib_features().items() if name not in previous]
    if len(created) > 1:
        raise RuntimeError("InsertRib created multiple rib features; cannot uniquely identify the result")
    return created[0] if created else None


# ---------------------------------------------------------------------------
# Practical 3D Live Modeling Helpers (verified on SW 2024: LJT04.22 / LJT05.06)
# ---------------------------------------------------------------------------


def sketch_centerline(model, x1, y1, x2, y2):
    """Draw a construction centerline in the active sketch (units: meters)."""
    return model.SketchManager.CreateCenterLine(x1, y1, 0, x2, y2, 0)


def sketch_tangent_arc(model, x1, y1, x2, y2, *, arc_type=1):
    """Draw a tangent arc in the active sketch (units: meters; arc_type=1 forward)."""
    return model.SketchManager.CreateTangentArc(x1, y1, 0, x2, y2, 0, int(arc_type))


def model_to_sketch_xy(model, x_mm, y_mm, z_mm, *, tolerance_mm=1.0):
    """Transform a 3D model point (mm) into active sketch coordinates ``(sx, sy)`` in meters.

    Handles SolidWorks ``IMathTransform`` row-vector convention (``p_out = p * R + t``)
    and verifies the point lies on the active sketch plane within ``tolerance_mm``.
    """
    sk = get_com_member(model.SketchManager, "ActiveSketch", default=None)
    if sk is None:
        raise RuntimeError("No active sketch for model_to_sketch_xy()")
    xform = get_com_member(sk, "ModelToSketchTransform")
    arr = list(get_com_member(xform, "ArrayData"))
    px, py, pz = float(x_mm) / 1000.0, float(y_mm) / 1000.0, float(z_mm) / 1000.0
    # SolidWorks row-vector convention: p_out = p * R + t
    sx = px * arr[0] + py * arr[3] + pz * arr[6] + arr[9]
    sy = px * arr[1] + py * arr[4] + pz * arr[7] + arr[10]
    sz = px * arr[2] + py * arr[5] + pz * arr[8] + arr[11]
    if abs(sz) > 1e-4:
        sx2 = px * arr[0] + py * arr[1] + pz * arr[2] + arr[9]
        sy2 = px * arr[3] + py * arr[4] + pz * arr[5] + arr[10]
        sz2 = px * arr[6] + py * arr[7] + pz * arr[8] + arr[11]
        if abs(sz2) < abs(sz):
            sx, sy, sz = sx2, sy2, sz2
    if abs(sz) * 1000.0 > float(tolerance_mm):
        raise ValueError(
            f"Point ({x_mm}, {y_mm}, {z_mm}) mm is off active sketch plane by {sz * 1000.0:.3f} mm"
        )
    return float(sx), float(sy)


def validate_profile_segments(segments, *, expect_closed=False, closure_tol=0.05):
    """Pure-Python math pre-check (Gate 1) for structured sketch profile segments.

    Each segment is a dict with ``type`` in
    ``{"line", "centerline", "arc", "tangent_arc", "circle", "rectangle", "corner_rectangle", "slot"}``.
    Returns ``{"ok": bool, "errors": [...], "warnings": [...], "contour_segment_count": int}``.
    """
    import math

    errors = []
    warnings = []
    if not isinstance(segments, (list, tuple)) or len(segments) == 0:
        return {"ok": False, "errors": ["segments must be a non-empty list"], "warnings": [], "contour_segment_count": 0}

    supported = {"line", "centerline", "arc", "tangent_arc", "circle", "rectangle", "corner_rectangle", "slot"}
    open_endpoints = []
    contour_count = 0

    def _dist(a, b):
        return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(min(len(a), len(b)))))

    for idx, seg in enumerate(segments):
        if not isinstance(seg, dict):
            errors.append(f"segment[{idx}] must be a dict")
            continue
        stype = str(seg.get("type", "")).strip().lower()
        if stype not in supported:
            errors.append(f"segment[{idx}] has unsupported type: {stype!r}")
            continue
        is_construction = bool(seg.get("construction", False)) or stype == "centerline"

        if stype in ("line", "centerline", "tangent_arc"):
            p1, p2 = seg.get("p1"), seg.get("p2")
            if not (isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple)) and len(p1) >= 2 and len(p2) >= 2):
                errors.append(f"segment[{idx}] ({stype}) requires p1 and p2 coordinates")
                continue
            if _dist(p1, p2) < 1e-6:
                errors.append(f"segment[{idx}] ({stype}) has zero length")
                continue
            if not is_construction:
                contour_count += 1
                open_endpoints.append((tuple(float(v) for v in p1), tuple(float(v) for v in p2)))
        elif stype == "arc":
            c, p1, p2 = seg.get("center"), seg.get("start"), seg.get("end")
            if not (isinstance(c, (list, tuple)) and isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple))):
                errors.append(f"segment[{idx}] (arc) requires center, start, and end")
                continue
            r1 = _dist(c, p1)
            r2 = _dist(c, p2)
            if r1 < 1e-6 or r2 < 1e-6:
                errors.append(f"segment[{idx}] (arc) has zero radius")
                continue
            if abs(r1 - r2) > max(closure_tol, 0.05):
                errors.append(
                    f"segment[{idx}] (arc) start/end radii mismatch: r_start={r1:.4f}, r_end={r2:.4f}"
                )
                continue
            if not is_construction:
                contour_count += 1
                open_endpoints.append((tuple(float(v) for v in p1), tuple(float(v) for v in p2)))
        elif stype == "circle":
            r = seg.get("radius")
            if seg.get("center") is None or r is None or float(r) <= 0:
                errors.append(f"segment[{idx}] (circle) requires center and positive radius")
                continue
            if not is_construction:
                contour_count += 1
        elif stype == "rectangle":
            if seg.get("center") is None or float(seg.get("width", 0)) <= 0 or float(seg.get("height", 0)) <= 0:
                errors.append(f"segment[{idx}] (rectangle) requires center, positive width, and positive height")
                continue
            if not is_construction:
                contour_count += 1
        elif stype == "corner_rectangle":
            p1, p2 = seg.get("p1"), seg.get("p2")
            if not (isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple))):
                errors.append(f"segment[{idx}] (corner_rectangle) requires p1 and p2")
                continue
            if abs(float(p2[0]) - float(p1[0])) < 1e-6 or abs(float(p2[1]) - float(p1[1])) < 1e-6:
                errors.append(f"segment[{idx}] (corner_rectangle) has zero width or height")
                continue
            if not is_construction:
                contour_count += 1
        elif stype == "slot":
            p1, p2, r = seg.get("p1"), seg.get("p2"), seg.get("radius")
            if not (isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple))) or r is None or float(r) <= 0:
                errors.append(f"segment[{idx}] (slot) requires p1, p2, and positive radius")
                continue
            if not is_construction:
                contour_count += 1

    if expect_closed and open_endpoints:
        # Every vertex in a closed chain of lines/arcs should appear at least twice within closure_tol.
        all_pts = []
        for a, b in open_endpoints:
            all_pts.append(a)
            all_pts.append(b)
        dangling = 0
        for i, pt in enumerate(all_pts):
            matches = sum(1 for j, other in enumerate(all_pts) if i != j and _dist(pt, other) <= closure_tol)
            if matches == 0:
                dangling += 1
        if dangling > 0:
            errors.append(
                f"Expected closed contour but found {dangling} unmatched endpoint(s) (tolerance={closure_tol})"
            )

    if contour_count == 0:
        warnings.append("Profile contains only construction/centerline geometry")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "contour_segment_count": contour_count,
    }


def sketch_profile_segments(model, segments, *, unit="mm", use_model_coords=False, expect_closed=False):
    """Draw a list of structured profile segments in the active sketch.

    When ``unit='mm'`` (default), coordinates and lengths are converted to meters.
    When ``use_model_coords=True``, each point ``[x, y, z]`` is transformed through
    ``model_to_sketch_xy()`` onto the active sketch plane.
    Returns list of created COM sketch segment objects.
    """
    validation = validate_profile_segments(segments, expect_closed=expect_closed)
    if not validation["ok"]:
        raise ValueError("Invalid sketch profile: " + "; ".join(validation["errors"]))

    scale = 0.001 if str(unit).lower() == "mm" else 1.0

    def _pt(p):
        if use_model_coords:
            if len(p) != 3:
                raise ValueError(f"use_model_coords=True requires 3D [x, y, z] points, got: {p!r}")
            mult = 1.0 if str(unit).lower() == "mm" else 1000.0
            return model_to_sketch_xy(model, float(p[0]) * mult, float(p[1]) * mult, float(p[2]) * mult)
        return float(p[0]) * scale, float(p[1]) * scale

    created = []
    for seg in segments:
        stype = str(seg["type"]).strip().lower()
        is_construction = bool(seg.get("construction", False))
        obj = None
        if stype == "line":
            x1, y1 = _pt(seg["p1"])
            x2, y2 = _pt(seg["p2"])
            obj = sketch_line(model, x1, y1, x2, y2)
        elif stype == "centerline":
            x1, y1 = _pt(seg["p1"])
            x2, y2 = _pt(seg["p2"])
            obj = sketch_centerline(model, x1, y1, x2, y2)
        elif stype == "arc":
            cx, cy = _pt(seg["center"])
            x1, y1 = _pt(seg["start"])
            x2, y2 = _pt(seg["end"])
            obj = sketch_arc(model, cx, cy, x1, y1, x2, y2, direction=int(seg.get("direction", 1)))
        elif stype == "tangent_arc":
            x1, y1 = _pt(seg["p1"])
            x2, y2 = _pt(seg["p2"])
            obj = sketch_tangent_arc(model, x1, y1, x2, y2, arc_type=int(seg.get("arc_type", 1)))
        elif stype == "circle":
            cx, cy = _pt(seg["center"])
            obj = sketch_circle(model, cx, cy, float(seg["radius"]) * scale)
        elif stype == "rectangle":
            cx, cy = _pt(seg["center"])
            obj = sketch_rectangle(model, cx, cy, float(seg["width"]) * scale, float(seg["height"]) * scale)
        elif stype == "corner_rectangle":
            x1, y1 = _pt(seg["p1"])
            x2, y2 = _pt(seg["p2"])
            obj = sketch_corner_rectangle(model, x1, y1, x2, y2)
        elif stype == "slot":
            x1, y1 = _pt(seg["p1"])
            x2, y2 = _pt(seg["p2"])
            obj = sketch_slot(model, x1, y1, x2, y2, float(seg["radius"]) * scale)

        if is_construction and obj is not None and stype != "centerline":
            try:
                obj.ConstructionGeometry = True
            except Exception:
                pass
        created.append(obj)
    return created


def create_ref_plane(
    model,
    base_plane="Front Plane",
    *,
    offset_mm=None,
    flip_offset=False,
    angle_deg=None,
    axis_name=None,
    name=None,
):
    """Create an offset or angled reference plane via ``FeatureManager.InsertRefPlane``.

    - Offset plane: provide ``offset_mm`` (uses ``swRefPlaneReferenceConstraint_Distance = 8``;
      flips with ``256`` when ``flip_offset=True`` or ``offset_mm < 0``).
    - Angled plane: provide ``angle_deg`` and ``axis_name`` (axis/edge/sketch line name).
    Returns the created ``IFeature`` (renamed to ``name`` if provided).
    """
    import math

    model.ClearSelection2(True)
    if not _select_first_candidate(model.Extension, _get_plane_name_candidates(base_plane), "PLANE", append=False, mark=0):
        raise RuntimeError(f"Failed to select base plane: {base_plane}")

    if angle_deg is not None:
        if axis_name:
            selected_axis = (
                _select_by_id(model.Extension, axis_name, "AXIS", append=True, mark=0)
                or _select_by_id(model.Extension, axis_name, "EXTSKETCHSEGMENT", append=True, mark=0)
                or _select_by_id(model.Extension, axis_name, "SKETCHSEGMENT", append=True, mark=0)
            )
            if not selected_axis:
                raise RuntimeError(f"Failed to select rotation axis for angled plane: {axis_name}")
        # swRefPlaneReferenceConstraint_Angle = 16, Coincident = 4
        first_constraint = 16
        angle_rad = math.radians(float(angle_deg))
        if angle_rad < 0:
            first_constraint |= 256
            angle_rad = abs(angle_rad)
        feat = model.FeatureManager.InsertRefPlane(first_constraint, angle_rad, 4, 0.0, 0, 0.0)
    else:
        dist_mm = 0.0 if offset_mm is None else float(offset_mm)
        flip = bool(flip_offset) or (dist_mm < 0.0)
        dist_m = abs(dist_mm) / 1000.0
        # swRefPlaneReferenceConstraint_Distance = 8, OptionFlip = 256
        constraint = 8 | (256 if flip else 0)
        feat = model.FeatureManager.InsertRefPlane(constraint, dist_m, 0, 0.0, 0, 0.0)

    model.ClearSelection2(True)
    if feat is None:
        raise RuntimeError(f"InsertRefPlane failed from base plane {base_plane!r}")
    if name:
        try:
            feat.Name = str(name)
        except Exception:
            pass
    return feat


def revolve_profile_on_plane(
    model,
    plane_name,
    segments,
    *,
    angle_deg=360.0,
    axis_segment=None,
    feature_name=None,
    unit="mm",
    use_model_coords=False,
):
    """Feature-level live revolve: draw profile + optional centerline axis on plane and revolve."""
    import math

    all_segments = list(segments)
    if axis_segment is not None:
        seg_copy = dict(axis_segment)
        seg_copy.setdefault("type", "centerline")
        all_segments.append(seg_copy)

    with sketch(model, plane_name, add_to_db=True) as sk_ref:
        sketch_profile_segments(
            model,
            all_segments,
            unit=unit,
            use_model_coords=use_model_coords,
            expect_closed=True,
        )

    feat = revolve_boss(model, sk_ref, math.radians(float(angle_deg)))
    if feat is None:
        raise RuntimeError(f"Revolve failed on plane {plane_name!r}")
    if feature_name:
        try:
            feat.Name = str(feature_name)
        except Exception:
            pass
    return feat, sk_ref


def add_cosmetic_thread_safe(
    model,
    circular_edge,
    *,
    major_diameter_mm,
    blind_depth_mm=None,
    callout="",
):
    """Create a Cosmetic Thread on a circular edge safely on SolidWorks 2024/2026.

    Avoids COM ``Type mismatch (-2147352571)`` by explicitly selecting the edge,
    converting numeric arguments to float/int, and falling back from
    ``InsertCosmeticThread3`` to ``InsertCosmeticThread2`` if needed.
    """
    model.ClearSelection2(True)
    if not _select_com_object(circular_edge, append=False, mark=0):
        raise RuntimeError("Failed to select circular edge for cosmetic thread")

    diam_m = float(major_diameter_mm) / 1000.0
    if blind_depth_mm is None:
        # 2 = swCosmeticThreadBlindType_UpToNext
        blind_type = 2
        depth_m = 0.0
    else:
        # 1 = swCosmeticThreadBlindType_Blind
        blind_type = 1
        depth_m = float(blind_depth_mm) / 1000.0

    fm = model.FeatureManager
    # Try InsertCosmeticThread3(ApplyThread, BlindType, BlindDepth, Diameter, Callout)
    # and InsertCosmeticThread2(ApplyThread, Diameter, BlindDepth, Callout)
    attempts = [
        ("InsertCosmeticThread3", (1, int(blind_type), float(depth_m), float(diam_m), str(callout or ""))),
        ("InsertCosmeticThread2", (1, float(diam_m), float(depth_m), str(callout or ""))),
    ]
    last_exc = None
    for method_name, args in attempts:
        fn = getattr(fm, method_name, None)
        if fn is None:
            continue
        try:
            feat = fn(*args)
            if feat is not None:
                model.ClearSelection2(True)
                return feat
        except Exception as exc:
            last_exc = exc
            continue
    model.ClearSelection2(True)
    if last_exc is not None:
        raise RuntimeError(f"Cosmetic thread creation failed: {last_exc}") from last_exc
    return None


def find_edges_by_geometry(
    model,
    *,
    curve_type=None,
    radius_mm=None,
    radius_tol_mm=0.25,
    x_mm=None,
    y_mm=None,
    z_mm=None,
    pos_tol_mm=0.5,
    min_length_mm=None,
    max_length_mm=None,
):
    """Query solid body edges by exact 3D geometry (curve type, radius, center/midpoint, length).

    Returns list of ``{"edge": IEdge, "curve_type": "circle"|"line"|"other",
    "center_mm": (x, y, z), "radius_mm": float|None, "length_mm": float}``.
    """
    import math

    bodies = get_com_member(model, "GetBodies2", 0, True, default=None) or []
    results = []
    wanted_type = str(curve_type).strip().lower() if curve_type else None

    for body in bodies:
        edges = get_com_member(body, "GetEdges", default=None) or []
        for edge in edges:
            try:
                curve = get_com_member(edge, "GetCurve", default=None)
                if curve is None:
                    continue
                is_circle = bool(get_com_member(curve, "IsCircle", default=False))
                is_line = bool(get_com_member(curve, "IsLine", default=False))
                ctype = "circle" if is_circle else ("line" if is_line else "other")
                if wanted_type and ctype != wanted_type:
                    continue

                c_radius_mm = None
                length_mm = 0.0
                cx_mm = cy_mm = cz_mm = None

                cparams = get_com_member(edge, "GetCurveParams3", default=None)
                if cparams is not None:
                    try:
                        start_pt = list(get_com_member(cparams, "StartPoint"))
                        end_pt = list(get_com_member(cparams, "EndPoint"))
                        length_mm = (
                            math.sqrt(sum((end_pt[i] - start_pt[i]) ** 2 for i in range(3))) * 1000.0
                        )
                        cx_mm = 0.5 * (start_pt[0] + end_pt[0]) * 1000.0
                        cy_mm = 0.5 * (start_pt[1] + end_pt[1]) * 1000.0
                        cz_mm = 0.5 * (start_pt[2] + end_pt[2]) * 1000.0
                    except Exception:
                        pass

                if is_circle:
                    circ = get_com_member(curve, "CircleParams", default=None)
                    if circ and len(circ) >= 7:
                        cx_mm = float(circ[0]) * 1000.0
                        cy_mm = float(circ[1]) * 1000.0
                        cz_mm = float(circ[2]) * 1000.0
                        c_radius_mm = float(circ[6]) * 1000.0
                        length_mm = 2.0 * math.pi * c_radius_mm

                if radius_mm is not None:
                    if c_radius_mm is None or abs(c_radius_mm - float(radius_mm)) > float(radius_tol_mm):
                        continue
                if x_mm is not None and (cx_mm is None or abs(cx_mm - float(x_mm)) > float(pos_tol_mm)):
                    continue
                if y_mm is not None and (cy_mm is None or abs(cy_mm - float(y_mm)) > float(pos_tol_mm)):
                    continue
                if z_mm is not None and (cz_mm is None or abs(cz_mm - float(z_mm)) > float(pos_tol_mm)):
                    continue
                if min_length_mm is not None and length_mm < float(min_length_mm):
                    continue
                if max_length_mm is not None and length_mm > float(max_length_mm):
                    continue

                results.append(
                    {
                        "edge": edge,
                        "curve_type": ctype,
                        "center_mm": (cx_mm, cy_mm, cz_mm),
                        "radius_mm": c_radius_mm,
                        "length_mm": length_mm,
                    }
                )
            except Exception:
                continue
    return results


def select_edges_by_geometry(model, *, append=False, mark=0, **criteria):
    """Find edges matching geometric criteria and select them in SolidWorks.

    Returns ``(selected_count, matched_entries)``.
    """
    matched = find_edges_by_geometry(model, **criteria)
    if not append:
        model.ClearSelection2(True)
    count = 0
    for idx, entry in enumerate(matched):
        if _select_com_object(entry["edge"], append=(append or idx > 0), mark=mark):
            count += 1
    return count, matched


def apply_material_and_stv_properties(
    model,
    *,
    material_name=None,
    material_db="",
    description=None,
    material_label=None,
    part_filename=None,
    extra_properties=None,
):
    """Apply SolidWorks material and populate STV 2026 Title Block ``$PRPSHEET`` properties."""
    material_applied = None
    if material_name:
        try:
            model.SetMaterialPropertyName2("", str(material_db or ""), str(material_name))
            material_applied = True
        except Exception:
            material_applied = False

    props = {}
    if description:
        props["Description"] = str(description)
    if material_label:
        props["Material"] = str(material_label)
    elif material_name and part_filename:
        props["Material"] = f'"SW-Material@{part_filename}"'
    if part_filename:
        props["Weight"] = f'"SW-Mass@{part_filename}"'
    if extra_properties:
        props.update({str(k): str(v) for k, v in extra_properties.items()})

    written = {}
    if props:
        ext = model.Extension
        cpm = ext.CustomPropertyManager("")
        for key, val in props.items():
            try:
                # 30 = swCustomInfoText, 1 = swCustomPropertyDeleteAndAdd
                res = cpm.Add3(key, 30, val, 1)
                written[key] = res
            except Exception:
                try:
                    cpm.Set2(key, val)
                    written[key] = "set2"
                except Exception as exc:
                    written[key] = f"error: {exc}"
    return {"material_applied": material_applied, "properties": written}
