#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kibo 状态文件契约校验器（仅依赖 Python 标准库）。

对 D:\\AzurLuaModLoader\\state\\kibo.hudrange 下的状态文件逐行做格式校验，
输出人类可读报告。契约正文见 docs/CONTRACT.md，两者必须同步修改。

退出码
  0  全部通过（无错误；警告不影响退出码）
  1  存在错误（格式漂移 / 必需文件缺失 / JSON 损坏）

用法
  python tools\\check_state.py
  python tools\\check_state.py --state "D:\\AzurLuaModLoader\\state\\kibo.hudrange"
  python tools\\check_state.py --json > report.json
  python tools\\check_state.py --quiet            # 只打错误 + 汇总

本脚本**只读**，绝不写入 state 目录。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 常量：与 docs/CONTRACT.md 一一对应，改一处必须改两处
# ---------------------------------------------------------------------------

CONTRACT_VERSION = "2.6"

DEFAULT_STATE = r"D:\AzurLuaModLoader\state\kibo.hudrange"
ENV_STATE = "KIBO_STATE"

# 数值：十进制，可选负号 / 小数点。禁止科学计数法、+ 号、千分位。
NUM = r"-?[0-9]+(?:\.[0-9]+)?"
ID = r"[0-9]+"

DIRS = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")
KINDS = ("E", "S", "H")
KIND_LABEL = {"E": "蛋", "S": "采集", "H": "攻击采集"}

# 时间：yyyy-MM-dd HH:mm:ss（本地时间）
RE_SEEN = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$")

# --- 通用元数据头行（1.3 新增）---
# 所有状态文件（targets / player / eggs / heartbeat）最前面可以连续出现若干行
# ``#key=value``；key 必须是本文件允许的集合，value 必须匹配对应正则。
RE_META_HEAD = re.compile(r"^#([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
RE_SESSION = re.compile(r"^[0-9]+-[0-9]+$")            # 会话 id：<unix>-<pid 后缀>
RE_CYCLE = re.compile(r"^[0-9]{8}$")                   # 刷新周期：yyyymmdd（按 04:00 边界）
RE_SCAN_ID = re.compile(r"^[0-9]+-[0-9]+$")

# 通用键：任何状态文件都可以带
META_VALUE_RES: Dict[str, "re.Pattern[str]"] = {
    "session": RE_SESSION,
    "cycle": RE_CYCLE,
    "updated": re.compile(r"^%s$" % NUM),
    # 2.0：账号/地图 允许出现在任何带元数据的文件里（宝箱按 acct|map|cycle 归档）
    "acct": re.compile("^%s$" % ID),
    "map": re.compile("^%s$" % ID),
}

# --- targets.txt ---
RE_TGT_HEAD = re.compile(r"^#([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
RE_TGT_ROW = re.compile(r"^(%s),(%s),(%s),(%s)$" % (ID, NUM, NUM, NUM))
META_EXTRA_TARGETS: Dict[str, "re.Pattern[str]"] = {
    "acct": re.compile("^%s$" % ID),
    "map": re.compile("^%s$" % ID),
}

# --- heartbeat.txt（1.3 新增）---
META_EXTRA_HEARTBEAT: Dict[str, "re.Pattern[str]"] = {
    "ts": re.compile(r"^%s$" % NUM),
    "state": re.compile(r"^[a-z][a-z0-9_]{0,31}$"),
    "acct": re.compile("^%s$" % ID),
    "map": re.compile("^%s$" % ID),
}

# --- scan-eggs.txt（1.3 新增）---
META_EXTRA_SCAN_EGGS: Dict[str, "re.Pattern[str]"] = {
    "scan_id": RE_SCAN_ID,
}

# --- eggs.txt / chests.txt（1.8 新增）---
# 只有「单位表枚举成功」的写盘才带 #snapshot=valid；读方靠它决定能不能做
# 「缺席 = 已收集」的推断（见 CONTRACT §0.2 规则 6）。
META_EXTRA_SNAPSHOT: Dict[str, "re.Pattern[str]"] = {
    "snapshot": re.compile(r"^valid$"),
}

# scan-chests.txt 还带扫描标识（2.0 起与 #session/#cycle/#acct/#map 一起出现）
META_EXTRA_SCAN_CHESTS: Dict[str, "re.Pattern[str]"] = {
    "snapshot": re.compile(r"^valid$"),
    "scan_id": RE_SCAN_ID,
}

# --- interacts.txt（新 6 字段 / 旧 5 字段）---
RE_INT_NEW = re.compile(r"^([ESH]),(%s),(%s),(%s),([^,]+),(%s)$" % (NUM, NUM, NUM, ID))
RE_INT_OLD = re.compile(r"^([ESH]),(%s),(%s),(%s),([^,]+)$" % (NUM, NUM, NUM))

# --- items.txt ---
RE_ITEM = re.compile(r"^([ESH]),(%s),(%s),(%s),(%s),(%s)$" % (ID, ID, NUM, NUM, NUM))

# --- units.txt ---
RE_UNIT = re.compile(r"^(%s)$" % ID)

# --- eggs.txt ---
RE_EGG = re.compile(r"^(%s),(%s),(%s),(%s)$" % (ID, NUM, NUM, NUM))

# --- player.txt ---
RE_PLAYER_L1 = re.compile(r"^(%s),(%s),(%s)$" % (NUM, NUM, NUM))
RE_PLAYER_L2 = re.compile(r"^(%s),(%s)$" % (NUM, NUM))

# --- radar.txt: 我 (x,z) y=.. f=(fx,fz) ---
RE_RADAR_HEAD = re.compile(
    r"^我 \((%s),(%s)\) y=(%s) f=\((%s),(%s)\)$" % (NUM, NUM, NUM, NUM, NUM)
)

# --- known.json / eggs.json ---
RE_HIST_KEY = re.compile(r"^(%s)\|(%s)\|(%s)$" % (ID, ID, ID))
HIST_REQUIRED = ("x", "y", "z", "seen", "minD")
# 1.2 新增 dwell；1.3 新增 cycle（世界刷新周期，缺省表示旧库/未知）
HIST_FIELDS = HIST_REQUIRED + ("dwell", "cycle")

# --- map-labels.json ---
RE_MAP_KEY = re.compile(r"^(%s)$" % ID)
RE_MAP_VAL = re.compile(r"^[A-Z]+[0-9]*$")

# 契约内文件清单：(文件名, 是否必需)
CONTRACT_FILES: Tuple[Tuple[str, bool], ...] = (
    ("targets.txt", True),
    ("interacts.txt", True),
    ("player.txt", False),
    ("items.txt", False),
    ("units.txt", False),
    ("eggs.txt", False),
    ("radar.txt", False),
    ("known.json", False),
    ("eggs.json", False),
    ("map-labels.json", False),
    ("heartbeat.txt", False),
    ("snapshot.txt", False),
    ("chests.txt", False),
    ("chests-opened.txt", False),
    ("scan-chests.txt", False),
    ("scan-progress.txt", False),
    ("scan-done.txt", False),
    ("scan-eggs.txt", False),
)

# 已知但不在契约内（调试用 / 备份），只列名字，不做校验
IGNORED_FILES = (
    "tips-trace.txt",
    "tips-latest.txt",
    "scan-diag.txt",
    "units-full.txt",
    "radar-pos.txt",
    "tips-trace.log",
)

# 变体名（序号 / 时间戳）也用模式忽略，否则目录里几十个 trace 会淹掉报告
IGNORED_PATTERNS = (
    re.compile(r"^tips-trace(?:-\d+)?\.(?:txt|log)$"),
    re.compile(r"^[^.].*\.bak(?:-\d{8}-\d{6})?$"),
)


def is_ignored(name: str) -> bool:
    """文件名是否属于「已知但不校验」的调试/备份文件。"""
    if name in IGNORED_FILES:
        return True
    return any(p.match(name) for p in IGNORED_PATTERNS)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class Issue:
    """一条问题。line 为 1 基行号；文件级问题用 0。"""

    line: int
    severity: str  # "E" 错误 / "W" 警告
    message: str


@dataclass
class FileResult:
    name: str
    required: bool
    exists: bool = False
    size: int = 0
    encoding: str = ""
    data_lines: int = 0  # 有效数据行（不含头行/空行）
    header_lines: int = 0  # 头行（targets.txt 的 #acct/#map）
    blank_lines: int = 0
    legacy_lines: int = 0  # 兼容旧格式的行数（interacts.txt 5 字段）
    issues: List[Issue] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for i in self.issues if i.severity == "E")

    @property
    def warnings(self) -> int:
        return sum(1 for i in self.issues if i.severity == "W")

    @property
    def status_zh(self) -> str:
        if not self.exists:
            return "缺失（必需）" if self.required else "缺失（可选，跳过）"
        if self.errors:
            return "失败"
        if self.warnings:
            return "通过（有警告）"
        return "通过"


class Ctx:
    """校验上下文：收集结果，提供加问题的便捷方法。"""

    def __init__(self) -> None:
        self.results: List[FileResult] = []
        self.extra_files: List[str] = []

    # -- 记录 ---------------------------------------------------------------
    def error(self, res: FileResult, line: int, msg: str) -> None:
        res.issues.append(Issue(line, "E", msg))

    def warn(self, res: FileResult, line: int, msg: str) -> None:
        res.issues.append(Issue(line, "W", msg))

    def add(self, res: FileResult) -> None:
        self.results.append(res)

    @property
    def errors(self) -> int:
        return sum(r.errors for r in self.results)

    @property
    def warnings(self) -> int:
        return sum(r.warnings for r in self.results)


# ---------------------------------------------------------------------------
# 读文件：BOM / 编码 / 行尾一律容错
# ---------------------------------------------------------------------------

UTF8_BOM = b"\xef\xbb\xbf"
UTF16_LE_BOM = b"\xff\xfe"
UTF16_BE_BOM = b"\xfe\xff"


def read_state_file(path: Path) -> Tuple[str, str, Optional[str]]:
    """读文本，返回 (text, 编码标签, 问题标记)。

    问题标记：None=正常；"utf16"=用了 UTF-16（契约是 UTF-8）；
    "not-utf8"=按 GBK 兜底解码成功（非契约编码）；"binary"=无法解码。
    """
    data = path.read_bytes()
    if data[:3] == UTF8_BOM:
        return data[3:].decode("utf-8", "replace"), "utf-8 BOM", None
    if data[:2] in (UTF16_LE_BOM, UTF16_BE_BOM):
        try:
            return data.decode("utf-16"), "utf-16 BOM", "utf16"
        except UnicodeDecodeError:
            return data.decode("utf-16", "replace"), "utf-16 BOM", "utf16"
    try:
        return data.decode("utf-8"), "utf-8", None
    except UnicodeDecodeError:
        pass
    # 旧版本可能写出 GBK（PowerShell 5.1 的 Set-Content 默认编码）。
    # 读方必须容错，但契约要求 UTF-8，所以这里给一条警告而不是错误。
    try:
        return data.decode("gbk"), "gbk", "not-utf8"
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace"), "binary", "binary"


def iter_raw_lines(text: str) -> List[Tuple[int, str]]:
    """按通用换行拆行（LF / CRLF / CR），返回 (1 基行号, 原文)。"""
    return list(enumerate(text.splitlines(), 1))


def prepare(
    ctx: Ctx, name: str, required: bool, path: Path
) -> Tuple[Optional[FileResult], List[Tuple[int, str]]]:
    """登记文件 + 读入 + 统一编码检查。返回 (结果, 行列表)；文件缺失返回 (None, [])。"""
    res = FileResult(name=name, required=required)
    ctx.add(res)

    if not path.is_file():
        return None, []

    res.exists = True
    res.size = path.stat().st_size
    text, enc, problem = read_state_file(path)
    res.encoding = enc

    if problem == "utf16":
        ctx.warn(res, 0, "编码是 UTF-16，契约要求 UTF-8（读方能解，但建议改用 UTF-8）")
    elif problem == "not-utf8":
        ctx.warn(res, 0, "编码不是 UTF-8（已按 GBK 兜底解码），契约要求 UTF-8")
    elif problem == "binary":
        ctx.error(res, 0, "无法按 UTF-8/GBK 解码，文件可能已损坏")
        return res, []

    if b"\x00" in path.read_bytes():
        ctx.error(res, 0, "含 NUL 字节（\\x00），文件疑似被截断或编码错误")

    return res, iter_raw_lines(text)


def check_line_prefix(ctx: Ctx, res: FileResult, lineno: int, raw: str) -> bool:
    """行首空白一律非法；行尾空白容忍（读方 rstrip）。返回是否可继续校验。"""
    if raw != raw.lstrip():
        ctx.error(res, lineno, "行首含空白字符（契约不允许缩进）")
        return False
    return True


def check_meta_header(
    ctx: Ctx, res: FileResult, lineno: int, line: str, extra: Dict[str, "re.Pattern[str]"]
) -> bool:
    """校验一条 ``#key=value`` 元数据头行（契约 1.3）。

    ``extra`` 是该文件专属的键（如 targets 的 acct/map、heartbeat 的 ts/state），
    通用键 session/cycle/updated 对所有文件都可用。
    """
    m = RE_META_HEAD.match(line)
    if not m:
        ctx.error(res, lineno, "头行无法解析：期望 #key=value，实际 %r" % line[:80])
        return False
    key, value = m.group(1), m.group(2).strip()
    pattern = extra.get(key) or META_VALUE_RES.get(key)
    if pattern is None:
        allowed = sorted(set(extra) | set(META_VALUE_RES))
        ctx.error(
            res,
            lineno,
            "未知头行 #%s=（本文件允许：%s；新增头行必须先改 CONTRACT.md）"
            % (key, " / ".join("#" + a for a in allowed)),
        )
        return False
    if not pattern.match(value):
        ctx.error(res, lineno, "头行 #%s 的值 %r 格式不符" % (key, value))
        return False
    res.header_lines += 1
    return True


def parse_key_value(
    ctx: Ctx, res: FileResult, lines, allowed: Tuple[str, ...]
) -> Dict[str, Tuple[int, str]]:
    """解析 ``key=value`` 形式的状态文件（scan-progress / scan-done）。

    返回 {key: (行号, 值)}；重复键保留最后一个并给警告。
    """
    out: Dict[str, Tuple[int, str]] = {}
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()
        if "=" not in line:
            ctx.error(res, lineno, "应为 key=value，实际 %r" % line[:80])
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key not in allowed:
            ctx.error(
                res, lineno, "未知字段 %r（允许：%s）" % (key, " / ".join(sorted(allowed)))
            )
            continue
        if key in out:
            ctx.warn(res, lineno, "字段 %r 重复（首次在第 %d 行），读方只认最后一个" % (key, out[key][0]))
        out[key] = (lineno, value)
        res.data_lines += 1
    return out


# ---------------------------------------------------------------------------
# 各文件校验
# ---------------------------------------------------------------------------


def check_targets(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "targets.txt", True, path)
    if res is None:
        return

    seen_heads: Dict[str, int] = {}

    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        if line.startswith("#"):
            if not check_meta_header(ctx, res, lineno, line, META_EXTRA_TARGETS):
                continue
            key = RE_META_HEAD.match(line).group(1)  # type: ignore[union-attr]
            if key in seen_heads:
                ctx.warn(
                    res,
                    lineno,
                    "头行 #%s 重复出现（首次在第 %d 行），读方只认最后一个" % (key, seen_heads[key]),
                )
            seen_heads[key] = lineno
            continue

        m = RE_TGT_ROW.match(line)
        if not m:
            parts = line.split(",")
            if len(parts) != 4:
                ctx.error(
                    res,
                    lineno,
                    "字段数=%d，应为 4（id,x,y,z）；实际 %r" % (len(parts), line[:80]),
                )
            elif not re.fullmatch(ID, parts[0]):
                ctx.error(res, lineno, "第 1 字段 id=%r 不是十进制整数" % parts[0])
            else:
                bad = [p for p in parts[1:] if not re.fullmatch(NUM, p)]
                ctx.error(res, lineno, "坐标字段 %r 不是合法数值（禁用科学计数法/空值）" % (bad,))
            continue

        res.data_lines += 1

    # 头行缺失是允许的（大厅/加载中），但值得提示
    for key in ("acct", "map"):
        if key not in seen_heads:
            ctx.warn(
                res,
                0,
                "缺少头行 #%s=（mod 可能还没登录/进图；读方必须沿用上一次的 %s）"
                % (key, "playerId" if key == "acct" else "sceneId"),
            )


def check_interacts(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "interacts.txt", True, path)

    if res is None:
        return

    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        m_new = RE_INT_NEW.match(line)
        m_old = RE_INT_OLD.match(line)
        if m_new or m_old:
            kind = (m_new or m_old).group(1)
            dirw = (m_new or m_old).group(5).strip()
            if dirw not in DIRS and dirw != "?":
                hint = ""
                if dirw in ("前", "右前", "右", "右后", "后", "左后", "左", "左前"):
                    hint = "（这是 0.5.17 及更早的相对方向语义，0.5.18 起已改为绝对方位）"
                ctx.error(
                    res,
                    lineno,
                    "方向 %r 不是绝对方位（允许：%s 或 ?）%s"
                    % (dirw, "/".join(DIRS), hint),
                )
                continue
            res.data_lines += 1
            if m_old:
                res.legacy_lines += 1
            continue

        # 结构化诊断
        parts = line.split(",")
        if len(parts) not in (5, 6):
            ctx.error(
                res,
                lineno,
                "字段数=%d，应为 5（旧格式）或 6（新格式，末位 sId）：%r"
                % (len(parts), line[:80]),
            )
        elif parts[0] not in KINDS:
            ctx.error(
                res, lineno, "类型 %r 非法（允许 E=蛋 / S=采集 / H=攻击采集）" % parts[0]
            )
        elif len(parts) == 6 and not re.fullmatch(ID, parts[5].strip()):
            ctx.error(res, lineno, "第 6 字段 sId=%r 不是十进制整数" % parts[5])
        else:
            bad = [p for p in parts[1:4] if not re.fullmatch(NUM, p)]
            ctx.error(res, lineno, "数值字段 %r 非法：%r" % (bad, line[:80]))

    if res.data_lines and res.legacy_lines == res.data_lines:
        res.notes.append("全部 %d 行为旧格式 5 字段（mod ≤ 0.5.18）" % res.legacy_lines)
    elif res.legacy_lines:
        ctx.warn(
            res,
            0,
            "新旧格式混用：旧格式 %d 行 / 新格式 %d 行（允许滚动升级，建议尽快统一）"
            % (res.legacy_lines, res.data_lines - res.legacy_lines),
        )


def check_items(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "items.txt", False, path)
    if res is None:
        return

    seen: Dict[Tuple[str, str], int] = {}

    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        if line.startswith("#"):
            ctx.error(res, lineno, "items.txt 不允许头行（#acct/#map 只出现在 targets.txt）")
            continue

        m = RE_ITEM.match(line)
        if not m:
            parts = line.split(",")
            if len(parts) != 6:
                ctx.error(
                    res,
                    lineno,
                    "字段数=%d，应为 6（类型,sId,数量,最近距离,最近x,最近z）：%r"
                    % (len(parts), line[:80]),
                )
            elif parts[0] not in KINDS:
                ctx.error(
                    res, lineno, "类型 %r 非法（允许 E=蛋 / S=采集 / H=攻击采集）" % parts[0]
                )
            elif not re.fullmatch(ID, parts[1]):
                ctx.error(res, lineno, "第 2 字段 sId=%r 不是十进制整数" % parts[1])
            elif not re.fullmatch(ID, parts[2]):
                ctx.error(res, lineno, "第 3 字段 数量=%r 不是十进制整数" % parts[2])
            else:
                bad = [p for p in parts[3:] if not re.fullmatch(NUM, p)]
                ctx.error(res, lineno, "数值字段 %r 非法：%r" % (bad, line[:80]))
            continue

        kind, sid, count = m.group(1), m.group(2), m.group(3)
        res.data_lines += 1

        if int(count) == 0:
            ctx.warn(res, lineno, "数量为 0 的分组不应写出（读方按空组处理）")

        key = (kind, sid)
        if key in seen:
            ctx.warn(
                res,
                lineno,
                "「%s+sId=%s」重复出现（首次在第 %d 行），每组应只出现一次"
                % (KIND_LABEL[kind], sid, seen[key]),
            )
        else:
            seen[key] = lineno


def check_player(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "player.txt", False, path)
    if res is None:
        return

    # 契约 1.3：文件最前面允许 #session / #cycle / #updated，之后才是 2 行数据。
    content: List[Tuple[int, str]] = []
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        line = raw.rstrip()
        if not content and line.startswith("#"):
            check_meta_header(ctx, res, lineno, line, {})
            continue
        content.append((lineno, line))

    if not content:
        ctx.error(res, 0, "文件存在但没有内容（至少需要 x,z,y 与 fx,fz 两行）")
        return

    if len(content) > 2:
        ctx.error(res, 0, "非空行数=%d，应恰好 2 行（第 1 行 x,z,y；第 2 行 fx,fz）" % len(content))

    for idx, (lineno, line) in enumerate(content):
        if not check_line_prefix(ctx, res, lineno, line):
            continue
        if idx == 0:
            m = RE_PLAYER_L1.match(line)
            if not m:
                ctx.error(
                    res, lineno, "第 1 行应为 x,z,y 三个数值（注意顺序是 x,z,y，不是 x,y,z）"
                )
                continue
            res.data_lines += 1
        elif idx == 1:
            m = RE_PLAYER_L2.match(line)
            if not m:
                ctx.error(res, lineno, "第 2 行应为 fx,fz 两个数值")
                continue
            fx, fz = float(m.group(1)), float(m.group(2))
            norm = (fx * fx + fz * fz) ** 0.5
            if abs(norm - 1.0) > 0.05:
                ctx.warn(
                    res,
                    lineno,
                    "相机朝向 (%.4f,%.4f) 不是单位向量（模长 %.4f），写方应归一化" % (fx, fz, norm),
                )
            res.data_lines += 1
        else:
            ctx.error(res, lineno, "多余的第 %d 行（契约只允许 2 行）" % (idx + 1))

    if len(content) == 1:
        ctx.warn(res, 0, "只有 1 行，缺少第 2 行相机朝向 (fx,fz)")


def check_units(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "units.txt", False, path)
    if res is None:
        return

    seen: Dict[str, int] = {}

    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        if not RE_UNIT.match(line):
            ctx.error(res, lineno, "应为一个十进制 unit id，实际 %r" % line[:60])
            continue
        res.data_lines += 1
        if line in seen:
            ctx.warn(res, lineno, "unit id 重复（首次在第 %d 行）" % seen[line])
        else:
            seen[line] = lineno


def check_eggs(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "eggs.txt", False, path)
    if res is None:
        return

    seen: Dict[str, int] = {}
    in_header = True

    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        # 契约 1.3：文件最前面允许 #session / #cycle / #updated 头行。
        # 契约 1.8：额外允许 #snapshot=valid（有效快照标记）。
        if in_header and line.startswith("#"):
            check_meta_header(ctx, res, lineno, line, META_EXTRA_SNAPSHOT)
            continue
        in_header = False

        m = RE_EGG.match(line)
        if not m:
            parts = line.split(",")
            if len(parts) != 4:
                ctx.error(res, lineno, "字段数=%d，应为 4（id,x,y,z）" % len(parts))
            else:
                ctx.error(res, lineno, "无法解析：%r" % line[:80])
            continue
        res.data_lines += 1
        eid = m.group(1)
        if eid in seen:
            ctx.warn(res, lineno, "蛋 id 重复（首次在第 %d 行）" % seen[eid])
        else:
            seen[eid] = lineno


def check_radar(ctx: Ctx, path: Path) -> None:
    res, lines = prepare(ctx, "radar.txt", False, path)
    if res is None:
        return

    content = [(n, raw.rstrip()) for n, raw in lines if raw.strip() != ""]
    res.blank_lines = len(lines) - len(content)

    if not content:
        ctx.error(res, 0, "文件存在但为空（第 1 行必须是「我 (x,z) y=.. f=(fx,fz)」）")
        return

    first_no, first = content[0]

    # 停机态：mod 停止时写出的字面量，属正常状态而非格式错误
    if first.strip() == "stopped":
        res.notes.append("mod 已停止（radar.txt 内容为 stopped），无玩家坐标")
        ctx.warn(res, 0, "radar.txt=stopped：读方须显示「已停止」而不是解析失败")
        return

    if not check_line_prefix(ctx, res, first_no, first):
        return

    if not RE_RADAR_HEAD.match(first):
        ctx.error(
            res,
            first_no,
            "第 1 行必须是「我 (x,z) y=<y> f=(fx,fz)」机读格式，实际 %r" % first[:80],
        )
        return

    res.data_lines += 1
    res.header_lines = 1  # 复用「头行」计数表示机读行

    # 其余为纯展示行：不校验内容，只确保是可见文本
    for lineno, line in content[1:]:
        if "\x00" in line:
            ctx.error(res, lineno, "展示行含 NUL 字节")
            continue
        res.data_lines += 1

    if len(content) == 1:
        res.notes.append("只有机读首行，没有展示行")


# ---------------------------------------------------------------------------
# 契约 1.3 新增：heartbeat.txt / scan-*.txt
# ---------------------------------------------------------------------------

SCAN_PHASES = ("idle", "scanning", "settling", "collecting", "restoring", "done", "aborted")
BOOL_FIELDS = ("ok", "complete", "truncated", "aoi_applied", "restore_ok", "cycle_ok")


def _num_field(
    ctx: Ctx, res: FileResult, fields: Dict[str, Tuple[int, str]], key: str, required: bool = False
) -> Optional[float]:
    """校验数值字段并返回其值（缺失时按 required 决定报错/跳过）。"""
    if key not in fields:
        if required:
            ctx.error(res, 0, "缺少必需字段 %s=" % key)
        return None
    lineno, value = fields[key]
    if not re.fullmatch(NUM, value):
        ctx.error(res, lineno, "字段 %s=%r 不是合法数值" % (key, value))
        return None
    return float(value)


def check_heartbeat(ctx: Ctx, path: Path) -> None:
    """heartbeat.txt：mod 每 2 秒覆盖写，消费方用 now-ts<6s 判活。"""
    res, lines = prepare(ctx, "heartbeat.txt", False, path)
    if res is None:
        return

    seen: Dict[str, int] = {}
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()
        if not line.startswith("#"):
            ctx.error(res, lineno, "heartbeat.txt 只允许 #key=value 头行，实际 %r" % line[:80])
            continue
        if not check_meta_header(ctx, res, lineno, line, META_EXTRA_HEARTBEAT):
            continue
        key = RE_META_HEAD.match(line).group(1)  # type: ignore[union-attr]
        if key in seen:
            ctx.warn(res, lineno, "字段 #%s 重复（首次在第 %d 行）" % (key, seen[key]))
        seen[key] = lineno

    if "ts" not in seen:
        ctx.error(res, 0, "缺少 #ts=：判活依赖 ts，缺了读方无法计算 now-ts")
    if "session" not in seen:
        ctx.warn(res, 0, "缺少 #session=：读方无法与状态文件比对会话")
    if "cycle" not in seen:
        ctx.warn(res, 0, "缺少 #cycle=：读方无法与状态文件比对刷新周期")


def check_scan_progress(ctx: Ctx, path: Path) -> None:
    """scan-progress.txt：扫描阶段机（1.3 起带 scan_id 与 aoi）。"""
    res, lines = prepare(ctx, "scan-progress.txt", False, path)
    if res is None:
        return

    fields = parse_key_value(
        ctx,
        res,
        lines,
        (
            "phase",
            "elapsed",
            "eggs",
            "units",
            "scan_id",
            "cycle",
            "aoi",
            "aoi_orig",
            "acct",
            "map",
            "scan_once",
            "updated_at",
        ),
    )
    if "phase" not in fields:
        ctx.error(res, 0, "缺少必需字段 phase=（%s）" % "/".join(SCAN_PHASES))
    else:
        lineno, value = fields["phase"]
        if value not in SCAN_PHASES:
            ctx.error(res, lineno, "phase=%r 不在 %s" % (value, "/".join(SCAN_PHASES)))
    _num_field(ctx, res, fields, "elapsed")
    _num_field(ctx, res, fields, "eggs")
    _num_field(ctx, res, fields, "units")
    _num_field(ctx, res, fields, "aoi")
    _num_field(ctx, res, fields, "aoi_orig")
    _num_field(ctx, res, fields, "updated_at")
    if "scan_once" in fields:
        lineno, value = fields["scan_once"]
        if value not in ("0", "1"):
            ctx.error(res, lineno, "scan_once=%r 必须是 0 或 1" % value)
    if "scan_id" in fields:
        lineno, value = fields["scan_id"]
        if not RE_SCAN_ID.match(value):
            ctx.error(res, lineno, "scan_id=%r 应为 <unix>-<后缀>" % value)


def check_chests_like(ctx: Ctx, path: Path, name: str, cols: int) -> None:
    """`chests.txt` / `chests-opened.txt` / `scan-chests.txt` 的通用校验。

    三者都是「id,x,z[,spawner]」+ 元数据头行（2.0 起头行含 acct/map/cycle）。
    宝箱数据会驱动撤点，所以格式漂移必须报错而不是静默跳过。
    """
    res, lines = prepare(ctx, name, False, path)
    if res is None:
        return
    row_re = (
        re.compile(r"^(%s),(%s),(%s),(%s)$" % (ID, NUM, NUM, ID))
        if cols == 4
        else re.compile(r"^(%s),(%s),(%s)$" % (ID, NUM, NUM))
    )
    seen: Dict[str, int] = {}
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()
        if line.startswith("#"):
            extra = META_EXTRA_SCAN_CHESTS if name == "scan-chests.txt" else META_EXTRA_SNAPSHOT
            check_meta_header(ctx, res, lineno, line, extra)
            continue
        m = row_re.match(line)
        if not m:
            parts = line.split(",")
            ctx.error(res, lineno, "字段数=%d，应为 %d（%s）"
                      % (len(parts), cols, "id,x,z,spawner" if cols == 4 else "id,x,z"))
            continue
        res.data_lines += 1
        key = "%s,%s" % (m.group(2), m.group(3))
        if key in seen:
            ctx.warn(res, lineno, "同一坐标重复（首次见第 %d 行）" % seen[key])
        else:
            seen[key] = lineno


def check_chests(ctx: Ctx, path: Path) -> None:
    check_chests_like(ctx, path, "chests.txt", 3)


def check_chests_opened(ctx: Ctx, path: Path) -> None:
    check_chests_like(ctx, path, "chests-opened.txt", 3)


def check_scan_chests(ctx: Ctx, path: Path) -> None:
    check_chests_like(ctx, path, "scan-chests.txt", 4)


def check_snapshot(ctx: Ctx, path: Path) -> None:
    """snapshot.txt：采集快照有效性声明（1.8 新增，1.9 扩为三态）。

    头行走通用规则（`#session` / `#cycle` / `#updated`），正文两行：
        state=valid|partial|invalid
        reason=<空或短文本>
    """
    res, lines = prepare(ctx, "snapshot.txt", False, path)
    if res is None:
        return

    fields: Dict[str, Tuple[int, str]] = {}
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()
        if line.startswith("#"):
            check_meta_header(ctx, res, lineno, line, {})
            continue
        if "=" not in line:
            ctx.error(res, lineno, "正文应为 key=value，实际 %r" % line[:80])
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key not in ("state", "reason"):
            ctx.error(res, lineno, "未知字段 %r（允许：reason / state）" % key)
            continue
        if key in fields:
            ctx.warn(res, lineno, "字段 %r 重复（首次在第 %d 行）" % (key, fields[key][0]))
        fields[key] = (lineno, value)
        res.data_lines += 1

    if "state" not in fields:
        ctx.error(res, 0, "缺少必需字段 state=（valid / partial / invalid）")
    else:
        lineno, value = fields["state"]
        if value not in ("valid", "partial", "invalid"):
            ctx.error(res, lineno,
                      "state=%r 必须是 valid / partial / invalid（1.9 起三态）" % value)
        elif value == "valid":
            reason = fields.get("reason", (0, ""))[1]
            if reason:
                ctx.warn(res, fields["reason"][0], "state=valid 时 reason 应为空")


def check_scan_done(ctx: Ctx, path: Path) -> None:
    """scan-done.txt：扫描完成标记（1.3 起带完整性与参数恢复语义）。"""
    res, lines = prepare(ctx, "scan-done.txt", False, path)
    if res is None:
        return

    fields = parse_key_value(
        ctx,
        res,
        lines,
        (
            "finished_at",
            "eggs",
            "elapsed",
            "ok",
            "units",
            "acct",
            "map",
            "scan_id",
            "complete",
            "truncated",
            "aoi_applied",
            "restore_ok",
            "cycle",
            "cycle_ok",
            "error",
        ),
    )
    if "ok" not in fields:
        ctx.error(res, 0, "缺少必需字段 ok=（0 失败 / 1 成功）")
    # 1.3 起写方必须写这几个；旧文件没有时只警告（读方会按「旧版」拒绝提交）。
    for key in ("complete", "truncated", "aoi_applied", "restore_ok", "cycle_ok"):
        if key not in fields:
            ctx.warn(res, 0, "缺少 %s=（写方应写；读方按旧版处理，会拒绝整表替换）" % key)
    for key in BOOL_FIELDS:
        if key not in fields:
            continue
        lineno, value = fields[key]
        if value not in ("0", "1"):
            ctx.error(res, lineno, "%s=%r 必须是 0 或 1" % (key, value))
    _num_field(ctx, res, fields, "finished_at")
    _num_field(ctx, res, fields, "eggs")
    _num_field(ctx, res, fields, "elapsed")
    _num_field(ctx, res, fields, "units")
    if "scan_id" in fields:
        lineno, value = fields["scan_id"]
        if not RE_SCAN_ID.match(value):
            ctx.error(res, lineno, "scan_id=%r 应为 <unix>-<后缀>" % value)


def check_scan_eggs(ctx: Ctx, path: Path) -> None:
    """scan-eggs.txt：扫描结果，首行 #scan_id=，其后每行 id,x,y,z。"""
    res, lines = prepare(ctx, "scan-eggs.txt", False, path)
    if res is None:
        return

    have_id = False
    for lineno, raw in lines:
        if raw.strip() == "":
            res.blank_lines += 1
            continue
        if not check_line_prefix(ctx, res, lineno, raw):
            continue
        line = raw.rstrip()

        if line.startswith("#"):
            m = RE_META_HEAD.match(line)
            if m and m.group(1) == "scan_id":
                lineno2 = lineno
                if not check_meta_header(ctx, res, lineno2, line, META_EXTRA_SCAN_EGGS):
                    continue
                have_id = True
            else:
                ctx.error(res, lineno, "scan-eggs.txt 只允许 #scan_id= 头行，实际 %r" % line[:80])
            continue

        m = RE_EGG.match(line)
        if not m:
            parts = line.split(",")
            if len(parts) != 4:
                ctx.error(res, lineno, "字段数=%d，应为 4（id,x,y,z）" % len(parts))
            else:
                ctx.error(res, lineno, "无法解析：%r" % line[:80])
            continue
        res.data_lines += 1

    if not have_id:
        ctx.warn(res, 0, "缺少 #scan_id=：GUI 无法确认结果文件属于本次扫描")


def _json_pairs_hook(dups: List[str]):
    """检测重复键（JSON 语义上后值覆盖前值，属漂移）。"""

    def hook(pairs):
        out: Dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                dups.append(k)
            out[k] = v
        return out

    return hook


def _load_json(ctx: Ctx, res: FileResult, path: Path) -> Optional[Any]:
    text, enc, problem = read_state_file(path)
    res.encoding = enc
    if problem == "binary":
        ctx.error(res, 0, "无法解码 JSON（文件可能已损坏）")
        return None
    dups: List[str] = []
    try:
        obj = json.loads(text, object_pairs_hook=_json_pairs_hook(dups))
    except json.JSONDecodeError as exc:
        ctx.error(res, 0, "JSON 解析失败：第 %d 行第 %d 列：%s" % (exc.lineno, exc.colno, exc.msg))
        return None
    for key in dups:
        ctx.error(res, 0, "JSON 键重复：%r（后值会覆盖前值）" % key)
    res.data_lines += len(obj) if isinstance(obj, dict) else 0
    return obj


def _is_number(value: Any) -> bool:
    """真正的数值：排除 bool（Python 里 True 是 int 的子类）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_history(ctx: Ctx, path: Path) -> None:
    """known.json / eggs.json：三段式键 + 五个必需字段。"""
    name = path.name
    res, _ = prepare(ctx, name, False, path)
    if res is None:
        return

    obj = _load_json(ctx, res, path)
    if obj is None:
        return
    if not isinstance(obj, dict):
        ctx.error(res, 0, "顶层必须是 object（形如 {\"playerId|mapId|unitId\": {...}}）")
        return

    for key, value in obj.items():
        if not RE_HIST_KEY.match(key):
            ctx.error(
                res,
                0,
                "键 %r 不是三段式 playerId|mapId|unitId（每段必须是十进制整数）" % key,
            )
            continue
        if not isinstance(value, dict):
            ctx.error(res, 0, "键 %r 的值必须是 object，实际 %s" % (key, type(value).__name__))
            continue

        missing = [f for f in HIST_REQUIRED if f not in value]
        if missing:
            ctx.error(res, 0, "键 %r 缺少字段 %s（必需 %s）" % (key, ",".join(missing), "/".join(HIST_REQUIRED)))
            continue

        extra = [k for k in value.keys() if k not in HIST_FIELDS]
        if extra:
            ctx.warn(res, 0, "键 %r 含契约外字段 %s（读方应忽略）" % (key, ",".join(extra)))

        for field_name in ("x", "y", "z", "minD"):
            if not _is_number(value[field_name]):
                ctx.error(
                    res,
                    0,
                    "键 %r 的 %s 必须是数值，实际 %r" % (key, field_name, value[field_name]),
                )
        mind = value.get("minD")
        if _is_number(mind) and mind < 0:
            ctx.warn(res, 0, "键 %r 的 minD=%.3f 为负（距离不能为负）" % (key, mind))
        if "dwell" in value:
            dwell = value.get("dwell")
            if not _is_number(dwell):
                ctx.error(res, 0, "键 %r 的 dwell 必须是数值，实际 %r" % (key, dwell))
            elif dwell < 0:
                ctx.warn(res, 0, "键 %r 的 dwell=%.3f 为负（停留秒数不能为负）" % (key, dwell))

        seen = value.get("seen")
        if not isinstance(seen, str):
            ctx.error(res, 0, "键 %r 的 seen 必须是字符串，实际 %r" % (key, seen))
        elif seen == "":
            ctx.warn(res, 0, "键 %r 的 seen 为空（刚初始化尚未观测，读方须容错）" % key)
        elif not RE_SEEN.match(seen):
            ctx.warn(
                res,
                0,
                "键 %r 的 seen=%r 不是 yyyy-MM-dd HH:mm:ss（读方解析失败时不得退出）" % (key, seen),
            )


def check_map_labels(ctx: Ctx, path: Path) -> None:
    res, _ = prepare(ctx, "map-labels.json", False, path)
    if res is None:
        return

    obj = _load_json(ctx, res, path)
    if obj is None:
        return
    if not isinstance(obj, dict):
        ctx.error(res, 0, '顶层必须是 object（形如 {"100": "A"}）')
        return

    for key, value in obj.items():
        if not RE_MAP_KEY.match(key):
            ctx.error(res, 0, "键 %r 不是十进制场景 id（必须是字符串）" % key)
            continue
        if not isinstance(value, str):
            ctx.error(res, 0, "键 %r 的值必须是字符串显示名，实际 %r" % (key, value))
            continue
        if not value.strip():
            ctx.warn(res, 0, "键 %r 的值为空（读方按 ? 显示）" % key)
        elif len(value) > 16:
            ctx.warn(
                res,
                0,
                "键 %r 的值 %r 超过 16 个字符（读方可能截断）" % (key, value),
            )
        elif any(ord(ch) < 32 for ch in value):
            ctx.warn(res, 0, "键 %r 的值含控制字符（读方按 ? 显示）" % key)


# 文件名 -> 校验函数
CHECKERS = {
    "targets.txt": check_targets,
    "interacts.txt": check_interacts,
    "player.txt": check_player,
    "items.txt": check_items,
    "units.txt": check_units,
    "eggs.txt": check_eggs,
    "radar.txt": check_radar,
    "known.json": check_history,
    "eggs.json": check_history,
    "map-labels.json": check_map_labels,
    "heartbeat.txt": check_heartbeat,
    "chests.txt": check_chests,
    "chests-opened.txt": check_chests_opened,
    "scan-chests.txt": check_scan_chests,
    "snapshot.txt": check_snapshot,
    "scan-progress.txt": check_scan_progress,
    "scan-done.txt": check_scan_done,
    "scan-eggs.txt": check_scan_eggs,
}


# ---------------------------------------------------------------------------
# 报告输出
# ---------------------------------------------------------------------------


def _status_ascii(res: FileResult) -> str:
    if not res.exists:
        return "MISSING-REQ" if res.required else "MISSING"
    if res.errors:
        return "FAIL"
    if res.warnings:
        return "WARN"
    return "OK"


def build_summary(ctx: Ctx) -> Dict[str, Any]:
    files = []
    for r in ctx.results:
        files.append(
            {
                "name": r.name,
                "required": r.required,
                "exists": r.exists,
                "size": r.size,
                "encoding": r.encoding,
                "dataLines": r.data_lines,
                "headerLines": r.header_lines,
                "blankLines": r.blank_lines,
                "legacyLines": r.legacy_lines,
                "badLines": len({i.line for i in r.issues if i.severity == "E" and i.line > 0}),
                "errors": r.errors,
                "warnings": r.warnings,
                "status": _status_ascii(r),
                "notes": r.notes,
                "issues": [
                    {"line": i.line, "severity": i.severity, "message": i.message}
                    for i in r.issues
                ],
            }
        )
    return {
        "contractVersion": CONTRACT_VERSION,
        "checkedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ok": ctx.errors == 0,
        "summary": {
            "files": len(ctx.results),
            "requiredFiles": sum(1 for r in ctx.results if r.required),
            "dataLines": sum(r.data_lines for r in ctx.results),
            "errors": ctx.errors,
            "warnings": ctx.warnings,
        },
        "files": files,
        "ignoredFiles": ctx.extra_files,
    }


def print_report(ctx: Ctx, state_dir: Path, max_issues: int, quiet: bool) -> None:
    out: List[str] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    out.append("kibo state 契约校验   contract v%s" % CONTRACT_VERSION)
    out.append("state 目录 : %s" % state_dir)
    out.append("检查时间   : %s" % now)
    out.append("")

    if not quiet:
        out.append("file               role  lines  head  blank  legacy  bad  err  warn  status")
        out.append("-----------------  ----  -----  ----  -----  ------  ---  ---  ----  ----------------")
        for r in ctx.results:
            bad_lines = len({i.line for i in r.issues if i.severity == "E" and i.line > 0})
            out.append(
                "%-17s  %-4s  %5d  %4d  %5d  %6d  %3d  %3d  %4d  %s"
                % (
                    r.name,
                    "REQ" if r.required else "OPT",
                    r.data_lines,
                    r.header_lines,
                    r.blank_lines,
                    r.legacy_lines,
                    bad_lines,
                    r.errors,
                    r.warnings,
                    _status_ascii(r),
                )
            )
        out.append("")
        out.append("图例: REQ=必需  OPT=可选  lines=合法数据行  head=头行(机读行)")
        out.append("      legacy=旧格式行  bad=非法行数  err/warn=错误/警告条数")
        out.append("      OK=通过  WARN=有警告  FAIL=有错误  MISSING=缺失  MISSING-REQ=必需文件缺失")
        out.append("")

    # 问题明细（quiet 模式下只打错误）
    detail: List[str] = []
    for r in ctx.results:
        shown = [i for i in r.issues if not (quiet and i.severity == "W")]
        if not shown:
            continue
        detail.append("[%s] %s" % ("必需" if r.required else "可选", r.name))
        hidden = 0
        for idx, issue in enumerate(shown):
            if idx >= max_issues:
                hidden = len(shown) - max_issues
                break
            where = "第 %d 行" % issue.line if issue.line else "文件级"
            detail.append(
                "  %-9s [%s] %s"
                % (where, "错误" if issue.severity == "E" else "警告", issue.message)
            )
        if hidden:
            detail.append("  ... 另有 %d 条问题未显示（--max-issues 调整上限）" % hidden)

    if detail:
        out.append("问题明细")
        out.append("--------")
        out.extend(detail)
        out.append("")

    notes: List[str] = []
    for r in ctx.results:
        for note in r.notes:
            notes.append("%s: %s" % (r.name, note))
    if notes:
        out.append("说明")
        out.append("----")
        out.extend("  " + n for n in notes)
        out.append("")

    if ctx.extra_files:
        out.append("未纳入契约的文件（已忽略）: %s" % ", ".join(ctx.extra_files))
        out.append("")

    required_missing = [r.name for r in ctx.results if r.required and not r.exists]
    out.append(
        "汇总: %d 个文件受检（必需 %d 个）｜数据行 %d｜错误 %d｜警告 %d"
        % (
            len(ctx.results),
            sum(1 for r in ctx.results if r.required),
            sum(r.data_lines for r in ctx.results if r.exists),
            ctx.errors,
            ctx.warnings,
        )
    )
    if required_missing:
        out.append("必需文件缺失: %s" % ", ".join(required_missing))
    if ctx.errors:
        out.append("结果: 不通过 (exit 1)  —— 修数据或改契约，二者必须一致")
    else:
        out.append("结果: 通过 (exit 0)")

    sys.stdout.write("\n".join(out) + "\n")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def _configure_output(pref: str) -> None:
    """确定输出编码，避免中文乱码 / UnicodeEncodeError。

    Windows 上 Python 默认按控制台 ANSI 代码页（如 gbk）编码 stdout，而
    PowerShell / Windows Terminal / 重定向场景通常按 UTF-8 解码，两边不一致
    就会显示乱码。因此：非 UTF-8 流一律改用 UTF-8；需要老式 conhost 时用
    --encoding gbk 显式指定，--encoding native 则完全不动。
    """
    if pref == "native":
        return
    if pref == "auto":
        # 用户显式设过相关环境变量时尊重用户的设定
        if os.environ.get("PYTHONIOENCODING") or os.environ.get("PYTHONUTF8"):
            return
        current = (sys.stdout.encoding or "").lower().replace("-", "").replace("_", "")
        if current in ("utf8", "utf8sig"):
            return
        target = "utf-8"
    else:
        target = pref

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding=target, errors="replace")
        except Exception:
            pass


def _early_encoding(argv: List[str]) -> str:
    """在 argparse 之前先看 --encoding。

    `--help` 是 argparse 在 parse_args 内部打印的，如果等到 parse_args 之后
    再配置输出编码，帮助文本就会按老代码页输出成乱码。
    """
    pref = "auto"
    for i, token in enumerate(argv):
        if token == "--encoding" and i + 1 < len(argv):
            pref = argv[i + 1]
        elif token.startswith("--encoding="):
            pref = token.split("=", 1)[1]
    return pref if pref in ("auto", "utf-8", "gbk", "native") else "auto"


def main(argv: Optional[List[str]] = None) -> int:
    args_in = list(sys.argv[1:] if argv is None else argv)
    _configure_output(_early_encoding(args_in))

    parser = argparse.ArgumentParser(
        prog="check_state.py",
        description="kibo 状态文件契约校验（只读，契约见 docs/CONTRACT.md）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python tools\\check_state.py\n"
            "  python tools\\check_state.py --quiet\n"
            "  python tools\\check_state.py --json | Out-File -Encoding utf8 report.json\n"
            "  python tools\\check_state.py --state \"D:\\AzurLuaModLoader\\state\\kibo.hudrange\"\n"
        ),
    )
    parser.add_argument(
        "--state",
        default=os.environ.get(ENV_STATE, DEFAULT_STATE),
        help="状态目录（默认 %s，可用环境变量 %s 覆盖）" % (DEFAULT_STATE, ENV_STATE),
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON 报告")
    parser.add_argument("--quiet", action="store_true", help="只输出错误与汇总")
    parser.add_argument(
        "--max-issues", type=int, default=20, metavar="N", help="每个文件最多显示 N 条问题（默认 20）"
    )
    parser.add_argument(
        "--encoding",
        default="auto",
        choices=("auto", "utf-8", "gbk", "native"),
        help="输出编码：auto=非 UTF-8 流改用 UTF-8（默认）；gbk=老式 conhost；native=不改",
    )
    parser.add_argument("--version", action="version", version="check_state.py contract v" + CONTRACT_VERSION)
    args = parser.parse_args(args_in)

    _configure_output(args.encoding)

    state_dir = Path(args.state)
    ctx = Ctx()

    if not state_dir.is_dir():
        msg = "状态目录不存在: %s" % state_dir
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False, indent=2))
        else:
            sys.stdout.write("kibo state 契约校验   contract v%s\n" % CONTRACT_VERSION)
            sys.stdout.write("错误: %s\n" % msg)
            sys.stdout.write("提示: 先用 --state 指定正确目录，或确认 mod 至少运行过一次\n")
            sys.stdout.write("结果: 不通过 (exit 1)\n")
        return 1

    for name, required in CONTRACT_FILES:
        CHECKERS[name](ctx, state_dir / name)

    known = {name for name, _ in CONTRACT_FILES}
    try:
        actual = sorted(
            p.name
            for p in state_dir.iterdir()
            if p.is_file() and p.name not in known and not is_ignored(p.name)
        )
    except OSError:
        actual = []
    ctx.extra_files = actual

    if args.json:
        print(json.dumps(build_summary(ctx), ensure_ascii=False, indent=2))
    else:
        print_report(ctx, state_dir, max(1, args.max_issues), args.quiet)

    return 1 if ctx.errors else 0


if __name__ == "__main__":
    sys.exit(main())
