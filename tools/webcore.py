#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""webcore.py —— kibo 本地服务的公共层（HTTP 框架 + 地图接口，零第三方依赖）。

这个文件里**只有**地图页需要的东西：静态文件、地图表、游戏状态文本、底图。
它不包含任何项目看板 / 缺陷库 / 知识库的实现，因此可以安全地打进对外发布的
`kibo-server.exe`。

内部管理功能（看板、缺陷库、知识库）在 `board_server.py` 里，它继承本文件的
`BaseHandler` 再叠加自己的路由；反过来说，本文件不 import 它，所以打包
`map_server.py` 时不会把内部代码带进 exe。

地图接口（docs/map.html 使用，全部只读）:
    GET /api/health                 -> 存活 + 状态目录名 + 契约版本
    GET /api/maps                   -> docs/mapdata/maps.json（缺失返回空地图表）
    GET /api/state?file=player.txt  -> 游戏状态目录里的文本（CONTRACT 白名单，硬锁目录）
    GET /api/eggs /api/known /api/chests-opened -> 记忆库 JSON（损坏返回 500，不伪装成空库）
    GET /api/mapimage?area=100000   -> ok-ap 的底图二进制（路径必须在资产根内）
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- 路径与常量


def _base_dir() -> Path:
    """程序根目录：源码运行时是仓库根，PyInstaller 打包后是 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT_DIR = _base_dir()
# 与 docs/CONTRACT.md、tools/check_state.py 的 CONTRACT_VERSION 必须一致。
# selftest.py 会读这几个文件比对，改一处忘改另一处会被测试抓出来。
CONTRACT_VERSION = "2.6"

# KIBO_DOCS：显式指定 docs 目录（打包后的 exe 不在包根时用它，冒烟测试也用它）
_ENV_DOCS = os.environ.get("KIBO_DOCS", "").strip()
DOCS_DIR = Path(_ENV_DOCS).resolve() if _ENV_DOCS else (ROOT_DIR / "docs").resolve()

MAX_BODY = 1024 * 1024              # 请求体上限 1 MiB
MAX_TEXT = 4000                     # 单个长文本字段长度上限（供上层复用）
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
}

# ---------------------------------------------------------------- 全图视图数据源
# maps.json 由 tools/mapdata.py 生成；只记 ok-ap 的绝对路径，不复制底图。
MAPS_FILE = DOCS_DIR / "mapdata" / "maps.json"
# ok-ap 地图资产根：/api/mapimage 解析后的绝对路径必须落在这个前缀内。
# 默认空：对外发行包的 maps.json 用相对路径 images/*.jpg（相对 docs/mapdata/）。
# 若用 tools/mapdata.py 生成了绝对路径，把 KIBO_MAP_ASSET_ROOT 指向你自己的
# 游戏地图资源目录即可，不需要改代码。
_asset_root_env = os.environ.get("KIBO_MAP_ASSET_ROOT", "").strip()
MAP_ASSET_ROOT = Path(_asset_root_env).resolve() if _asset_root_env else Path(".").resolve()
MAP_IMAGE_SUFFIXES = (".jpg", ".jpeg")
# /api/state 的文件白名单：只允许 docs/CONTRACT.md 里列出的文件名（精确匹配）
STATE_FILES = (
    "targets.txt",
    "interacts.txt",
    "items.txt",
    "player.txt",
    "units.txt",
    "eggs.txt",
    "chests.txt",       # 当前 AOI 内的紫色宝箱（实时）
    "chests-opened.txt",# 已开启的宝箱（实体消失 + 玩家在交互距离内）
    "chests-opened.json",  # GUI 持久化的已开启宝箱（跨 mod 重载/重启）
    "chest-index.json",    # GUI 持久化的全图宝箱点位索引（跨 mod 重载/重启）
    "snapshot.txt",     # 采集快照有效性声明（1.8：valid/invalid + reason）
    "scan-chests.txt",  # 扫描建库得到的全图紫色宝箱清单
    "radar.txt",
    "heartbeat.txt",   # 会话/周期/心跳，地图判活用
    "known.json",
    "eggs.json",
    "map-labels.json",
)
STATE_MAX_BYTES = 4 * 1024 * 1024   # units.txt 可达数千行，留足余量
AREA_RE = re.compile(r"[0-9]{1,12}")


class ApiError(Exception):
    """可直接转成 JSON 错误响应的异常（校验失败统一 400，不走 500）。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------------------------------------------------------------- 状态目录
# 规则必须与 GUI（kibo-tool/kibo_tool.py 的 resolve_paths）一致：任何盘符、
# 任何目录名都能用，绝不写死开发机路径。改这里时要同步改那边，
# selftest.py 会拿同一份 fixture 比对两边的结论。
#
# 优先级：KIBO_STATE → 配置里存在的数据目录 → 自动探测（数据目录已在）
#        → 配置里还没建出来的数据目录 → 自动探测的安装根 → None
CONFIG_NAME = "server-config.json"


def _squash(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def _looks_like_loader(name) -> bool:
    """目录名里带 azurlua（AzurLua / azur-lua / AzurLuaModLoader…）都算。"""
    return "azurlua" in _squash(name)


def _fixed_drive_roots():
    """本机固定磁盘的盘符根（不碰网络盘 / 光驱，避免卡住）。"""
    if os.name != "nt":
        return [Path("/")]
    roots = []
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        mask = int(k32.GetLogicalDrives())
        for i in range(26):
            if not (mask & (1 << i)):
                continue
            root = "%s:\\" % chr(ord("A") + i)
            try:
                if int(k32.GetDriveTypeW(root)) == 3:   # 3 = DRIVE_FIXED
                    roots.append(Path(root))
            except Exception:
                continue
    except Exception:
        pass
    return roots


def _candidate_dirs():
    """可能装着 AzurLua 的目录（只做一层列举，不递归整盘）。"""
    out = []
    home = Path(os.path.expanduser("~"))
    bases = []
    for key in ("LOCALAPPDATA", "APPDATA", "ProgramFiles", "ProgramFiles(x86)",
                "ProgramData"):
        value = os.environ.get(key)
        if value:
            bases.append(Path(value))
    bases.append(home)
    for sub in ("Downloads", "Desktop", "Documents", "Games"):
        p = home / sub
        if p.is_dir():
            bases.append(p)
    for base in bases:
        out.append(base / "AzurLuaModLoader")
        try:
            for name in os.listdir(base):
                if _looks_like_loader(name):
                    out.append(base / name)
        except Exception:
            pass
    for drive in _fixed_drive_roots():
        out.append(drive / "AzurLuaModLoader")
        try:
            for name in os.listdir(drive):
                if _looks_like_loader(name):
                    out.append(drive / name)
        except Exception:
            pass
    seen = set()
    result = []
    for p in out:
        try:
            key = os.path.normcase(str(p.resolve()))
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        try:
            if p.is_dir():
                result.append(p)
        except Exception:
            continue
    return result


def _root_score(root: Path) -> int:
    """AzurLua 安装根的可信度打分；0 表示不像。"""
    score = 0
    if (root / "state" / "kibo.hudrange").is_dir():
        score += 8
    if (root / "enabled.ini").is_file():
        score += 4
    if (root / "config" / "kibo.hudrange.ini").is_file():
        score += 2
    if (root / "mods").is_dir():
        score += 1
    if (root / "state").is_dir():
        score += 1
    return score


def _leaf_mtime(root: Path) -> float:
    """数据目录的修改时间，用于多安装时排序（读不到当 0）。"""
    try:
        return (root / "state" / "kibo.hudrange").stat().st_mtime
    except Exception:
        return 0.0


def find_loader_roots():
    """自动探测 AzurLua 安装根 → [(score, Path)]，可信度降序。"""
    found = []
    for d in _candidate_dirs():
        try:
            score = _root_score(d)
        except Exception:
            continue
        if score >= 2:
            found.append((score, d))
    found.sort(key=lambda kv: (-kv[0], -_leaf_mtime(kv[1]), str(kv[1])))
    return found


def normalize_state_dir(path):
    """任意层级 → <root>\\state\\kibo.hudrange；识别不了返回 None。"""
    if not path:
        return None
    try:
        p = Path(str(path).strip().strip('"')).expanduser().resolve()
    except Exception:
        return None
    name = p.name.lower()
    if name == "kibo.hudrange":
        return p
    leaf = p / "state" / "kibo.hudrange"
    if leaf.is_dir():
        return leaf
    if name == "state":
        # 选的是 <root>\state：有 kibo.hudrange 子目录就用它，
        # 否则这个目录本身就是状态目录（例如 KIBO_STATE 指向 fixtures\state）
        sub = p / "kibo.hudrange"
        return sub if sub.is_dir() else p
    if (p / "kibo.hudrange").is_dir():
        return p / "kibo.hudrange"
    if (p / "enabled.ini").is_file() or (p / "mods").is_dir():
        return leaf
    return None


def _config_state_dir():
    """server-config.json 里的 state_dir（已归一，可能不存在）。"""
    try:
        cfg = _base_dir() / CONFIG_NAME
        if not cfg.is_file():
            return None, ""
        data = json.loads(cfg.read_text(encoding="utf-8-sig"))
        raw = data.get("state_dir")
        if not isinstance(raw, str) or not raw.strip():
            return None, ""
        return normalize_state_dir(raw), raw.strip()
    except Exception:
        return None, ""


def _load_state_dir():
    """解析状态目录 → (Path | None, source)。"""
    env = os.environ.get("KIBO_STATE", "").strip()
    if env:
        return normalize_state_dir(env) or Path(env), "env"

    configured, _raw = _config_state_dir()
    if configured is not None and configured.is_dir():
        return configured, "config"

    roots = find_loader_roots()
    for _score, root in roots:
        leaf = root / "state" / "kibo.hudrange"
        if leaf.is_dir():
            return leaf, "auto"
    if configured is not None:
        root = configured.parent.parent
        if (root / "enabled.ini").is_file() or (root / "mods").is_dir():
            return configured, "config-missing"
    if roots:
        return roots[0][1] / "state" / "kibo.hudrange", "auto-missing"
    return None, "none"


STATE_DIR, STATE_SOURCE = _load_state_dir()


def _state_dir_source() -> str:
    """状态目录来自哪一层：env / config / auto / config-missing / auto-missing / none。"""
    return STATE_SOURCE


def _runtime_status() -> dict:
    """读 <AzurLua>\\status.json → {"state": ok|failed|unknown, "detail": "..."}。

    failed 时从 logs\\azlua-<pid>.log 尾部取最后一条 [runtime] FAILED 行。
    只给地图页用来区分「mod 运行时被终止」和「只是没数据」；
    不含绝对路径，不泄露开发机信息。
    """
    if STATE_DIR is None:
        return {"state": "unknown", "detail": ""}
    root = STATE_DIR.parent.parent
    try:
        data = json.loads((root / "status.json").read_text(encoding="utf-8-sig"))
    except Exception:
        return {"state": "unknown", "detail": ""}
    if not isinstance(data, dict):
        return {"state": "unknown", "detail": ""}
    runtime = str(data.get("runtime") or "").strip().lower()
    if runtime in ("ready", "ok"):
        return {"state": "ok", "detail": ""}
    if runtime in ("failed", "error", "crashed", "stopped"):
        detail = ""
        pid = data.get("pid")
        try:
            raw = (root / "logs" / ("azlua-%s.log" % pid)).read_bytes()[-8192:]
            for line in reversed(raw.decode("utf-8", "replace").splitlines()):
                if "FAILED" in line:
                    detail = line.strip()[:200]
                    break
        except Exception:
            pass
        return {"state": "failed", "detail": detail}
    return {"state": "unknown", "detail": runtime}


# ---------------------------------------------------------------- 基础工具


def _load_json(path: Path, fallback=None, required: bool = False):
    """读取 JSON；不存在时返回 fallback（required=True 则报错）。"""
    if not path.exists():
        if required:
            raise ApiError(500, f"缺少数据文件: {path.name}")
        return fallback
    try:
        # utf-8-sig：PowerShell 的 Set-Content -Encoding UTF8 会写 BOM，
        # 用严格 utf-8 会直接 JSONDecodeError。
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ApiError(500, f"读取 {path.name} 失败: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiError(
            500, f"{path.name} 不是合法 JSON（第 {exc.lineno} 行: {exc.msg}）"
        ) from exc


# ---------------------------------------------------------------- 地图数据


def load_maps() -> dict:
    """/api/maps 的 payload：maps.json 缺失或损坏时降级为空地图表，不报 500。"""
    if not MAPS_FILE.is_file():
        return {"version": 1, "maps": [], "warning": "地图表缺失"}
    try:
        data = json.loads(MAPS_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"version": 1, "maps": [], "warning": f"地图表损坏: {exc}"}
    if not isinstance(data, dict):
        return {"version": 1, "maps": [], "warning": "地图表顶层不是对象"}
    data.setdefault("version", 1)
    if not isinstance(data.get("maps"), list):
        data["maps"] = []
    return data


def state_file_path(name) -> Path:
    """把 ?file= 解析成状态目录里的真实路径。

    白名单精确匹配（CONTRACT 里的文件名），再叠一层解析后目录校验：
    `../`、`%2e%2e`、反斜杠、绝对路径、NUL 一律 403。
    """
    if not isinstance(name, str) or not name:
        raise ApiError(400, "缺少 file 参数")
    if "\x00" in name:
        raise ApiError(403, "file 参数包含非法字符")
    if name not in STATE_FILES:
        raise ApiError(403, "只允许读取 CONTRACT 列出的状态文件")

    if STATE_DIR is None:
        raise ApiError(503, "没找到 AzurLua 数据目录（E-101）：请检查 AzurLua 是否已安装、"
                            "或用 server-config.json 的 state_dir 指定")
    root = STATE_DIR.resolve()
    target = (root / name).resolve()
    if target.parent != root or not target.is_relative_to(root):
        raise ApiError(403, "禁止访问状态目录以外的路径")
    return target


def map_image_path(area) -> Path:
    """/api/mapimage 的路径解析：area 必须是纯数字，且 maps.json 里的 image
    解析后必须仍在 ok-ap 的 assets/map 之下（否则 403）。"""
    area_text = area if isinstance(area, str) else ""
    area_text = area_text.strip()
    if not AREA_RE.fullmatch(area_text):
        raise ApiError(403, f"area 参数非法: {area_text!r}")
    area_id = int(area_text)

    entry = None
    for item in load_maps().get("maps") or []:
        if not isinstance(item, dict):
            continue
        try:
            if int(item.get("area_id")) == area_id:
                entry = item
                break
        except (TypeError, ValueError):
            continue
    if entry is None:
        raise ApiError(404, f"未知地图: {area_id}")

    image = entry.get("image")
    if not isinstance(image, str) or not image.strip():
        raise ApiError(404, f"地图 {area_id} 没有可用底图（maps.json 的 image 为空）")

    raw = image.strip()
    # 相对路径（发布包内置底图）：相对 docs/mapdata/ 解析
    if not Path(raw).is_absolute():
        target = (MAPS_FILE.parent / raw).resolve()
    else:
        target = Path(raw).resolve()
    root = MAP_ASSET_ROOT.resolve()
    bundled = (MAPS_FILE.parent).resolve()
    if not (target.is_relative_to(root) or target.is_relative_to(bundled)):
        raise ApiError(403, "底图路径不在允许目录内")
    if target.suffix.lower() not in MAP_IMAGE_SUFFIXES:
        raise ApiError(403, "底图只允许 jpg/jpeg")
    if not target.is_file():
        raise ApiError(404, f"底图文件不存在: {target.name}")
    return target


# ---------------------------------------------------------------- 请求处理


class BaseHandler(BaseHTTPRequestHandler):
    """地图服务的基础处理器。

    子类（内部看板服务）可以 override ``_api`` / ``_static`` 叠加自己的路由，
    叠加完再调 ``super()`` 回到这里的地图逻辑。
    """

    server_version = "kibo-map/1.0"
    protocol_version = "HTTP/1.1"

    # ---- 日志：一行一条，方便后台调试
    def log_message(self, fmt: str, *args) -> None:
        sys.stdout.write(
            "[%s] %s %s\n" % (time.strftime("%H:%M:%S"), self.address_string(), fmt % args)
        )
        sys.stdout.flush()

    # ---- 方法入口
    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def _check_host(self) -> None:
        """只接受本机 Host，挡住 DNS rebinding 一类把域名指到 127.0.0.1 的玩法。"""
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return
        name = host.rsplit(":", 1)[0].strip("[]").lower()
        if name and name not in ALLOWED_HOSTS:
            raise ApiError(403, f"拒绝的 Host: {host}")

    def _check_origin(self) -> None:
        """写操作若带 Origin，必须来自本机页面。

        命令行工具通常不发 Origin，这种情况放行——本机工具没有账号体系，
        再加令牌只会让调用方更麻烦；Host/Origin + 仅监听 127.0.0.1 已经够用。
        但 file:// 页面（Origin: null）一律拒绝：那是本地 HTML 最容易被诱导的场景。
        """
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return
        if origin == "null":
            raise ApiError(403, "拒绝 file:// 页面发起的写请求")
        try:
            host = (urllib.parse.urlsplit(origin).hostname or "").lower()
        except Exception:
            raise ApiError(403, f"非法的 Origin: {origin}") from None
        if host not in ALLOWED_HOSTS:
            raise ApiError(403, f"拒绝的 Origin: {origin}")

    def _dispatch(self, method: str) -> None:
        try:
            self._check_host()
            if method in ("POST", "PATCH", "PUT", "DELETE"):
                self._check_origin()
            split = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(split.path)
            query = urllib.parse.parse_qs(split.query, keep_blank_values=True)
            if path.startswith("/api/"):
                self._api(method, path, query)
            elif method == "GET":
                self._static(path)
            else:
                raise ApiError(405, "静态资源仅支持 GET")
        except ApiError as exc:
            self._send_json(exc.status, {"ok": False, "error": exc.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # 兜底：任何未预期异常都返回 JSON，不裸崩连接
            traceback.print_exc()
            try:
                self._send_json(500, {"ok": False, "error": f"服务内部错误: {exc}"})
            except Exception:
                pass

    # ---- 响应输出
    def _send_json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, text: str, extra_headers: dict | None = None) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        if status >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    # ---- 请求体
    def _read_json_object(self) -> dict:
        header = self.headers.get("Content-Length")
        if header is None:
            raise ApiError(411, "缺少 Content-Length")
        try:
            length = int(header)
        except ValueError:
            raise ApiError(400, "Content-Length 非法") from None
        if length <= 0:
            raise ApiError(400, "请求体为空，需要 JSON 对象")
        if length > MAX_BODY:
            self.close_connection = True
            raise ApiError(413, "请求体过大（上限 1 MiB）")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError:
            raise ApiError(400, "请求体必须是 UTF-8") from None
        except json.JSONDecodeError as exc:
            raise ApiError(400, f"JSON 解析失败（第 {exc.lineno} 行: {exc.msg}）") from None
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return data

    # ---- 静态资源
    _INDEX_FILE = "map.html"

    def _static(self, path: str) -> None:
        rel = self._INDEX_FILE if path in ("", "/") else path.lstrip("/")
        if "\x00" in rel:
            raise ApiError(400, "路径包含非法字符")
        if not rel:
            rel = self._INDEX_FILE
        target = (DOCS_DIR / rel).resolve()
        if not target.is_relative_to(DOCS_DIR):
            raise ApiError(403, "禁止访问 docs/ 以外的路径")
        try:
            parts = target.relative_to(DOCS_DIR).parts
        except ValueError:
            raise ApiError(403, "禁止访问 docs/ 以外的路径") from None
        if any(part.startswith(".") for part in parts):
            raise ApiError(403, "禁止访问隐藏文件")
        if target.is_dir():
            target = (target / "index.html").resolve()
            if not target.is_relative_to(DOCS_DIR) or not target.is_file():
                raise ApiError(404, "目录不可浏览")
        if not target.is_file():
            raise ApiError(404, f"文件不存在: {rel}")
        ctype = CONTENT_TYPES.get(target.suffix.lower())
        if not ctype:
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        try:
            body = target.read_bytes()
        except OSError as exc:
            raise ApiError(500, f"读取文件失败: {exc}") from exc
        self._send_bytes(200, body, ctype)

    # ---- API 路由（只有地图）
    def _api(self, method: str, path: str, query: dict) -> None:
        if path == "/api/health":
            self._require(method, "GET")
            runtime = _runtime_status()
            return self._send_json(
                200,
                {
                    "ok": True,
                    "time": datetime.now().astimezone().isoformat(timespec="seconds"),
                    # 只报目录名与优先级来源，不泄露绝对路径；
                    # GUI 用 stateDirName 与自己的 STATE 目录名比对是否一致。
                    # 没找到目录时返回空串，地图页据此显示 E-101 提示。
                    "stateDirName": STATE_DIR.name if STATE_DIR else "",
                    "stateDirFound": bool(STATE_DIR),
                    "stateDirSource": _state_dir_source(),
                    # runtime failed = mod 已被加载器终止，地图刷新不会恢复
                    "runtimeState": runtime["state"],
                    "runtimeReady": (None if runtime["state"] == "unknown"
                                     else runtime["state"] == "ok"),
                    "runtimeDetail": runtime["detail"],
                    "contractVersion": CONTRACT_VERSION,
                },
            )

        # ---- 全图视图：地图表
        if path == "/api/maps":
            self._require(method, "GET")
            return self._send_json(200, load_maps())

        # ---- 全图视图：游戏状态文本（白名单 + 目录锁定）
        if path == "/api/state":
            self._require(method, "GET")
            name = (query.get("file") or [""])[0]
            target = state_file_path(name)
            if not target.is_file():
                raise ApiError(404, f"状态文件不存在: {target.name}")
            try:
                size = target.stat().st_size
                if size > STATE_MAX_BYTES:
                    raise ApiError(413, f"状态文件过大: {size} 字节")
                mtime = target.stat().st_mtime
                raw = target.read_bytes()
            except OSError as exc:
                raise ApiError(500, f"读取状态文件失败: {exc}") from exc
            # 游戏侧可能正在写（读到半行）：容错解码，不因编码问题 500
            text = raw.decode("utf-8-sig", errors="replace")
            return self._send_text(
                200,
                text,
                {
                    "X-File-Mtime": f"{mtime:.6f}",
                    "X-State-File": target.name,
                    "X-State-Bytes": str(len(raw)),
                },
            )

        # ---- 全图视图：记忆库（蛋 / 奇波 / 宝箱点位索引），键为 acct|map|id 或 acct|map|x,z
        if path in ("/api/eggs", "/api/known", "/api/chests-opened", "/api/chest-index"):
            self._require(method, "GET")
            name = {"/api/eggs": "eggs.json",
                    "/api/known": "known.json",
                    "/api/chests-opened": "chests-opened.json",
                    "/api/chest-index": "chest-index.json"}[path]
            if STATE_DIR is None:
                return self._send_json(200, {})
            target = STATE_DIR / name
            if not target.is_file():
                return self._send_json(200, {})
            try:
                if target.stat().st_size > STATE_MAX_BYTES:
                    raise ApiError(413, f"记忆库过大: {name}")
                raw = target.read_bytes()
            except OSError as exc:
                raise ApiError(500, f"读取记忆库失败: {exc}") from exc
            try:
                data = json.loads(raw.decode("utf-8-sig", errors="replace"))
            except (ValueError, TypeError) as exc:
                # 损坏的 JSON 不能伪装成「空库」，否则前端会以为「今天没目标」
                raise ApiError(500, f"{name} 不是合法 JSON：{exc}") from exc
            if not isinstance(data, dict):
                raise ApiError(500, f"{name} 顶层必须是对象")
            return self._send_json(200, data)

        # ---- 全图视图：底图二进制（路径必须在 ok-ap assets/map 前缀内）
        if path == "/api/mapimage":
            self._require(method, "GET")
            area = (query.get("area") or [""])[0]
            target = map_image_path(area)
            try:
                body = target.read_bytes()
            except OSError as exc:
                raise ApiError(500, f"读取底图失败: {exc}") from exc
            return self._send_bytes(200, body, "image/jpeg")

        raise ApiError(404, f"未知接口: {path}")

    def _require(self, method: str, allowed) -> None:
        if isinstance(allowed, str):
            allowed = (allowed,)
        if method not in allowed:
            raise ApiError(405, "该接口仅支持 " + "/".join(allowed))


# ---------------------------------------------------------------- 启动


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.25)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def main(argv=None, handler_cls=BaseHandler, description="kibo 本地地图服务") -> int:
    parser = argparse.ArgumentParser(description=description + "（Python 标准库）")
    parser.add_argument("--port", type=int, default=8770, help="监听端口（默认 8770）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)

    if not DOCS_DIR.is_dir():
        print(f"[错误] 找不到目录: {DOCS_DIR}", file=sys.stderr)
        return 1
    if not 1 <= args.port <= 65535:
        print(f"[错误] 端口不合法: {args.port}", file=sys.stderr)
        return 1
    if _port_in_use(args.port):
        print(
            f"[错误] 127.0.0.1:{args.port} 已被占用；换 --port 或先停掉旧进程。",
            file=sys.stderr,
        )
        return 1

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), handler_cls)
    except OSError as exc:
        print(f"[错误] 无法监听 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 1
    httpd.daemon_threads = True

    url = f"http://127.0.0.1:{args.port}"
    print(f"kibo 地图服务已启动: {url}/map.html")
    print(f"  静态根: {DOCS_DIR}")
    print(f"  健康检查: {url}/api/health")
    print("  按 Ctrl+C 停止服务。")
    sys.stdout.flush()

    if not args.no_browser:
        timer = threading.Timer(0.6, lambda: webbrowser.open(url + "/map.html"))
        timer.daemon = True
        timer.start()

    try:
        httpd.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\n正在停止服务…")
    finally:
        httpd.server_close()
    return 0
