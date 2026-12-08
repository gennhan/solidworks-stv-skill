"""
SolidWorks 友好会话 API

本模块在底层 COM helper 之上提供更顺手的门面接口，适合脚本和 AI 代理快速组合
“打开/新建/保存/导出/关闭”等常见流程。底层函数仍保留在 sw_connect.py、
sw_part.py、sw_export.py 等模块中，便于精细控制。
"""
from pathlib import Path
import os

try:
    from .sw_connect import (
        close_owned_solidworks,
        connect_solidworks,
        create_drawing_from_template,
        ensure_visible_user_control,
        get_com_member,
        new_document,
        open_document,
        save_document,
        zoom_document_to_fit,
    )
    from .sw_export import export_to_dxf, export_to_iges, export_to_pdf, export_to_stl, export_to_step
    from .sw_live_preview import close_preview_document, preview_checkpoint, preview_document
except ImportError:
    from sw_connect import (
        close_owned_solidworks,
        connect_solidworks,
        create_drawing_from_template,
        ensure_visible_user_control,
        get_com_member,
        new_document,
        open_document,
        save_document,
        zoom_document_to_fit,
    )
    from sw_export import export_to_dxf, export_to_iges, export_to_pdf, export_to_stl, export_to_step
    from sw_live_preview import close_preview_document, preview_checkpoint, preview_document


EXPORTERS = {
    ".step": export_to_step,
    ".stp": export_to_step,
    ".stl": export_to_stl,
    ".iges": export_to_iges,
    ".igs": export_to_iges,
    ".pdf": export_to_pdf,
    ".dxf": export_to_dxf,
    ".dwg": export_to_dxf,
}


class SolidWorksSession:
    """
    SolidWorks 自动化会话。

    示例:
        session = SolidWorksSession()
        model = session.new_part()
        session.save(model, r"C:\\temp\\part.sldprt")
        session.export(model, r"C:\\temp\\part.step")
    """

    def __init__(
        self,
        version=None,
        wait_seconds=5,
        visible=True,
        *,
        max_documents=8,
        user_control=None,
        ensure_visible=None,
        keep_open=True,
        zoom_to_fit=True,
    ):
        """
        初始化并连接 SolidWorks。

        参数:
            version: SolidWorks 年份（如 2024）；None 表示自动连接默认 ProgID。
            wait_seconds: 新启动实例后的等待秒数。
            visible: 是否在屏幕上显示 SolidWorks 窗口（默认 True）。
            user_control: 是否设置 swApp.UserControl（None 时与 visible 一致，默认 True）。
            ensure_visible: 是否确保既有/新实例均设为可见并交由用户控制（None 时与 visible 一致）。
            keep_open: 退出上下文时是否保持文档与 SolidWorks 打开供实时检查（默认 True）。
            zoom_to_fit: 保存与退出会话前是否调用 ViewZoomtofit2()（默认 True）。
        """
        self.visible = bool(visible)
        self.user_control = self.visible if user_control is None else bool(user_control)
        self.ensure_visible = self.visible if ensure_visible is None else bool(ensure_visible)
        self.keep_open = bool(keep_open)
        self.zoom_to_fit = bool(zoom_to_fit)

        self.sw, self.model, self.connection_info = connect_solidworks(
            version=version,
            wait_seconds=wait_seconds,
            visible=self.visible,
            user_control=self.user_control,
            ensure_visible=self.ensure_visible,
            return_metadata=True,
        )
        if self.ensure_visible:
            ensure_visible_user_control(self.sw, visible=self.visible, user_control=self.user_control)
        self.max_documents = int(max_documents)
        if self.max_documents < 1:
            raise ValueError("Document budget must be greater than zero")
        self._owned_documents = []

    def __enter__(self):
        """@brief 进入受控会话；默认保持 SolidWorks 可见且保留文档供实时检查。"""
        return self

    def __exit__(self, *_):
        """@brief 结束时按 keep_open 决定保留文档用于实时检查或清理自有文档。"""
        if self.keep_open:
            if self.ensure_visible:
                ensure_visible_user_control(self.sw, visible=self.visible, user_control=self.user_control)
            if self.zoom_to_fit:
                target_model = self.model
                if target_model is None:
                    try:
                        target_model = self.active_doc
                    except Exception:
                        target_model = None
                if target_model is not None:
                    zoom_document_to_fit(target_model)
            return
        self.close_owned_documents()
        self.quit_owned_instance()

    def _documents(self):
        """@brief 读取当前文档，读取失败不得猜测没有用户文档。"""
        return list(get_com_member(self.sw, "GetDocuments") or [])

    def _remember(self, model, existing=()):
        """@brief 仅登记本轮真正创建或新打开的文档对象。"""
        if model is not None and not any(item is model for item in self._owned_documents):
            self._owned_documents.append(model)
            preview_document(self.sw, model, self.connection_info.get("process_id"), existing)
        return model

    def close_owned_documents(self):
        """@brief 清理本轮文档；失效代理不按旧标题猜测关闭别的文档。"""
        for model in list(reversed(self._owned_documents)):
            try:
                self.close(model=model)
            except Exception:
                # 依赖文档可能已被 SolidWorks 卸载；禁止重用陈旧标题。
                pass
        self._owned_documents.clear()

    @property
    def active_doc(self):
        """返回当前活动文档并同步到 session.model。"""
        self.model = self.sw.ActiveDoc
        return self.model

    def new(self, doc_type="part", template_path=None):
        """
        新建文档。

        参数:
            doc_type: "part"、"assembly"、"drawing" 或常见扩展名。
            template_path: 指定模板路径；None 表示自动查找模板。
        """
        self.model = new_document(self.sw, doc_type=doc_type, template_path=template_path, max_documents=self.max_documents)
        self._remember(self.model)
        return self.model

    def new_part(self, template_path=None):
        """新建零件文档。"""
        return self.new("part", template_path=template_path)

    def new_assembly(self, template_path=None):
        """新建装配体文档。"""
        return self.new("assembly", template_path=template_path)

    def new_drawing(self, template_path=None, *, paper_size=None, output_path=None, overwrite=False):
        """Create a new drawing document.

        When paper_size ('A2', 'A3', 'A4') is specified or template_path points to a .SLDDRW
        company template, safely copies the STV template before opening so the source file is untouched.
        """
        if paper_size is not None or (template_path and str(template_path).lower().endswith(".slddrw")):
            existing = self._documents()
            self.model = create_drawing_from_template(
                self.sw,
                output_path=output_path,
                paper_size=paper_size or "A3",
                template_path=template_path,
                overwrite=overwrite,
                max_documents=self.max_documents,
            )
            self._remember(self.model, existing)
            return self.model
        return self.new("drawing", template_path=template_path)

    def new_stv_drawing(self, paper_size="A3", output_path=None, *, overwrite=False):
        """Create a new 2D drawing from the standardized STV 2026 A2/A3/A4 template."""
        return self.new_drawing(paper_size=paper_size, output_path=output_path, overwrite=overwrite)

    def open(self, file_path, read_only=False, silent=False, raise_on_error=True):
        """
        打开文档。

        参数:
            file_path: SolidWorks 文件或中间格式文件路径。
            read_only: 是否只读打开。
            silent: 是否静默打开。
            raise_on_error: 打开失败时是否抛出异常。
        """
        existing = self._documents()
        before = {os.path.normcase(str(get_com_member(doc, "GetPathName") or "")) for doc in existing}
        requested = os.path.normcase(os.path.abspath(os.path.expandvars(str(file_path))))
        if requested not in before and len(existing) >= self.max_documents:
            raise RuntimeError("Open document count reached session budget")
        self.model = open_document(
            self.sw,
            file_path,
            read_only=read_only,
            silent=silent,
            raise_on_error=raise_on_error,
        )
        if requested not in before:
            self._remember(self.model, existing)
        return self.model

    def save(self, model=None, file_path=None, *, zoom_to_fit=None):
        """
        保存文档并保持打开，默认执行缩放到适合屏幕以便实时检查。

        参数:
            model: 指定文档；None 表示当前活动文档。
            file_path: 另存为路径；None 表示保存到当前位置。
            zoom_to_fit: 是否调用 ViewZoomtofit2()；None 表示沿用会话配置。
        """
        model = model if model is not None else self.model
        if model is None:
            raise RuntimeError("No active document available to save")
        do_zoom = self.zoom_to_fit if zoom_to_fit is None else bool(zoom_to_fit)
        saved = save_document(model, file_path=file_path, zoom_to_fit=do_zoom)
        if saved and self.ensure_visible:
            ensure_visible_user_control(self.sw, visible=self.visible, user_control=self.user_control)
        preview_checkpoint(model)
        return saved

    def export(self, model=None, output_path=None, format_ext=None, **kwargs):
        """
        按输出扩展名导出文档。

        参数:
            model: 指定文档；None 表示当前活动文档。
            output_path: 输出文件路径。
            format_ext: 显式格式扩展名；None 表示从 output_path 推断。
            **kwargs: 传给具体导出函数的附加参数，例如 STL quality。
        """
        model = model if model is not None else self.model
        if model is None:
            raise RuntimeError("No active document available to export")
        if not output_path:
            raise ValueError("output_path is required")

        output = Path(os.path.expandvars(str(output_path))).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        ext = (format_ext or output.suffix).lower()
        if not ext.startswith("."):
            ext = f".{ext}"

        exporter = EXPORTERS.get(ext)
        if exporter is None:
            raise ValueError(f"Unsupported export format: {ext}")
        exported = exporter(model, str(output), **kwargs)
        preview_checkpoint(model)
        return exported

    def close(self, model=None, title=None):
        """
        关闭文档。

        参数:
            model: 指定文档；None 表示按 title 或当前活动文档关闭。
            title: 文档标题；适合关闭已知标题的文档。
        """
        if title is None:
            model = model if model is not None else self.model
            if model is None:
                return False
            title = get_com_member(model, "GetTitle")
        is_current_model = False
        if self.model:
            try:
                is_current_model = get_com_member(self.model, "GetTitle") == title
            except Exception:
                is_current_model = True
        if model is not None:
            try:
                from .sw_part import clear_sketch_selection_cache
            except ImportError:
                from sw_part import clear_sketch_selection_cache
            clear_sketch_selection_cache(model)
        self.sw.CloseDoc(title)
        close_preview_document(self.model if model is None and is_current_model else model)
        self._owned_documents = [item for item in self._owned_documents if item is not model]
        if is_current_model:
            self.model = self.sw.ActiveDoc
        return True

    def quit_owned_instance(self):
        """退出本会话启动的实例；附着到用户实例时不执行任何关闭操作。"""
        if self._documents():
            return False
        return close_owned_solidworks(
            self.sw,
            bool(self.connection_info.get("started_by_cad_studio")),
            self.connection_info.get("process_id"),
        )


def session(
    version=None,
    wait_seconds=5,
    visible=True,
    *,
    user_control=None,
    ensure_visible=None,
    keep_open=True,
    zoom_to_fit=True,
):
    """
    创建 SolidWorksSession 的便捷函数。

    参数同 SolidWorksSession。
    """
    return SolidWorksSession(
        version=version,
        wait_seconds=wait_seconds,
        visible=visible,
        user_control=user_control,
        ensure_visible=ensure_visible,
        keep_open=keep_open,
        zoom_to_fit=zoom_to_fit,
    )
