"""
SolidWorks 连接工具
提供连接到 SolidWorks 实例的各种方法
"""
from contextlib import contextmanager
import glob
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
try:
    from .sw_file_load import SolidWorksDocumentOpenError, classify_sw_file_load_errors, classify_sw_file_load_warnings
except ImportError:
    from sw_file_load import SolidWorksDocumentOpenError, classify_sw_file_load_errors, classify_sw_file_load_warnings

try:
    from .sw_preflight import ensure_solidworks_installed, import_com_dependencies
except ImportError:
    from sw_preflight import ensure_solidworks_installed, import_com_dependencies

pythoncom, win32com_client, VARIANT = import_com_dependencies()
try:
    from .sw_process import (
        detect_solidworks_modal_dialogs,
        find_zombie_solidworks_pids,
        inspect_solidworks_windows,
        solidworks_processes,
    )
except ImportError:
    from sw_process import (
        detect_solidworks_modal_dialogs,
        find_zombie_solidworks_pids,
        inspect_solidworks_windows,
        solidworks_processes,
    )


DOC_TYPE_MAP = {
    "part": 1,
    "prt": 1,
    "sldprt": 1,
    "assembly": 2,
    "asm": 2,
    "sldasm": 2,
    "drawing": 3,
    "drw": 3,
    "slddrw": 3,
}

DOC_TYPE_LABELS = {
    "part": "part",
    "assembly": "assembly",
    "drawing": "drawing",
}

DEFAULT_TEMPLATE_PREFS = {
    "part": 8,       # swUserPreferenceStringValue_e.swDefaultTemplatePart
    "assembly": 9,   # swUserPreferenceStringValue_e.swDefaultTemplateAssembly
    "drawing": 10,   # swUserPreferenceStringValue_e.swDefaultTemplateDrawing
}

SW_ALWAYS_USE_DEFAULT_TEMPLATES = 111

SKILL_ROOT = Path(__file__).resolve().parents[1]
SITE_LOCAL_CONFIG_RELATIVE = Path("standards/config/site.local.json")
STV_DRAWING_TEMPLATE_DIR_DEFAULT = Path(r"D:\Antigravity\CAD-CAM-CAE\Template\Template Solidworks")
STV_DRAWING_PAPER_SIZES = ("A2", "A3", "A4")
DRAWING_TEMPLATE_SUFFIXES = (".slddrw", ".drwdot", ".slddrt")


class SolidWorksConnectionError(RuntimeError):
    """带阶段和错误码的 SolidWorks 连接错误。"""

    def __init__(self, code, stage, message):
        self.code = code
        self.stage = stage
        super().__init__(f"[{code}] {stage}: {message}")


class _LaunchGuard:
    """跨进程启动互斥；Windows 使用命名 Mutex，其它平台使用独占锁文件。"""

    def __init__(self, name="CADStudio.SolidWorks.Launch"):
        self.name = name
        self.handle = None
        self.path = Path(tempfile.gettempdir()) / "cad-studio-solidworks-launch.lock"
        self._owns_file = False

    def __enter__(self):
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            from ctypes import wintypes
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            self.handle = kernel32.CreateMutexW(None, False, self.name)
            if not self.handle:
                raise SolidWorksConnectionError("SW_MUTEX", "locking", "Failed to create SolidWorks launch mutex")
            wait_result = kernel32.WaitForSingleObject(self.handle, 15000)
            if wait_result not in (0, 0x80):
                kernel32.CloseHandle(self.handle)
                self.handle = None
                raise SolidWorksConnectionError("SW_MUTEX_TIMEOUT", "locking", "Timeout waiting for another SolidWorks launch task")
            return self

        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            self._owns_file = True
        except FileExistsError as exc:
            try:
                stale_pid = int(self.path.read_text(encoding="ascii").strip())
                os.kill(stale_pid, 0)
            except (ProcessLookupError, ValueError):
                self.path.unlink(missing_ok=True)
                return self.__enter__()
            raise SolidWorksConnectionError("SW_MUTEX_BUSY", "locking", "Another SolidWorks launch task is already running") from exc
        return self

    def __exit__(self, *_):
        if os.name == "nt" and self.handle:
            import ctypes

            ctypes.windll.kernel32.ReleaseMutex(self.handle)
            ctypes.windll.kernel32.CloseHandle(self.handle)
            self.handle = None
        elif self._owns_file:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            self._owns_file = False


_MEMBER_UNSET = object()


def get_com_member(obj, attr_name, *args, default=_MEMBER_UNSET):
    """
    兼容 pywin32 中“同一成员在不同环境下可能是属性也可能是方法”的情况。

    参数:
        obj: COM 对象
        attr_name: 成员名称
        *args: 当成员可调用时传入的参数
        default: 当成员不存在时返回的值；未提供则按旧行为抛出 AttributeError

    返回:
        成员值或调用结果；成员缺失且提供了 default 时返回 default
    """
    try:
        member = getattr(obj, attr_name)
    except AttributeError:
        if default is not _MEMBER_UNSET:
            return default
        raise
    if args:
        return member(*args)
    try:
        return member() if callable(member) else member
    except Exception as exc:
        message = str(exc)
        if "-2147352573" in message or "找不到成员" in message or "Member not found" in message:
            return member
        raise


def safe_get_com_member(obj, attr_name, *args):
    """
    读取 COM 成员，兼容 pywin32 中伪可调用属性。

    保留该别名便于其它模块表达“安全读取”的意图；核心逻辑统一在 get_com_member。
    """
    return get_com_member(obj, attr_name, *args)


def create_empty_dispatch_variant():
    """创建可传给 COM 接口的空 Dispatch 参数。"""
    return VARIANT(pythoncom.VT_DISPATCH, None)


def normalize_doc_type(doc_type):
    """
    规范化文档类型名称。

    参数:
        doc_type: "part"、"assembly"、"drawing" 或常见缩写/扩展名

    返回:
        (name, enum_value) 元组
    """
    key = str(doc_type).strip().lower().lstrip(".")
    enum_value = DOC_TYPE_MAP.get(key)
    if enum_value is None:
        raise ValueError(f"Unknown document type: {doc_type}")

    name_map = {1: "part", 2: "assembly", 3: "drawing"}
    return name_map[enum_value], enum_value


def _expand_path(file_path):
    """展开用户目录和环境变量，并返回绝对路径。"""
    return os.path.abspath(os.path.expandvars(os.path.expanduser(file_path)))


def _ensure_parent_dir(file_path):
    """确保输出文件的父目录存在。"""
    parent = os.path.dirname(_expand_path(file_path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def _prog_id_for_version(version):
    """返回 SolidWorks 年份对应的 ProgID。"""
    if version is None:
        return "SldWorks.Application"
    try:
        year = int(version)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"SolidWorks version must be a year, e.g. 2024: {version}") from exc
    if year < 2010 or year > 2035:
        raise ValueError(f"Unsupported SolidWorks version year: {year}")
    return f"SldWorks.Application.{(year - 2000) + 8}"


def _read_active_document(sw):
    """读取活动文档，兼容 COM 属性/方法差异。"""
    try:
        return get_com_member(sw, "ActiveDoc", default=None)
    except Exception:
        return None


def _wait_until_ready(sw, timeout_seconds):
    """等待 COM 服务器可读，避免固定 sleep 导致 UI 假死。"""
    deadline = time.monotonic() + max(0.1, float(timeout_seconds))
    last_error = None
    while time.monotonic() < deadline:
        try:
            get_com_member(sw, "RevisionNumber")
            return
        except Exception as exc:
            last_error = exc
            time.sleep(0.1)
    raise SolidWorksConnectionError(
        "SW_START_TIMEOUT", "ready", f"SolidWorks startup timeout ({timeout_seconds:.1f}s): {last_error or 'COM not ready'}"
    )


def close_owned_solidworks(sw, started_by_cad_studio, expected_pid=None):
    """只退出由当前 CAD Studio 会话启动的 SolidWorks 实例。"""
    if not started_by_cad_studio:
        return False
    if expected_pid is not None:
        try:
            if int(get_com_member(sw, "GetProcessID")) != int(expected_pid):
                return False
        except Exception:
            return False
    for member_name in ("ExitApp", "Quit"):
        try:
            member = getattr(sw, member_name)
            member() if callable(member) else None
            return True
        except Exception:
            continue
    return False


def _attach_existing_with_pid_check(before, requested_version):
    """仅用于明确启用的构造器附着回退，不取得未知进程的退出所有权。"""
    if not before or any(year is None for year in before.values()):
        raise SolidWorksConnectionError("SW_FALLBACK_IDENTITY_UNKNOWN", "attach", "Existing instance version unknown; attach fallback refused")
    candidates = {pid: year for pid, year in before.items()
                  if requested_version is None or year == int(requested_version)}
    if len(candidates) != 1:
        raise SolidWorksConnectionError("SW_FALLBACK_AMBIGUOUS", "attach", "Target version instance is not unique; attach fallback refused")
    expected_pid, expected_year = next(iter(candidates.items()))
    candidate = win32com_client.Dispatch(_prog_id_for_version(expected_year))
    actual_pid = int(get_com_member(candidate, "GetProcessID"))
    if actual_pid != expected_pid:
        raise SolidWorksConnectionError("SW_FALLBACK_PID_MISMATCH", "attach", "Constructor did not return target existing instance; stopped without terminating mismatched process—check running instances")
    if get_sw_version(candidate)["year"] != expected_year:
        raise SolidWorksConnectionError("SW_FALLBACK_VERSION_MISMATCH", "attach", "Attached instance version mismatch; stopped")
    after = solidworks_processes()
    if after != before:
        raise SolidWorksConnectionError("SW_FALLBACK_PROCESS_CHANGED", "attach", "CAD instance list changed during attach; stopped")
    return candidate


def ensure_visible_user_control(sw, *, visible=True, user_control=True):
    """确保 SolidWorks 窗口可见且交由用户交互控制（退出脚本后不自动关闭）。"""
    if sw is None:
        return False
    updated = False
    for attr_name, value in (("Visible", bool(visible)), ("UserControl", bool(user_control))):
        try:
            setattr(sw, attr_name, value)
            updated = True
        except Exception:
            pass
    return updated


def zoom_document_to_fit(model):
    """将当前文档视图缩放至适合屏幕，便于用户实时检查。"""
    if model is None:
        return False
    try:
        get_com_member(model, "ViewZoomtofit2")
        return True
    except Exception:
        return False


def connect_solidworks(
    version=None,
    wait_seconds=5,
    visible=True,
    user_control=None,
    ensure_visible=False,
    return_metadata=False,
):
    """
    连接到 SolidWorks 实例。

    参数:
        version: SolidWorks 版本年份（如 2024），None 则自动检测
        wait_seconds: 启动新实例后等待秒数
        visible: 启动新实例后是否显示窗口（默认 True）
        user_control: 是否设置 swApp.UserControl（None 时与 visible 一致）
        ensure_visible: 为 True 时，即使附着到既有实例也显式设置 Visible/UserControl

    返回:
        (sw, model) 元组，model 可能为 None（无打开的文档时）

    SW_ATTACH_EXISTING_DISPATCH=1 允许 ROT 不可用时尝试经 PID/版本核对的附着；
    默认禁用，因为构造器在部分环境可能启动新实例。
    """
    ensure_solidworks_installed()
    prog_id = _prog_id_for_version(version)
    sw = None
    launched_here = False
    dispatched = False
    resolved_user_control = bool(visible) if user_control is None else bool(user_control)

    # 启动和附着共享同一把互斥锁，避免多个 worker 同时拉起实例。
    with _LaunchGuard():
        before = solidworks_processes()
        try:
            sw = win32com_client.GetActiveObject(prog_id)
            print(f"Attached to running SolidWorks instance (ProgID: {prog_id})")
        except Exception as attach_error:
            try:
                if before is None:
                    raise SolidWorksConnectionError("SW_PROCESS_STATE_UNAVAILABLE", "attach", "Unable to read CAD process state; uncertain launch blocked")
                if before and (version is None or any(year is None or year == int(version) for year in before.values())):
                    # ROT 尚未注册时等待已有实例，禁止重复 Dispatch 启动同版本。
                    deadline = time.monotonic() + max(.1, float(wait_seconds))
                    while time.monotonic() < deadline:
                        try:
                            sw = win32com_client.GetActiveObject(prog_id)
                            break
                        except Exception:
                            time.sleep(.1)
                    if sw is None:
                        if os.environ.get("SW_ATTACH_EXISTING_DISPATCH") == "1":
                            sw = _attach_existing_with_pid_check(before, version)
                        else:
                            raise SolidWorksConnectionError("SW_INSTANCE_NOT_READY", "attach", "Existing instance is not ready to connect; duplicate launch blocked")
                if sw is None:
                    sw = win32com_client.Dispatch(prog_id)
                    dispatched = True
                    try:
                        pid = int(get_com_member(sw, "GetProcessID"))
                        launched_here = before is not None and pid > 0 and pid not in before
                    except Exception:
                        launched_here = False
                # visible/UserControl 默认适用于本轮新启动的实例；附着时仅在显式请求时写入。
                if launched_here:
                    ensure_visible_user_control(sw, visible=bool(visible), user_control=resolved_user_control)
                print(f"Connected to SolidWorks (ProgID: {prog_id})")
                _wait_until_ready(sw, wait_seconds)
            except SolidWorksConnectionError:
                close_owned_solidworks(sw, launched_here)
                raise
            except Exception as launch_error:
                close_owned_solidworks(sw, launched_here)
                raise SolidWorksConnectionError(
                    "SW_LAUNCH_FAILED", "launch", f"Failed to launch {prog_id}: {launch_error}; attach={attach_error}"
                ) from launch_error

        _wait_until_ready(sw, wait_seconds)
        if dispatched and before is not None:
            pid = int(get_com_member(sw, "GetProcessID"))
            launched_here = pid > 0 and pid not in before
        actual = get_sw_version(sw)
        if version is not None and actual["year"] != int(version):
            close_owned_solidworks(sw, launched_here)
            raise SolidWorksConnectionError("SW_VERSION_MISMATCH", "verify", f"Requested {version}, but connected to {actual['year']}")
        if launched_here or ensure_visible or user_control is not None:
            ensure_visible_user_control(sw, visible=bool(visible), user_control=resolved_user_control)

    if sw is None:
        raise SolidWorksConnectionError("SW_NO_INSTANCE", "connect", "Failed to obtain SolidWorks COM instance")

    model = _read_active_document(sw)
    if model:
        doc_types = {1: "Part", 2: "Assembly", 3: "Drawing"}
        doc_type = get_com_member(model, "GetType")
        title = get_com_member(model, "GetTitle")
        print(f"Active document: {title} (type: {doc_types.get(doc_type, 'Unknown')})")
    else:
        print("No active document open")

    metadata = {
        "prog_id": prog_id,
        "requested_version": int(version) if version is not None else None,
        "started_by_cad_studio": launched_here,
        "actual_version": actual["year"],
        "actual_revision": actual["revision"],
        "process_id": get_com_member(sw, "GetProcessID", default=None),
    }
    return (sw, model, metadata) if return_metadata else (sw, model)


def get_sw_version(sw):
    """获取 SolidWorks 版本信息。"""
    rev = get_com_member(sw, "RevisionNumber")
    major = int(rev.split(".")[0])
    year = major - 8 + 2000
    return {"revision": rev, "year": year, "major": major}


def load_site_config(site_config_path=None):
    """Load machine-local STV configuration from standards/config/site.local.json if present."""
    candidates = []
    if site_config_path:
        candidates.append(Path(_expand_path(str(site_config_path))))
    env_path = os.environ.get("SW_SITE_CONFIG")
    if env_path:
        candidates.append(Path(_expand_path(env_path)))
    candidates.append(SKILL_ROOT / SITE_LOCAL_CONFIG_RELATIVE)
    for candidate in candidates:
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    return data
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def _scan_drawing_templates_in_dir(directory, paper_sizes=STV_DRAWING_PAPER_SIZES):
    """Scan a directory for A2/A3/A4 SolidWorks drawing templates (.SLDDRW / .DRWDOT / .SLDDRT)."""
    found = {}
    root = Path(_expand_path(str(directory)))
    if not root.is_dir():
        return found
    files = sorted(
        (path for path in root.iterdir() if path.is_file() and path.suffix.casefold() in DRAWING_TEMPLATE_SUFFIXES),
        key=lambda item: (
            0 if "stv" in item.stem.casefold() else 1,
            DRAWING_TEMPLATE_SUFFIXES.index(item.suffix.casefold()),
            item.name.casefold(),
        ),
    )
    for size in paper_sizes:
        pattern = re.compile(rf"(?:^|[^a-z0-9]){re.escape(size.lower())}(?:[^a-z0-9]|$)", re.IGNORECASE)
        for path in files:
            if pattern.search(path.stem):
                found[size] = str(path.resolve())
                break
    return found


def list_company_drawing_templates(*, site_config_path=None, template_dir=None):
    """Return available company 2D drawing templates keyed by paper size ('A2', 'A3', 'A4')."""
    templates = {}
    config = load_site_config(site_config_path=site_config_path)
    sw_cfg = config.get("solidworks") if isinstance(config.get("solidworks"), dict) else {}

    # 1. Explicit template_dir argument takes highest priority when provided.
    if template_dir:
        templates.update(_scan_drawing_templates_in_dir(template_dir))

    # 2. Per-paper-size mapping in standards/config/site.local.json.
    per_size = sw_cfg.get("template_ban_ve_theo_kho")
    if isinstance(per_size, dict):
        for raw_size, raw_path in per_size.items():
            size = str(raw_size).strip().upper()
            if size in STV_DRAWING_PAPER_SIZES and size not in templates and raw_path:
                candidate = Path(_expand_path(str(raw_path)))
                if candidate.is_file():
                    templates[size] = str(candidate.resolve())

    # 3. Directory fallback chain: site.local.json dir -> SW_DRAWING_TEMPLATE_DIR -> STV default dir.
    search_dirs = []
    if sw_cfg.get("thu_muc_template_ban_ve"):
        search_dirs.append(sw_cfg["thu_muc_template_ban_ve"])
    if os.environ.get("SW_DRAWING_TEMPLATE_DIR"):
        search_dirs.append(os.environ["SW_DRAWING_TEMPLATE_DIR"])
    search_dirs.append(str(STV_DRAWING_TEMPLATE_DIR_DEFAULT))
    for directory in search_dirs:
        if len(templates) == len(STV_DRAWING_PAPER_SIZES):
            break
        for size, path in _scan_drawing_templates_in_dir(directory).items():
            templates.setdefault(size, path)
    return templates


def find_drawing_template(paper_size="A3", *, site_config_path=None, template_dir=None):
    """Resolve the company 2D drawing template path for paper_size ('A2', 'A3', or 'A4')."""
    normalized = str(paper_size).strip().upper()
    if normalized not in STV_DRAWING_PAPER_SIZES:
        raise ValueError(f"Unsupported STV drawing paper size: {paper_size}. Expected one of {STV_DRAWING_PAPER_SIZES}")
    templates = list_company_drawing_templates(site_config_path=site_config_path, template_dir=template_dir)
    return templates.get(normalized)


def create_drawing_from_template(
    sw,
    output_path=None,
    *,
    paper_size="A3",
    template_path=None,
    overwrite=False,
    site_config_path=None,
    template_dir=None,
    max_documents=None,
):
    """Create a new SolidWorks drawing using an A2/A3/A4 company template (.SLDDRW or .DRWDOT).

    For .SLDDRW template files (such as A2/A3/A4 STV 2026.SLDDRW), copies the template to
    output_path (or a temporary working file) before opening so the source template is never modified.
    """
    resolved_template = None
    if template_path:
        resolved_template = _expand_path(str(template_path))
        if not os.path.isfile(resolved_template):
            raise FileNotFoundError(f"Drawing template not found: {resolved_template}")
    else:
        resolved_template = find_drawing_template(
            paper_size=paper_size,
            site_config_path=site_config_path,
            template_dir=template_dir,
        )
        if not resolved_template:
            resolved_template = find_template(sw, "drawing")

    ext = os.path.splitext(resolved_template)[1].lower()
    if ext == ".drwdot":
        return new_document(sw, "drawing", template_path=resolved_template, max_documents=max_documents)
    if ext != ".slddrw":
        raise ValueError(f"Unsupported drawing template extension for creation: {resolved_template}")

    preexisting_titles = snapshot_open_documents(sw, strict=True)
    budget = int(max_documents if max_documents is not None else os.environ.get("SW_MAX_DOCUMENTS", "8"))
    if budget < 1 or len(preexisting_titles) >= budget:
        raise SolidWorksConnectionError(
            "SW_DOCUMENT_BUDGET",
            "create_drawing_from_template",
            f"Open document count reached budget ({budget}); please save and close documents from this run",
        )

    if output_path:
        target = Path(_expand_path(str(output_path)))
        if os.path.normcase(str(target.resolve())) == os.path.normcase(str(Path(resolved_template).resolve())):
            raise ValueError("Refusing to overwrite the source drawing template file")
        if target.exists() and not overwrite:
            raise FileExistsError(f"Drawing output already exists and overwrite=False: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
    else:
        fd, temp_name = tempfile.mkstemp(prefix=f"stv_{str(paper_size).upper()}_", suffix=".SLDDRW")
        os.close(fd)
        target = Path(temp_name)

    shutil.copy2(resolved_template, target)
    print(f"Created drawing from template {os.path.basename(resolved_template)} -> {target}")
    return open_document(sw, str(target), read_only=False, silent=True, raise_on_error=True)


def find_template(sw, doc_type="part"):
    """
    自动查找 SolidWorks 文档模板。

    参数:
        sw: SolidWorks 应用对象
        doc_type: "part" | "assembly" | "drawing"

    返回:
        模板文件路径字符串
    """
    doc_type, _ = normalize_doc_type(doc_type)

    type_map = {
        "part": (sw.GetUserPreferenceStringValue(DEFAULT_TEMPLATE_PREFS["part"]), "*.prtdot"),
        "assembly": (sw.GetUserPreferenceStringValue(DEFAULT_TEMPLATE_PREFS["assembly"]), "*.asmdot"),
        "drawing": (sw.GetUserPreferenceStringValue(DEFAULT_TEMPLATE_PREFS["drawing"]), "*.drwdot"),
    }

    default_path, pattern = type_map.get(doc_type, type_map["part"])
    if default_path:
        for candidate_root in str(default_path).split(";"):
            candidate_root = _expand_path(candidate_root.strip().strip('"'))
            if not candidate_root:
                continue

            if os.path.isfile(candidate_root):
                return candidate_root

            if os.path.isdir(candidate_root):
                matches = glob.glob(os.path.join(candidate_root, pattern))
                if matches:
                    return matches[0]

    search_dirs = [
        r"C:\ProgramData\SolidWorks\SOLIDWORKS *\templates",
        r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\chinese-simplified",
        r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english",
    ]
    for search_dir in search_dirs:
        matches = glob.glob(os.path.join(os.path.expandvars(search_dir), pattern))
        if matches:
            return matches[0]

    raise FileNotFoundError(f"Unable to find {doc_type} template file; please specify the path manually")


def ensure_default_templates(sw):
    """
    @brief 配置默认模板并关闭新建文件模板选择提示。
    @param sw SolidWorks 应用对象。
    @return 字典，包含已确认的默认模板路径。
    """
    templates = {}
    for doc_type, preference in DEFAULT_TEMPLATE_PREFS.items():
        template_path = find_template(sw, doc_type)
        templates[doc_type] = template_path
        current_path = str(sw.GetUserPreferenceStringValue(preference) or "")
        if _expand_path(current_path) != _expand_path(template_path):
            sw.SetUserPreferenceStringValue(preference, template_path)
    try:
        sw.SetUserPreferenceToggle(SW_ALWAYS_USE_DEFAULT_TEMPLATES, True)
    except Exception as exc:
        print(f"Note: unable to enable always-use-default-templates: {exc}")
    return templates


def snapshot_open_documents(sw, *, strict=False):
    """
    快照当前已打开的文档标题集合。

    ISldWorks.GetDocuments 返回当前会话全部打开文档；部分版本在无文档时返回
    None 而非空数组。标题是判定"新建结果"的稳定标识，因为 NewDocument 成功后
    新文档尚未保存，GetPathName 为空字符串，无法用路径区分。
    """
    titles = set()
    try:
        documents = get_com_member(sw, "GetDocuments")
    except Exception as error:
        if strict:
            raise SolidWorksConnectionError("SW_DOCUMENT_STATE_UNAVAILABLE", "documents", "Unable to read open document list; document creation blocked") from error
        return titles
    for document in documents or ():
        try:
            titles.add(str(get_com_member(document, "GetTitle")))
        except Exception as error:
            if strict:
                raise SolidWorksConnectionError("SW_DOCUMENT_STATE_UNAVAILABLE", "documents", "Unable to verify existing document identity; document creation blocked") from error
            continue
    return titles


def _find_new_document(sw, preexisting_titles):
    """
    在新建文档后定位真正的新文档。

    只返回标题不在 preexisting_titles 中的文档。绝不回退到裸 ActiveDoc：
    当 NewDocument 失败或返回 None 时，ActiveDoc 可能是用户先前打开的另一个
    文档，把它当作新建结果会让后续所有特征静默画到错误的文档上。
    """
    try:
        documents = get_com_member(sw, "GetDocuments")
    except Exception:
        return None
    for document in documents or ():
        try:
            title = str(get_com_member(document, "GetTitle"))
        except Exception:
            continue
        if title and title not in preexisting_titles:
            return document
    return None


def new_document(sw, doc_type="part", template_path=None, *, max_documents=None):
    """
    创建新文档。

    参数:
        sw: SolidWorks 应用对象
        doc_type: "part" | "assembly" | "drawing"
        template_path: 模板路径，None 则自动查找

    返回:
        新建的 IModelDoc2 对象

    异常:
        RuntimeError: 无法创建文档。此前的实现会在 NewDocument 返回 None 时
            盲取 sw.ActiveDoc，可能把用户已打开的文档误判为新建结果；现在改为
            按文档标题差集定位，定位不到就显式报错。
    """
    doc_type, _ = normalize_doc_type(doc_type)
    if not template_path:
        template_path = find_template(sw, doc_type)
    else:
        template_path = _expand_path(template_path)

    preexisting_titles = snapshot_open_documents(sw, strict=True)
    budget = int(max_documents if max_documents is not None else os.environ.get("SW_MAX_DOCUMENTS", "8"))
    if budget < 1 or len(preexisting_titles) >= budget:
        raise SolidWorksConnectionError("SW_DOCUMENT_BUDGET", "new_document", f"Open document count reached budget ({budget}); please save and close documents from this run")

    model = sw.NewDocument(template_path, 0, 0, 0)
    if model is not None:
        # 正常路径：NewDocument 直接返回文档。仍需确认它确实是新文档，
        # 避免个别版本返回陈旧引用。
        try:
            if str(get_com_member(model, "GetTitle")) in preexisting_titles:
                model = None
        except Exception:
            pass

    if model is None:
        # 退化路径：NewDocument 返回 None 时，按标题差集轮询新文档。
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            model = _find_new_document(sw, preexisting_titles)
            if model is not None:
                break
            time.sleep(0.25)

    if model is None:
        raise RuntimeError(
            f"Failed to create {DOC_TYPE_LABELS.get(doc_type, doc_type)} document: SolidWorks did not return a new document. "
            f"Verify template availability ({template_path}) and ensure no modal dialog is blocking automation."
        )

    print(f"Created new {doc_type} document")
    return model


def open_document(sw, file_path, read_only=False, silent=False, raise_on_error=False):
    """
    打开已有文档。

    参数:
        sw: SolidWorks 应用对象
        file_path: 文件完整路径
        read_only: 是否以只读模式打开
        silent: 是否静默打开
        raise_on_error: 打开失败时是否抛出异常

    返回:
        IModelDoc2 对象
    """
    file_path = _expand_path(file_path)
    if not os.path.exists(file_path):
        message = f"File not found: {file_path}"
        if raise_on_error:
            raise FileNotFoundError(message)
        print(message)
        return None

    # 装配体会把组件文档加载到当前会话；再次 OpenDoc6 可能返回
    # swFileWithSameTitleAlreadyOpen。复用同一路径对象也能保留文档所有权。
    try:
        existing_model = sw.GetOpenDocumentByName(file_path)
    except Exception:
        existing_model = None
    if existing_model is not None:
        print(f"Reusing open document: {file_path}")
        return existing_model

    ext = os.path.splitext(file_path)[1].lower()
    foreign_exts = {".step", ".stp", ".igs", ".iges"}
    type_map = {".sldprt": 1, ".sldasm": 2, ".slddrw": 3}

    errors = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    warnings = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    options = 2 if read_only else 0  # swOpenDocOptions_ReadOnly = 2
    if silent:
        options |= 1  # swOpenDocOptions_Silent = 1

    if ext in foreign_exts:
        if read_only:
            print("Note: LoadFile4 does not support read_only for foreign CAD imports; ignoring parameter")
        if silent:
            print("Note: LoadFile4 does not support OpenDoc6 silent mode for foreign CAD imports; ignoring parameter")
        ensure_default_templates(sw)
        import_data = sw.GetImportFileData(file_path)
        if import_data is None:
            message = f"Failed to get import file data: {file_path}"
            if raise_on_error:
                raise RuntimeError(message)
            print(message)
            return None
        # 非 DXF/DWG、非 Pro/E 外来文件应传 "r"，表示导入为新的 SolidWorks 文档；
        # 空字符串会在部分 SW2024 环境中弹出模板选择对话框并阻塞自动化。
        try:
            model = sw.LoadFile4(file_path, "r", import_data, errors)
        except TypeError:
            # SW2026 的 makepy 强类型代理会对 LoadFile4 的 [out] long
            # 再执行 int(VARIANT)，与 OpenDoc6 的已知问题相同。动态代理
            # 可以正确保留 by-ref 错误码，同时继续复用已取得的导入选项。
            ole_object = getattr(sw, "_oleobj_", None)
            if ole_object is None:
                raise
            dynamic_sw = win32com_client.dynamic.DumbDispatch(ole_object, "SldWorks.Application")
            model = dynamic_sw.LoadFile4(file_path, "r", import_data, errors)
        warnings.value = 0
    else:
        doc_type = type_map.get(ext, 1)
        try:
            model = sw.OpenDoc6(file_path, doc_type, options, "", errors, warnings)
        except TypeError:
            # SW2024 的 makepy 强类型代理可能对 [out] long 再做 int(VARIANT)，
            # 动态代理会把显式 by-ref VARIANT 正确传给原生 OpenDoc6。
            ole_object = getattr(sw, "_oleobj_", None)
            if ole_object is None:
                raise
            dynamic_sw = win32com_client.dynamic.DumbDispatch(ole_object, "SldWorks.Application")
            model = dynamic_sw.OpenDoc6(file_path, doc_type, options, "", errors, warnings)
        if isinstance(model, (tuple, list)):
            values = list(model)
            model = values[0] if values else None
            if len(values) > 1 and values[1] is not None:
                errors.value = int(values[1])
            if len(values) > 2 and values[2] is not None:
                warnings.value = int(values[2])
    if model:
        print(f"Opened: {file_path}")
    else:
        message = f"Open failed, error code: {errors.value} ({classify_sw_file_load_errors(errors.value)}), warning code: {warnings.value} ({classify_sw_file_load_warnings(warnings.value)})"
        if raise_on_error:
            raise SolidWorksDocumentOpenError(message, errors.value, warnings.value)
        print(message)
    return model


def save_document(model, file_path=None, *, zoom_to_fit=True):
    """
    保存文档并保持打开，默认缩放视图以适合屏幕供实时检查。

    参数:
        model: IModelDoc2 对象
        file_path: 另存为路径，None 则保存到当前位置
        zoom_to_fit: 保存成功后是否执行 ViewZoomtofit2()

    返回:
        bool 成功/失败
    """
    errors = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    warnings = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)

    if file_path:
        file_path = _expand_path(file_path)
        _ensure_parent_dir(file_path)
        success = model.Extension.SaveAs(
            file_path, 0, 1, create_empty_dispatch_variant(), errors, warnings
        )
    else:
        success = model.Save3(1, errors, warnings)

    if success:
        if zoom_to_fit:
            zoom_document_to_fit(model)
        print(f"Saved: {file_path or get_com_member(model, 'GetPathName')}")
    else:
        print(f"Save failed (error code: {errors.value}, warning code: {warnings.value})")
    return bool(success)


def mm(value):
    """毫米转米（SolidWorks API 单位）。"""
    return value / 1000.0


def deg(value):
    """角度转弧度。"""
    import math
    return value * math.pi / 180.0


SW_PREF_INPUT_DIM_VAL_ON_CREATE = 10
STV_TEMPLATES_META_RELATIVE = Path("config/stv_templates_meta.json")


def load_stv_templates_meta(meta_path=None):
    """Load pre-audited STV 2026 A2/A3/A4 template geometry and property metadata."""
    path = Path(meta_path) if meta_path else (SKILL_ROOT / STV_TEMPLATES_META_RELATIVE)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def configure_silent_automation(sw, *, disable_dim_input_dialog=True):
    """Disable blocking SolidWorks UI dialogs (such as Modify Dimension popups).

    Returns a dict with previous preference values so callers can restore if desired.
    """
    previous = {}
    if sw is None:
        return previous
    if disable_dim_input_dialog:
        try:
            previous["swInputDimValOnCreate"] = bool(
                sw.GetUserPreferenceToggle(SW_PREF_INPUT_DIM_VAL_ON_CREATE)
            )
        except Exception:
            previous["swInputDimValOnCreate"] = None
        try:
            sw.SetUserPreferenceToggle(SW_PREF_INPUT_DIM_VAL_ON_CREATE, False)
        except Exception:
            pass
    return previous


@contextmanager
def silent_com_mode(sw, *, restore=False):
    """Ensure SolidWorks runs without modal dimension popups inside a block."""
    previous = configure_silent_automation(sw, disable_dim_input_dialog=True)
    try:
        yield previous
    finally:
        if restore and sw is not None and previous.get("swInputDimValOnCreate") is not None:
            try:
                sw.SetUserPreferenceToggle(
                    SW_PREF_INPUT_DIM_VAL_ON_CREATE,
                    bool(previous["swInputDimValOnCreate"]),
                )
            except Exception:
                pass


def run_with_dialog_watchdog(fn, *, pid=None, timeout_seconds=20.0, poll_interval=0.5):
    """Run a COM callable on the current STA thread while watching for hidden modal dialogs.

    If the call takes longer than ``timeout_seconds`` and SolidWorks displays a visible
    ``#32770`` modal dialog, a diagnostic warning is printed immediately with the dialog title.
    """
    done = threading.Event()
    detected_dialogs = []

    def _watch():
        start = time.monotonic()
        reported = set()
        while not done.wait(poll_interval):
            if time.monotonic() - start < float(timeout_seconds):
                continue
            try:
                dialogs = detect_solidworks_modal_dialogs(pid=pid)
            except Exception:
                dialogs = []
            for dlg in dialogs:
                key = (dlg["pid"], dlg["title"])
                if key not in reported:
                    reported.add(key)
                    detected_dialogs.append(dlg)
                    print(
                        f"[COM WATCHDOG] SolidWorks PID {dlg['pid']} has a visible modal dialog "
                        f"blocking COM after {time.monotonic() - start:.1f}s: {dlg['title']!r}",
                        flush=True,
                    )

    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    try:
        return fn()
    finally:
        done.set()
        watcher.join(timeout=1.0)


def connect_solidworks_live(
    version=2024,
    *,
    wait_seconds=10,
    allow_attach_fallback=True,
    silent_mode=True,
    visible=True,
    user_control=True,
    return_metadata=True,
):
    """Connect to SolidWorks for live interactive modeling with zombie/dialog diagnostics.

    Unlike default ``connect_solidworks()``, this helper explicitly opts into verified
    PID/version attach fallback when ROT is temporarily unavailable, enforces visible
    user-controlled window state, and disables blocking dimension input popups.
    """
    windows_before = inspect_solidworks_windows()
    zombie_pids = [pid for pid, meta in windows_before.items() if not meta.get("has_visible_window")]
    modal_dialogs = [
        {"pid": pid, "title": title}
        for pid, meta in windows_before.items()
        for title in meta.get("modal_dialogs", [])
    ]

    prev_env = os.environ.get("SW_ATTACH_EXISTING_DISPATCH")
    if allow_attach_fallback:
        os.environ["SW_ATTACH_EXISTING_DISPATCH"] = "1"
    try:
        sw, model, metadata = connect_solidworks(
            version=version,
            wait_seconds=wait_seconds,
            visible=visible,
            user_control=user_control,
            ensure_visible=True,
            return_metadata=True,
        )
    except SolidWorksConnectionError as exc:
        if zombie_pids:
            raise SolidWorksConnectionError(
                exc.code,
                exc.stage,
                f"{exc}; detected headless/zombie SLDWORKS.exe PID(s) with no visible window: {zombie_pids}",
            ) from exc
        raise
    finally:
        if allow_attach_fallback:
            if prev_env is None:
                os.environ.pop("SW_ATTACH_EXISTING_DISPATCH", None)
            else:
                os.environ["SW_ATTACH_EXISTING_DISPATCH"] = prev_env

    if silent_mode:
        configure_silent_automation(sw, disable_dim_input_dialog=True)

    metadata["zombie_pids_detected"] = zombie_pids
    metadata["modal_dialogs_detected"] = modal_dialogs
    metadata["silent_mode"] = bool(silent_mode)
    if return_metadata:
        return sw, model, metadata
    return sw, model
