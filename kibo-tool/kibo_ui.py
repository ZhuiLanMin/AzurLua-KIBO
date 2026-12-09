# -*- coding: utf-8 -*-
"""Kibo floating UI redesign prototype.

This file is a presentation-layer alternative. It reuses the existing
kibo_tool.py data readers, configuration, persistence helpers and scan protocol.
It does not modify Lua, state files' schemas, or the original kibo_tool.py.
"""
from __future__ import annotations

import math
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog

import kibo_tool as core


C = {
    "bg": "#0b1018",
    "panel": "#111a26",
    "panel2": "#162231",
    "field": "#0e1722",
    "line": "#24364a",
    "text": "#e8eef5",
    "muted": "#91a2b6",
    "dim": "#62748a",
    "gold": "#f0c76a",
    "gold_soft": "#5a4825",
    "green": "#7fd6ad",
    "green_soft": "#1a3a32",
    "blue": "#83baff",
    "blue_soft": "#1c334d",
    "red": "#ef8585",
    "red_soft": "#46282e",
    "purple": "#b98cff",
    "purple_soft": "#2e2247",
    "white": "#ffffff",
}

FONT = ("Microsoft YaHei UI", 9)
FONT_SMALL = ("Microsoft YaHei UI", 8)
FONT_BOLD = ("Microsoft YaHei UI", 9, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 11, "bold")
FONT_STAT = ("Microsoft YaHei UI", 15, "bold")
FONT_TINY = ("Microsoft YaHei UI", 7)

# 圆角半径
RADIUS = 8
RADIUS_SM = 6

# 整体尺度：默认窗口 374x860（加了宝箱面板，去掉追踪筛选后收紧）
WIN_W, WIN_H = 374, 872
MIN_W, MIN_H = 306, 430


def _fill_round(img, w, h, r, color, ox=0, oy=0):
    """在 img 上把 (ox,oy,w,h) 范围内的圆角矩形填成 color。逐行 put，够快。"""
    if w <= 0 or h <= 0:
        return
    r = max(0, min(r, w // 2, h // 2))
    for y in range(h):
        if y < r:
            dy = r - y
            dx = int(round(r - math.sqrt(max(0.0, r * r - dy * dy))))
        elif y >= h - r:
            dy = y - (h - r - 1)
            dx = int(round(r - math.sqrt(max(0.0, r * r - dy * dy))))
        else:
            dx = 0
        x0 = ox + dx
        x1 = ox + w - dx
        if x1 > x0:
            img.put(color, to=(x0, oy + y, x1, oy + y + 1))


def rounded_image(w, h, r, fill, outline=None, bg=None):
    """生成圆角矩形背景图（纯 tkinter PhotoImage，不依赖 PIL）。"""
    w, h = max(2, int(w)), max(2, int(h))
    img = tk.PhotoImage(width=w, height=h)
    base = bg or fill
    img.put(base, to=(0, 0, w, h))
    if outline:
        _fill_round(img, w, h, r, outline)
        _fill_round(img, w - 2, h - 2, max(1, r - 1), fill, 1, 1)
    else:
        _fill_round(img, w, h, r, fill)
    return img


class RoundPill(tk.Canvas):
    """圆角胶囊标签（数量 / 状态用的那小块底色）。

    tk.Label 的 padx/pady 只能做矩形，而且默认 pady 会让高度顶满行高，
    看起来像被上下边界夹住。这里自己画：圆角底 + 居中文字 + 更小的垂直留白。
    """

    def __init__(self, parent, text, fg, bg, font, *, padx=9, pady=1, radius=9):
        try:
            parent_bg = parent.cget("bg")
        except Exception:
            parent_bg = C["panel"]
        self._font = font
        self._fg = fg
        self._bg = bg
        self._text = text
        self._padx, self._pady, self._rad = padx, pady, radius
        self._parent_bg = parent_bg
        w, h = self._measure(text)
        super().__init__(parent, width=w, height=h, bg=parent_bg,
                         bd=0, highlightthickness=0)
        self._draw()

    def _measure(self, text):
        try:
            f = tkfont.Font(font=self._font)
            tw, th = f.measure(text), f.metrics("linespace")
        except Exception:
            tw, th = len(text) * 8, 14
        self._cw, self._ch = tw + self._padx * 2, th + self._pady * 2
        return self._cw, self._ch

    def _draw(self):
        self.delete("all")
        img = rounded_image(self._cw, self._ch, self._rad, self._bg, None, self._parent_bg)
        self.create_image(0, 0, image=img, anchor="nw")
        self._img = img
        self.create_text(self._cw / 2, self._ch / 2, text=self._text,
                         fill=self._fg, font=self._font)

    def config_text(self, text):
        if text == self._text and self.winfo_reqwidth() > 1:
            return
        self._text = text
        w, h = self._measure(text)
        self.configure(width=w, height=h)
        self._draw()

    def set_style(self, fg=None, bg=None):
        if fg:
            self._fg = fg
        if bg:
            self._bg = bg
        self._draw()


class RoundButton(tk.Canvas):
    """圆角按钮（自绘）。tk.Button 只能是直角。"""

    def __init__(self, parent, text, command, *, fill, fg, font,
                 radius=RADIUS_SM, padx=12, pady=5, active=None):
        self._font = font
        self._text = text
        self._fg = fg
        self._fill = fill
        self._cmd = command
        self._active = active or fill
        # 先按文字长度估一个尺寸，draw 之后再修正
        tmp = tk.font.Font(font=font) if hasattr(tk, "font") else None
        try:
            tw = tmp.measure(text) if tmp else len(text) * 9
            th = tmp.metrics("linespace") if tmp else 14
        except Exception:
            tw, th = len(text) * 9, 14
        w = tw + padx * 2
        h = th + pady * 2
        super().__init__(parent, width=w, height=h, bg=C["bg"],
                         bd=0, highlightthickness=0, cursor="hand2")
        self._cw, self._ch, self._cr = w, h, radius
        self._hover = False
        self._enabled = True
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def _on_click(self, _e):
        if self._enabled:
            self._cmd()

    def set_enabled(self, on):
        self._enabled = bool(on)
        try:
            self.configure(cursor="hand2" if on else "arrow")
        except Exception:
            pass
        self._draw()

    def _draw(self):
        self.delete("all")
        if not self._enabled:
            fill, fg = C["panel2"], C["dim"]
        else:
            fill = self._active if self._hover else self._fill
            fg = self._fg
        img = rounded_image(self._cw, self._ch, self._cr, fill, None, C["bg"])
        self.create_image(0, 0, image=img, anchor="nw")
        self._img_ref = img
        self.create_text(self._cw / 2, self._ch / 2, text=self._text,
                         fill=fg, font=self._font)

    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._draw()

    def config_text(self, text):
        self._text = text
        self._draw()


class AlphaSlider(tk.Canvas):
    """自绘透明度滑块。

    tk.Scale 的滑块在 Windows 上是系统绘制的浅色块，放在深色面板上非常突兀，
    而且它完全依赖 bg/troughcolor 的对比，配置不当会整块看不见。
    这里用 Canvas 自己画：深色轨道 + 绿色已选段 + 绿色圆钮，尺寸固定不会挤掉。
    """

    W, H = 96, 16
    PAD = 6
    LO, HI = 0.5, 1.0

    def __init__(self, parent, value, command, parent_bg=None):
        bgc = parent_bg or C["bg"]
        super().__init__(parent, width=self.W, height=self.H, bg=bgc,
                         bd=0, highlightthickness=0, cursor="hand2")
        self.command = command
        self.value = float(value)
        self._parent_bg = bgc
        self.bind("<Button-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)
        self._draw()

    def _x_of(self, v):
        span = self.W - self.PAD * 2
        ratio = (v - self.LO) / (self.HI - self.LO)
        return self.PAD + span * max(0.0, min(1.0, ratio))

    def _draw(self):
        self.delete("all")
        cy = self.H // 2
        x = self._x_of(self.value)
        self.create_line(self.PAD, cy, self.W - self.PAD, cy,
                         fill=C["panel2"], width=3, capstyle="round")
        if x > self.PAD:
            self.create_line(self.PAD, cy, x, cy,
                             fill=C["green"], width=3, capstyle="round")
        self.create_oval(x - 4, cy - 4, x + 4, cy + 4,
                         fill=C["green"], outline=self._parent_bg)

    def _on_drag(self, event):
        span = self.W - self.PAD * 2
        ratio = (event.x - self.PAD) / float(span)
        ratio = max(0.0, min(1.0, ratio))
        self.value = self.LO + ratio * (self.HI - self.LO)
        self._draw()
        self.command(self.value)

    def set(self, value):
        self.value = float(value)
        self._draw()


class KiboRedesign:
    """A compact, resizable, always-on-top daily cleanup assistant window."""

    SCAN_CONFIRM_TEXT = (
        "扫描建库会重新采集当前账号、当前地图的蛋列表，并顺带记录全图的紫色宝箱点位。\n\n"
        "建议先进入需要清理的地图/区域再开始。扫描期间请避免切换账号或地图。\n"
        "扫描完成后会校验 Mod 返回状态；失败或空结果不会自动覆盖已有蛋库。\n"
        "紫色宝箱点位是累积的：多次扫描只增不减，因此单次没扫到的远处宝箱不会丢。"
    )
    PHASE_LABEL = {
        "scanning": "扫描中",
        "settling": "等待场景加载",
        "collecting": "采集蛋与宝箱坐标",
        "restoring": "恢复游戏参数",
        "done": "完成",
        "aborted": "已中断",
    }

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Kibo 1.0.4 · Daily Cleanup")
        self.root.overrideredirect(True)
        self.root.configure(bg=C["bg"])
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", core.DEFAULT_ALPHA)
        self.root.geometry("%dx%d+24+60" % (WIN_W, WIN_H))
        self.root.minsize(MIN_W, MIN_H)
        self.last_expanded_geometry = (WIN_W, WIN_H)

        self.map_labels = core.load_map_labels()
        # ttk 主题只切一次：重复 theme_use 会重置自定义 style（表格会回白底）
        try:
            ttk.Style(self.root).theme_use("clam")
        except Exception:
            pass
        self.acct_labels: dict[str, str] = {}
        self.cfg = core.load_config()
        self.show_eggs_var = tk.BooleanVar(value=True)
        self.top_var = tk.BooleanVar(value=True)
        self.alpha_var = tk.DoubleVar(value=core.DEFAULT_ALPHA)
        self.collapsed = False
        self.drag_origin = None
        self.resize_origin = None

        # Keep the original project's data lifecycle and write throttles.
        self.known = core.load_known()
        # known.json 坏了不能静默当空库，启动时先留一条可见的提示。
        self._known_load_error = getattr(core, 'KNOWN_LOAD_ERROR', '')
        # 目标从 targets 消失的起始时刻（key → ts），只放内存，不写盘
        self._gone_since = {}
        self.known_dirty = False
        self.known_saved_at = 0.0
        self._known_ctx = None
        self._known_last_tick = 0.0
        self.egg_dirty = False
        self.egg_saved_at = 0.0
        self._egg_data = None
        self._egg_sync_at = 0.0
        self._egg_prune_note = ""
        # 跨周期清理 known 的留底标记与最近一次清理条数
        self._known_stale_bak = None
        self.known_stale_n = 0
        self._egg_stale_bak = None
        self.egg_stale_n = 0
        # 宝箱「20 米内连续几轮都看不到」的计数（键是 "x,z"）
        self._chest_gone = {}
        # 最近一次「为什么不判已消失」（诊断用）
        self._chest_gone_why = ""

        # Keep the existing scan_once INI trigger and scan status files.
        self.scanning = False
        self.scan_after = None
        self.scan_click_ts = 0.0
        self.scan_base_done_ts = 0.0
        self.dialog_ref = None
        # 本次扫描的 scan_id（从点击后新写出的 scan-progress.txt 记住），
        # None = 还没读到 / 旧版 mod 不写 scan_id，退回 finished_at + ok 判断
        self.scan_id = None
        self.scan_progress_sig = ""

        self._build_shell()
        # footer 必须先 pack（side=bottom），否则 body 的 expand 会把它挤出窗口
        self._build_footer()
        self._build_content()
        self._bind_window_drag()
        self.root.bind("<Destroy>", self._on_destroy)
        # 无边框窗口没有系统 ×，但保留协议回调，让 Alt+F4 等路径也走同一套收尾
        try:
            self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        except Exception:
            pass
        # scan_once 是「一次性触发位」。如果上一次的 1 没被消费（GUI 没开、
        # 切号时 mod 重载），下次进游戏会莫名其妙自动开扫。这里启动就把它清掉。
        # 配置文件不存在时直接跳过：那是正常状态（新用户没改过 mod 配置），
        # 以前会在启动时白等一次失败再吞掉异常。
        _ready, _code, _why = core.ini_ready()
        if _ready:
            try:
                core.set_ini_value("scan_once", 0, retries=3)
            except Exception:
                pass
        self.root.after(250, self.refresh)
        # 诊断钩子：KIBO_AUTO_SCAN=<秒> 时，启动 N 秒后自动走一次「扫描建库」按钮的
        # 同一段逻辑（_begin_scan）。用来在真实 exe 进程里复现按钮路径的问题，
        # 正常双击启动不会触发（环境变量不设就不生效）。
        _auto = os.environ.get("KIBO_AUTO_SCAN", "").strip()
        if _auto:
            try:
                _delay = int(float(_auto) * 1000)
                self.root.after(_delay, self._auto_scan_probe)
            except Exception:
                pass

    def _auto_scan_probe(self):
        try:
            self._begin_scan()
        except Exception as exc:
            try:
                with open(os.path.join(core.STATE or ".", "gui-ini.log"),
                          "a", encoding="utf-8") as f:
                    f.write("%s auto_scan EXCEPTION %s: %s\n"
                            % (time.strftime("%Y-%m-%d %H:%M:%S"),
                               type(exc).__name__, exc))
            except Exception:
                pass

    # ----------------------------- visual helpers -------------------------
    def _label(self, parent, text="", *, fg=None, bg=None, font=FONT, **kwargs):
        return tk.Label(parent, text=text, fg=fg or C["text"],
                        bg=bg or C["panel"], font=font, **kwargs)

    def _card(self, parent, *, padx=12, pady=10):
        """圆角卡片：外层 Frame 撑尺寸，底层贴圆角图，内容 Frame 内缩后盖在上面。"""
        outer = tk.Frame(parent, bg=C["bg"])
        outer.pack(fill="x", padx=8, pady=3)
        inner = tk.Frame(outer, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=RADIUS + 1, pady=RADIUS - 3)
        bgimg = tk.Label(outer, bd=0, bg=C["bg"], highlightthickness=0)
        bgimg.place(x=0, y=0, relwidth=1, relheight=1)
        bgimg.lower()

        state = {"w": 0, "h": 0}

        def repaint(_e=None):
            w, h = outer.winfo_width(), outer.winfo_height()
            if w < 8 or h < 8 or (w == state["w"] and h == state["h"]):
                return
            state["w"], state["h"] = w, h
            img = rounded_image(w, h, RADIUS, C["panel"], C["line"], C["bg"])
            bgimg.configure(image=img)
            bgimg.image = img

        outer.bind("<Configure>", repaint)
        return outer, inner

    def _pill(self, parent, text, color, bg, *, font=FONT_SMALL):
        return RoundPill(parent, text, color, bg, font)

    def _build_shell(self):
        self.shell = tk.Frame(self.root, bg=C["bg"])
        self.shell.pack(fill="both", expand=True)

        self.header = tk.Frame(self.shell, bg=C["bg"], height=42)
        self.header.pack(fill="x", padx=10, pady=(8, 2))
        self.header.pack_propagate(False)

        brand = tk.Frame(self.header, bg=C["bg"])
        brand.pack(side="left", fill="y")
        tk.Label(brand, text="●", fg=C["gold"], bg=C["bg"],
                 font=("Segoe UI", 12, "bold")).pack(side="left", padx=(0, 6))
        tk.Label(brand, text="KIBO", fg=C["text"], bg=C["bg"],
                 font=("Segoe UI", 12, "bold")).pack(side="left")
        tk.Label(brand, text="DAILY CLEANUP", fg=C["muted"], bg=C["bg"],
                 font=("Segoe UI", 7, "bold")).pack(side="left", padx=(8, 0), pady=(5, 0))

        actions = tk.Frame(self.header, bg=C["bg"])
        actions.pack(side="right")
        self.collapse_btn = self._header_button(actions, "−", self.toggle_collapse)
        self._header_button(actions, "×", self.root.destroy)

        self.body = tk.Frame(self.shell, bg=C["bg"])
        # body 的 pack 放在 _build_content 末尾，保证 footer 先占住底部

    def _header_button(self, parent, text, command):
        b = tk.Button(parent, text=text, command=command, bg=C["bg"], fg=C["muted"],
                      activebackground=C["panel2"], activeforeground=C["white"],
                      bd=0, relief="flat", font=("Segoe UI", 13, "bold"),
                      width=3, cursor="hand2")
        b.pack(side="left", padx=1)
        return b

    def _build_content(self):
        # Context / player position strip —— 用圆角卡片 + panel2 底色
        ctx_outer, context = self._card(self.body, padx=0, pady=0)
        context.configure(bg=C["panel"])
        # 让卡片底色重绘成 panel2（_card 默认 panel）
        try:
            bgimg = [w for w in ctx_outer.winfo_children() if isinstance(w, tk.Label)][0]
        except Exception:
            bgimg = None

        def repaint_ctx(_e=None):
            w, h = ctx_outer.winfo_width(), ctx_outer.winfo_height()
            if bgimg is None or w < 8 or h < 8:
                return
            img = rounded_image(w, h, RADIUS, C["panel2"], C["line"], C["bg"])
            bgimg.configure(image=img)
            bgimg.image = img

        ctx_outer.bind("<Configure>", repaint_ctx, add="+")
        top = tk.Frame(context, bg=C["panel2"])
        top.pack(fill="x", padx=8, pady=(5, 1))
        self.map_tag = self._label(top, "用户1 · 未知地图", fg=C["blue"],
                                   bg=C["panel2"], font=FONT_BOLD, anchor="w")
        self.map_tag.pack(side="left", fill="x", expand=True)
        self.refresh_tag = self._pill(top, "自动刷新 · 0.3s", C["green"], C["green_soft"])
        self.refresh_tag.pack(side="right")
        self.player_label = self._label(context, "我的位置  (—, —)   高度 Y=—",
                                        fg=C["gold"], bg=C["panel2"],
                                        font=FONT_BOLD, anchor="w")
        self.player_label.pack(fill="x", padx=8, pady=(1, 6))

        # 数据目录异常时的一行提示（E-101 / E-105）；点一下就能手动指定目录。
        # 放在 context 卡后面、统计卡前面。注意 holder 初始不 pack：
        # 显隐必须由 _show_path_banner / _hide_path_banner 整块负责，只隐藏
        # 里面的 label 会在两张卡之间留一条空白（原因见 _hide_path_banner）。
        self.path_banner_holder = tk.Frame(self.body, bg=C["bg"])
        self.path_banner = tk.Label(
            self.path_banner_holder, text="", fg=C["red"], bg=C["red_soft"],
            font=FONT_SMALL, anchor="w", justify="left", padx=8, pady=4,
            cursor="hand2", wraplength=WIN_W - 46)
        self.path_banner.bind("<Button-1>", lambda _e: self._on_banner_click())
        self._banner_action = "pick"
        self._path_banner_shown = False

        # Two quick counters.
        stats = tk.Frame(self.body, bg=C["bg"])
        stats.pack(fill="x", padx=8, pady=(3, 3))
        self.stats_frame = stats
        self.kibo_stat = self._stat_card(stats, "特殊奇波", "—", C["gold"], 0)
        self.egg_stat = self._stat_card(stats, "待清理蛋", "—", C["green"], 1)
        self.chest_stat = self._stat_card(stats, "紫色宝箱", "—", C["purple"], 2)

        # Scan card.
        _, scan = self._card(self.body, padx=9, pady=7)
        scan_top = tk.Frame(scan, bg=C["panel"])
        scan_top.pack(fill="x")
        self._label(scan_top, "地图建库", fg=C["text"], font=FONT_BOLD).pack(side="left")
        self.btn_scan = RoundButton(scan_top, "⌕  扫描建库", self.on_scan_click,
                                    fill=C["gold_soft"], fg=C["gold"],
                                    font=FONT_BOLD, active="#6b552b")
        self.btn_scan.pack(side="right")
        self.scan_status = self._label(scan, "采集当前场景的蛋与紫色宝箱，更新本地图列表",
                                       fg=C["muted"], font=FONT_SMALL, anchor="w")
        self.scan_status.pack(fill="x", pady=(5, 3))
        self.scan_canvas = tk.Canvas(scan, height=4, bg=C["field"],
                                     highlightthickness=0, bd=0)
        self.scan_canvas.pack(fill="x")
        self._set_progress(0.0)
        # 自动删除暂停原因放在这里：蛋卡片在窗口较矮时会被折叠到可视区外，
        # 而「为什么没删」是必须让用户看见的信息。
        self.pause_note = self._label(scan, "", fg=C["gold"], font=FONT_SMALL,
                                      anchor="w", justify="left",
                                      wraplength=WIN_W - 46)
        self._pause_note_shown = False

        # Kibo list card.
        _, kibo = self._card(self.body, padx=8, pady=6)
        head = tk.Frame(kibo, bg=C["panel"])
        head.pack(fill="x", pady=(0, 3))
        self._label(head, "特殊奇波", fg=C["gold"], font=FONT_TITLE).pack(side="left")
        self.kibo_count = self._pill(head, "0 只", C["gold"], C["gold_soft"])
        self.kibo_count.pack(side="left", padx=6)
        self._label(head, "按距离排序 · * 为本周期记忆", fg=C["dim"],
                    font=FONT_SMALL).pack(side="right")
        # 行数必须与「≤5 只全显示 / >5 只列最近 4 只」的规则对得上，
        # 否则数据整理出来了也画不出来（旧版 3 行却提示「最近 4 只」）。
        self.kibo_table = self._make_table(
            kibo, ("ID", "来源", "坐标", "距离", "方位"),
            (72, 44, 84, 49, 46), rows=4)
        self.kibo_hint = self._label(kibo, "≤4 只全部显示；超过 4 只时只列最近 3 只。",
                                     fg=C["dim"], font=FONT_SMALL, anchor="w",
                                     justify="left", wraplength=WIN_W - 46)
        self.kibo_hint.pack(fill="x", pady=(3, 0))

        # Egg list card.
        _, egg = self._card(self.body, padx=8, pady=6)
        egg_head = tk.Frame(egg, bg=C["panel"])
        egg_head.pack(fill="x", pady=(0, 3))
        self._label(egg_head, "待清理蛋", fg=C["green"],
                    font=FONT_TITLE).pack(side="left")
        self.egg_count = self._pill(egg_head, "0 个", C["green"], C["green_soft"])
        self.egg_count.pack(side="left", padx=6)
        self.egg_toggle = tk.Checkbutton(
            egg_head, text="显示", variable=self.show_eggs_var,
            command=self.render_eggs, fg=C["muted"], bg=C["panel"],
            selectcolor=C["field"], activebackground=C["panel"],
            activeforeground=C["green"], bd=0, highlightthickness=0,
            font=FONT_SMALL, cursor="hand2")
        self.egg_toggle.pack(side="right")
        self.egg_table = self._make_table(
            egg, ("蛋 ID", "坐标", "距离", "方位"),
            (72, 106, 59, 52), rows=4)
        self.egg_hint = self._label(egg, "按距离由近到远排列；确认收集后会从待清理列表移除。",
                                    fg=C["dim"], font=FONT_SMALL, anchor="w",
                                    justify="left", wraplength=WIN_W - 46)
        self.egg_hint.pack(fill="x", pady=(3, 0))

        # Purple chest card.
        # 宝箱点位是固定的、会刷新的，用法和蛋不一样：蛋是「今天要清掉的」，
        # 箱子是「去哪找」。所以这里不显示刷新时间，只显示坐标/距离/方位，
        # 并且点任意一行就能复制坐标。
        _, chest = self._card(self.body, padx=8, pady=6)
        chest_head = tk.Frame(chest, bg=C["panel"])
        chest_head.pack(fill="x", pady=(0, 3))
        self._label(chest_head, "紫色宝箱", fg=C["purple"],
                    font=FONT_TITLE).pack(side="left")
        self.chest_count = self._pill(chest_head, "0 个", C["purple"], C["purple_soft"])
        self.chest_count.pack(side="left", padx=6)
        self._label(chest_head, "点行复制 · ● 视野内 ○ 建库点位", fg=C["dim"],
                    font=FONT_SMALL).pack(side="right")
        self.chest_table = self._make_table(
            chest, ("ID", "坐标", "距离", "方位"),
            (72, 106, 59, 52), rows=4)
        # 只用一行提示做「复制/异常」的即时反馈，平时不占高度
        self.chest_hint = self._label(
            chest, "", fg=C["dim"], font=FONT_SMALL, anchor="w",
            justify="left", wraplength=WIN_W - 46)
        self._chest_hint_shown = False

        # body 最后再 pack：footer 已经 side=bottom 占住底部
        self.body.pack(fill="both", expand=True)

    def _stat_card(self, parent, title, value, accent, col):
        parent.columnconfigure(col, weight=1)
        outer = tk.Frame(parent, bg=C["bg"])
        outer.grid(row=0, column=col, sticky="ew",
                   padx=(0 if col == 0 else 3, 3 if col == 0 else 0))
        inner = tk.Frame(outer, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=RADIUS + 1, pady=RADIUS - 3)
        bgimg = tk.Label(outer, bd=0, bg=C["bg"])
        bgimg.place(x=0, y=0, relwidth=1, relheight=1)
        bgimg.lower()

        def repaint(_e=None):
            w, h = outer.winfo_width(), outer.winfo_height()
            if w < 8 or h < 8:
                return
            img = rounded_image(w, h, RADIUS, C["panel"], C["line"], C["bg"])
            bgimg.configure(image=img)
            bgimg.image = img

        outer.bind("<Configure>", repaint)
        return self._stat_card_fill(inner, title, value, accent)

    def _stat_card_fill(self, frame, title, value, accent):
        tk.Label(frame, text=title, fg=C["muted"], bg=C["panel"],
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(5, 0))
        val = tk.Label(frame, text=value, fg=accent, bg=C["panel"],
                       font=FONT_STAT)
        val.pack(anchor="w", padx=8, pady=(0, 5))
        return val

    def _make_table(self, parent, headings, widths, rows=4):
        """自绘表格。

        ttk.Treeview 在 clam 主题下 `fieldbackground` 虽然 lookup 得到深色，
        实际渲染仍是白底 + 系统边框，改成 Frame + Label 自己排，
        颜色、行高、边框完全可控，也不再需要滚动条。
        """
        wrap = tk.Frame(parent, bg=C["field"], bd=0, highlightthickness=0)
        wrap.pack(fill="both", expand=True)

        head = tk.Frame(wrap, bg=C["panel2"])
        head.pack(fill="x")
        for i, (h, w) in enumerate(zip(headings, widths)):
            head.columnconfigure(i, weight=w)
            tk.Label(head, text=h, bg=C["panel2"], fg=C["dim"], font=FONT_SMALL,
                     anchor="w", padx=4, pady=2).grid(row=0, column=i, sticky="ew")

        body = tk.Frame(wrap, bg=C["field"])
        body.pack(fill="both", expand=True)
        cells = []
        for r in range(rows):
            rowc = []
            for i, w in enumerate(widths):
                body.columnconfigure(i, weight=w)
                lb = tk.Label(body, text="", bg=C["field"], fg=C["text"],
                              font=FONT, anchor="w", padx=4, pady=1)
                lb.grid(row=r, column=i, sticky="ew")
                rowc.append(lb)
            cells.append(rowc)
        return {"cells": cells, "rows": rows, "cols": len(widths)}

    def _set_table_rows(self, table, rows):
        for r, rowc in enumerate(table["cells"]):
            vals = rows[r] if r < len(rows) else None
            for i, lb in enumerate(rowc):
                if vals is None or i >= len(vals):
                    lb.config(text="")
                else:
                    lb.config(text=str(vals[i]))

    def _build_footer(self):
        outer = tk.Frame(self.shell, bg=C["bg"])
        self.footer = outer
        outer.pack(side="bottom", fill="x", padx=8, pady=(3, 6))
        inner = tk.Frame(outer, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=RADIUS + 1, pady=RADIUS - 3)
        bgimg = tk.Label(outer, bd=0, bg=C["bg"])
        bgimg.place(x=0, y=0, relwidth=1, relheight=1)
        bgimg.lower()

        def repaint(_e=None):
            w, h = outer.winfo_width(), outer.winfo_height()
            if w < 8 or h < 8:
                return
            img = rounded_image(w, h, RADIUS, C["panel"], C["line"], C["bg"])
            bgimg.configure(image=img)
            bgimg.image = img

        outer.bind("<Configure>", repaint)
        row = tk.Frame(inner, bg=C["panel"])
        row.pack(fill="x", padx=6, pady=5)
        self.top_check = tk.Checkbutton(
            row, text="置顶", variable=self.top_var, command=self.toggle_topmost,
            fg=C["muted"], bg=C["panel"], selectcolor=C["field"],
            activebackground=C["panel"], activeforeground=C["gold"],
            bd=0, highlightthickness=0, font=FONT_SMALL, cursor="hand2")
        self.top_check.pack(side="left")
        # 「路径」：AzurLua 装在别的盘 / 改了目录名时，一键指过来（任意路径）
        self.path_link = tk.Label(row, text="路径", fg=C["blue"], bg=C["panel"],
                                  font=FONT_SMALL, cursor="hand2")
        self.path_link.pack(side="left", padx=(10, 0))
        self.path_link.bind("<Button-1>", lambda _e: self.on_pick_dir())
        tk.Label(row, text="透明度", fg=C["muted"], bg=C["panel"],
                 font=FONT_SMALL).pack(side="left", padx=(8, 3))
        self.alpha_scale = AlphaSlider(row, self.alpha_var.get(), self.set_alpha,
                                       parent_bg=C["panel"])
        self.alpha_scale.pack(side="left")
        self.alpha_label = tk.Label(row, text="%d%%" % round(self.alpha_var.get() * 100),
                                    fg=C["green"], bg=C["panel"], font=FONT_SMALL,
                                    width=3, anchor="e")
        self.alpha_label.pack(side="left", padx=(3, 0))
        self._resize_grip = tk.Label(row, text="◢", fg=C["dim"], bg=C["panel"],
                                     font=("Segoe UI", 11))
        self._resize_grip.pack(side="right", padx=(8, 2))
        self._resize_grip.bind("<Button-1>", self.resize_start)
        self._resize_grip.bind("<B1-Motion>", self.resize_move)

    # ----------------------------- window actions -------------------------
    def _bind_window_drag(self):
        def bind_recursively(widget):
            if isinstance(widget, tk.Button):
                return
            widget.bind("<Button-1>", self.drag_start)
            widget.bind("<B1-Motion>", self.drag_move)
            for child in widget.winfo_children():
                bind_recursively(child)
        bind_recursively(self.header)

    def drag_start(self, event):
        self.drag_origin = (event.x_root, event.y_root,
                            self.root.winfo_x(), self.root.winfo_y())

    def drag_move(self, event):
        if not self.drag_origin:
            return
        sx, sy, wx, wy = self.drag_origin
        self.root.geometry("+%d+%d" % (wx + event.x_root - sx,
                                       wy + event.y_root - sy))

    def resize_start(self, event):
        self.resize_origin = (event.x_root, event.y_root,
                              self.root.winfo_width(), self.root.winfo_height())

    def resize_move(self, event):
        if not self.resize_origin:
            return
        sx, sy, w0, h0 = self.resize_origin
        w = max(360, w0 + event.x_root - sx)
        h = max(570, h0 + event.y_root - sy)
        self.last_expanded_geometry = (w, h)
        self.root.geometry("%dx%d" % (w, h))

    def toggle_collapse(self):
        self.collapsed = not self.collapsed
        if self.collapsed:
            self.last_expanded_geometry = (self.root.winfo_width(), self.root.winfo_height())
            self.body.pack_forget()
            self.footer.pack_forget()
            self.root.minsize(MIN_W, 46)
            self.collapse_btn.config(text="＋")
            self.root.geometry("%dx46" % WIN_W)
        else:
            # footer 必须先 pack（side=bottom），再让 body 吃掉剩余空间。
            # 反过来的话 body 会独占 cavity，把「置顶/路径/透明度」整行顶出窗口
            # （2026-12-06 用户实测：收起再展开后透明度滑块不见）。
            self.footer.pack(side="bottom", fill="x", padx=8, pady=(3, 6))
            self.body.pack(fill="both", expand=True)
            self.root.minsize(MIN_W, MIN_H)
            self.collapse_btn.config(text="−")
            w, h = self.last_expanded_geometry
            self.root.geometry("%dx%d" % (w, h))

    def toggle_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.top_var.get()))
        except Exception:
            pass

    def set_alpha(self, value):
        try:
            alpha = max(0.5, min(1.0, float(value)))
            self.root.attributes("-alpha", alpha)
            self.alpha_label.config(text="%d%%" % round(alpha * 100))
        except Exception:
            pass

    # ----------------------------- data display ---------------------------
    def _set_tree_rows(self, tree, rows):  # 兼容旧调用，新代码用 _set_table_rows
        existing = tree.get_children("")
        if existing:
            tree.delete(*existing)
        for row in rows:
            tree.insert("", "end", values=row)

    def _update_context(self, acct, mapid, px, pz, py):
        if acct not in self.acct_labels:
            self.acct_labels[acct] = "用户%d" % (len(self.acct_labels) + 1)
        map_title = core.map_name(self.map_labels, mapid)
        self.map_tag.config(text="%s  ·  %s" % (self.acct_labels[acct], map_title))
        if px is None:
            text = "我的位置  (—, —)   高度 Y=—"
        elif py is None:
            text = "我的位置  (%.0f, %.0f)" % (px, pz)
        else:
            text = "我的位置  (%.0f, %.0f)   高度 Y=%.0f" % (px, pz, py)
        self.player_label.config(text=text)

    def _collect_kibo_rows(self, targets, acct, mapid, px, pz):
        acct_s, map_s = core._norm_token(acct), core._norm_token(mapid)
        if not acct_s or not map_s or acct_s == "0" or map_s == "0":
            return [], 0, {}
        prefix = "%s|%s|" % (acct_s, map_s)
        cycle = core.current_cycle()
        current = {}
        for row in targets or []:
            try:
                kid, x, y, z = int(row[0]), float(row[1]), float(row[2]), float(row[3])
                current[kid] = (x, y, z)
            except Exception:
                continue
        merged = []
        for kid, (x, y, z) in current.items():
            merged.append((kid, x, z, True))
        unknown = stale = 0
        for key, value in (self.known or {}).items():
            if not (isinstance(key, str) and key.startswith(prefix)):
                continue
            try:
                kid = int(key[len(prefix):])
                if kid in current:
                    continue
                x, z = float(value.get("x")), float(value.get("z"))
            except Exception:
                continue
            # 上一周期的记忆作废；没有周期标记的旧库进「周期未知」，
            # 都不混进今日列表（契约 §10：缺 cycle 不得当成今天的数据）。
            bucket = core.known_cycle_bucket(value, cycle)
            if bucket == "stale":
                stale += 1
                continue
            if bucket == "unknown":
                unknown += 1
                continue
            merged.append((kid, x, z, False))
        rows = []
        have_player = px is not None and pz is not None
        for kid, x, z, is_current in merged:
            distance = math.hypot(x - px, z - pz) if have_player else None
            direction = core.compass(x - px, z - pz) if have_player else "—"
            rows.append((distance, kid, x, z, is_current, direction))
        rows.sort(key=lambda item: (item[0] is None,
                                    item[0] if item[0] is not None else 0.0,
                                    item[1]))
        total = len(rows)
        shown = rows if total <= core.MAX_KIBO_FULL else rows[:core.MAX_KIBO_DETAIL]
        display = []
        for distance, kid, x, z, is_current, direction in shown:
            display.append((str(kid), "实时" if is_current else "本周期*",
                            "%.0f, %.0f" % (x, z),
                            "—" if distance is None else "%.0fm" % distance,
                            direction))
        return display, total, {"unknown": unknown, "stale": stale, "cycle": cycle}

    def render_kibos(self):
        try:
            self.kibo_hint.config(fg=C["dim"])
            px, pz, _py = core.read_player()
            acct, mapid, targets = core.read_kibos()
            display, total, meta = self._collect_kibo_rows(targets, acct, mapid, px, pz)
            self._set_table_rows(self.kibo_table, display)
            self.kibo_count.config_text("%d 只" % total)
            if getattr(self, '_known_load_error', ''):
                # 记忆库损坏时明确告警，不把「读不出来」显示成「没有」
                self.kibo_hint.config(
                    text="记忆库读取失败：%s｜原文件已保留" % self._known_load_error,
                    fg=C["red"])
                return
            extra = []
            if meta.get("unknown"):
                extra.append("%d 条周期未知已隐藏（旧库，需重新扫描/靠近）" % meta["unknown"])
            if meta.get("stale"):
                extra.append("%d 条上一周期记忆已作废" % meta["stale"])
            if not display:
                text = "当前地图暂无已知奇波。"
            elif total > core.MAX_KIBO_FULL:
                text = "共 %d 只 · 当前显示最近 %d 只" % (total, core.MAX_KIBO_DETAIL)
            else:
                text = "共 %d 只 · 实时目标与本周期记忆合并显示" % total
            if extra:
                text = text + "｜" + " · ".join(extra)
            self.kibo_hint.config(text=text)
        except Exception as exc:
            self.kibo_hint.config(text="奇波数据读取异常：%s" % exc)

    def _egg_rows(self, data, acct, mapid, px, pz, live=None):
        acct_s, map_s = core._norm_token(acct), core._norm_token(mapid)
        if not acct_s or not map_s or acct_s == "0" or map_s == "0" or not isinstance(data, dict):
            return [], 0, {}
        prefix = "%s|%s|" % (acct_s, map_s)
        cycle = core.current_cycle()      # 当前世界刷新周期
        rows = []
        have_player = px is not None and pz is not None
        stale = unknown = 0
        in_lib = set()
        for key, value in data.items():
            if not (isinstance(key, str) and key.startswith(prefix) and isinstance(value, dict)):
                continue
            # 上一周期的记录不当成今天的数据；周期未知的旧库也不混进今日列表
            bucket = core.egg_cycle_bucket(value, cycle)
            if bucket == "stale":
                stale += 1
                continue
            if bucket == "unknown":
                unknown += 1
                continue
            try:
                egg_id = int(key[len(prefix):])
                x, z = float(value.get("x")), float(value.get("z"))
            except Exception:
                continue
            in_lib.add(egg_id)
            d = math.hypot(x - px, z - pz) if have_player else None
            direction = core.compass(x - px, z - pz) if have_player else "—"
            rows.append((d, egg_id, x, z, direction))
        # 实时快照里的蛋也要进列表 —— 地图画的就是 eggs.txt。
        # 只显示「扫描建库」的库会让用户看到「地图有红点、GUI 里没有」，
        # 尤其 scan 与 realtime 的判据分工之后（2.6）：扫描宁可漏、实时宁可多。
        live_n = 0
        for item in (live or ()):
            try:
                egg_id, x, _y, z = item[0], float(item[1]), float(item[2]), float(item[3])
            except Exception:
                continue
            if egg_id in in_lib:
                continue
            live_n += 1
            d = math.hypot(x - px, z - pz) if have_player else None
            direction = core.compass(x - px, z - pz) if have_player else "—"
            rows.append((d, egg_id, x, z, direction))
        rows.sort(key=lambda item: (item[0] is None,
                                   item[0] if item[0] is not None else 0.0,
                                   item[1]))
        total = len(rows)
        shown = rows[:core.MAX_EGG_ROWS]
        display = [("#%d" % egg_id, "%.0f, %.0f" % (x, z),
                    "—" if d is None else "%.0fm" % d, direction)
                   for d, egg_id, x, z, direction in shown]
        return display, total, {"cycle": cycle, "stale": stale,
                                "unknown": unknown, "live": live_n}

    def _update_pause_note(self):
        """把「自动删除已暂停」的原因显示在扫描卡里（始终可见）。"""
        try:
            note = getattr(self, "_egg_prune_note", "")
            if note and not self.scanning:
                self.pause_note.config(
                    text="自动删除已暂停：%s（只显示，不删条目）" % note)
                if not self._pause_note_shown:
                    self.pause_note.pack(fill="x", pady=(3, 0))
                    self._pause_note_shown = True
            elif self._pause_note_shown:
                self.pause_note.pack_forget()
                self._pause_note_shown = False
        except Exception:
            pass

    def render_eggs(self):
        self.egg_hint.config(fg=C["dim"])
        if not self.show_eggs_var.get():
            self._set_table_rows(self.egg_table, [])
            self.egg_count.config_text("已隐藏")
            self.egg_hint.config(text="蛋列表已隐藏；后台拾取维护仍按原逻辑运行。")
            self._update_pause_note()
            return
        try:
            acct, mapid, _targets = core.read_kibos()
            self._sync_eggs(acct, mapid)
            data, err = core.load_eggs_cached()
            if data is None:
                # 损坏不能渲染成 0 条——用户会以为今天真的没有蛋要捡。
                self._set_table_rows(self.egg_table, [])
                self.egg_count.config_text("读取失败")
                self.egg_hint.config(
                    text="蛋库读取失败：%s｜原文件已保留，请先备份再修，不要清空" % (err or "未知错误"),
                    fg=C["red"])
                return
            px, pz, _py = core.read_player()
            # 实时快照的蛋也要进列表（见 _egg_rows 的说明）
            live_rows, live_ok, _live_why = core.read_eggs_live()
            rows, total, meta = self._egg_rows(data, acct, mapid, px, pz,
                                               live=live_rows if live_ok else None)
            self._set_table_rows(self.egg_table, rows)
            self.egg_count.config_text("%d 个" % total)
            notes = []
            if total == 0 and meta.get("stale"):
                notes.append("今日尚未建库（库里有 %d 条上一周期缓存，已隐藏）" % meta["stale"])
            elif total > core.MAX_EGG_ROWS:
                notes.append("共 %d 个 · 显示最近 %d 个，其余折叠" % (total, core.MAX_EGG_ROWS))
            else:
                notes.append("按距离排序 · 当前显示 %d 个待清理目标" % total)
            if meta.get("unknown"):
                notes.append("%d 条周期未知已隐藏（旧库，需重新扫描）" % meta["unknown"])
            if meta.get("stale") and total:
                notes.append("另有 %d 条上一周期缓存已隐藏" % meta["stale"])
            self.egg_hint.config(text=" · ".join(notes))
            self._update_pause_note()
        except Exception as exc:
            self.egg_hint.config(text="蛋数据读取异常：%s" % exc)

    def render_chests(self):
        """紫色宝箱列表：当前确认点位 ∪ 历史已知点位，按距离排序。

        三种来源分开看：
          实时快照（本会话、本账号地图、有效）
          本次扫描清单（同会话）
          历史索引（跨会话累积，只能标「待确认」）
        """
        try:
            self.chest_hint.config(fg=C["dim"])
            px, pz, _py = core.read_player()
            chest_acct, chest_map, _chat_rows = core.read_kibos()
            hb_now = core.read_heartbeat() or {}
            hb_sess = str(hb_now.get("session") or "")
            # 实时快照：整份可信才采信（文件可读 + #snapshot=valid + 未过期 + 上下文一致）
            live_snap = core.read_chests_snapshot("chests.txt")
            live_ok, _live_why = core.chests_snapshot_usable(
                live_snap, chest_acct, chest_map, hb_sess)
            live = list(live_snap["rows"]) if live_ok else []
            # 扫描清单：同账号 / 同地图 / **必须同会话**。
            # 旧写法允许 session 缺失时通过，等于把「没有身份信息的清单」当成本次结果，
            # 审核方第六次复审 §6.1 指出这不够 fail-closed。
            lib_snap = core.read_chests_snapshot("scan-chests.txt", with_spawner=True)
            lib_sess = str(lib_snap.get("session") or "")
            lib_sig_ok = (
                lib_snap.get("ok")
                and str(lib_snap.get("acct") or "") == str(chest_acct)
                and str(lib_snap.get("map") or "") == str(chest_map)
                and bool(lib_sess) and bool(hb_sess) and lib_sess == hb_sess
            )
            lib_raw = list(lib_snap["rows"])
            lib = lib_raw if lib_sig_ok else []
            # 跨重启的点位索引（复审 P2-3）：mod 的全图并集只活在 Lua 内存里，
            # 这里补回以前扫到的点位。
            # 2.1：宝箱不按每日周期刷新，所以「本周期见过」没有意义；
            # 判定改成「本次扫描或实时快照里是否出现」——
            # 只有当下的观察能证明它现在还在（报告 §4.2 / C-05）。
            index = core.chest_index_points(chest_acct, chest_map, with_seen=True)
            pending_n = 0
            # 已开启：开启状态一直有效，直到后续扫描/实时再次发现该点位（2.1）
            opened = core.chests_opened_coords(chest_acct, chest_map)
            live_coords = {"%.1f,%.1f" % (x, z) for _cid, x, z in live}
            merged = {}
            for cid, x, z, _seen in index:
                k = "%.1f,%.1f" % (x, z)
                if k in opened:
                    continue
                # 只有历史索引、本次没看到 → 不算当前目标。
                # 2026-12-09 用户反馈：昨天记下的点位今天很多已经没了，
                # 满屏 `?` 让他挨个跑过去却一无所获，"打击感太大"。
                # 所以列表只保留「本次实时/扫描真的看到了」的点位；
                # 历史点位仍留在 chest-index 里，等后续扫描再次发现才回到列表。
                if k not in live_coords:
                    pending_n += 1
                    continue
                merged[k] = (cid, x, z, True, True)
            for cid, x, z, _sp in lib:
                k = "%.1f,%.1f" % (x, z)
                if k in opened:
                    continue
                merged[k] = (cid, x, z, k in live_coords, True)
            for cid, x, z in live:
                k = "%.1f,%.1f" % (x, z)
                if k in opened:
                    continue
                merged[k] = (cid, x, z, True, True)
            have_player = px is not None and pz is not None
            rows = []
            for _k, (cid, x, z, is_live, confirmed) in merged.items():
                d = math.hypot(x - px, z - pz) if have_player else None
                direction = core.compass(x - px, z - pz) if have_player else "—"
                rows.append((d, cid, x, z, direction, is_live, confirmed))
            rows.sort(key=lambda it: (it[0] is None,
                                      it[0] if it[0] is not None else 0.0,
                                      it[1]))
            total = len(rows)
            shown = rows[:4]
            display = [("#%d" % cid,
                        "%.0f, %.0f" % (x, z),
                        "—" if d is None else "%.0fm" % d,
                        direction + (" ●" if is_live else (" ○" if confirmed else " ?")))
                       for d, cid, x, z, direction, is_live, confirmed in shown]
            coords = ["%d, %.0f, %.0f" % (cid, x, z)
                      for _d, cid, x, z, _dr, _lv, _cf in shown]
            self._set_table_rows(self.chest_table, display)
            self._bind_chest_rows(coords)
            self.chest_count.config_text("%d 个" % total)
            self.chest_stat.config(text=str(total))
            # 保持原来的提示口径：只在「一条都没有」时给一句怎么开始，
            # 其余情况不占行高（面板高度是精确算过的）。
            if total == 0:
                self._show_chest_hint("还没有记录：点上方「扫描建库」扫一次全图。")
        except Exception as exc:
            self._show_chest_hint("宝箱数据读取异常：%s" % exc, C["red"])

    def _show_chest_hint(self, text, fg=None):
        """宝箱卡下方的单行提示；空文本时整行收起，不占高度。"""
        if not text:
            if self._chest_hint_shown:
                self.chest_hint.pack_forget()
                self._chest_hint_shown = False
            return
        self.chest_hint.config(text=text, fg=fg or C["dim"])
        if not self._chest_hint_shown:
            self.chest_hint.pack(fill="x", pady=(3, 0))
            self._chest_hint_shown = True

    def _bind_chest_rows(self, coords):
        """给宝箱表每一行绑「点击复制坐标」，坐标形如 `10000520, 667, 78`。"""
        cells = self.chest_table["cells"]
        for r, rowc in enumerate(cells):
            coord = coords[r] if r < len(coords) else ""
            for lb in rowc:
                if coord:
                    lb.config(cursor="hand2")
                    lb.bind("<Button-1>",
                            lambda _e, c=coord: self._copy_coord(c))
                else:
                    lb.config(cursor="")
                    lb.unbind("<Button-1>")

    def _copy_coord(self, coord):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(coord)
            self._show_chest_hint("已复制坐标：%s" % coord, C["purple"])
        except Exception as exc:
            self._show_chest_hint("复制失败：%s" % exc, C["red"])

    def _sync_eggs(self, acct, mapid):
        now = time.time()
        if now - self._egg_sync_at < core.EGG_SYNC_SECONDS:
            return
        dt = now - self._egg_sync_at if self._egg_sync_at else core.EGG_SYNC_SECONDS
        if dt <= 0 or dt > core.EGG_SYNC_SECONDS * 5:
            dt = core.EGG_SYNC_SECONDS
        self._egg_sync_at = now
        eggs_path = core.state_file("eggs.txt")
        if not eggs_path or not os.path.exists(eggs_path):
            return
        data, _err = core.load_eggs_cached()
        if data is None:
            return
        self._egg_data = data
        px, pz, _py = core.read_player()
        player_meta = core.read_meta("player.txt")
        eggs_meta = core.read_meta("eggs.txt")
        hb = core.read_heartbeat()
        # 累计 dwell 的门槛（宽松）：只决定“要不要开始计时”
        allow_dwell = core.session_ok(player_meta, eggs_meta, hb=hb, now=now)
        # 先读快照里的蛋 id：miss 计数要每轮都更新（不只是允许删除时）
        current_ids, read_ok = core.read_eggs_txt_ids()
        changed = core.update_eggs_min_d(data, acct, mapid, px, pz, dt=dt,
                                         allow_dwell=allow_dwell,
                                         cur_ids=current_ids if read_ok else None)
        # 删除的门槛（严格）：心跳新鲜 + state=world + 会话/周期/账号/地图一致，
        # 且 eggs.txt 这次确实解析成功（读失败不能当成“全部消失”）。
        allow_prune, why = core.prune_evidence(player_meta, eggs_meta, hb,
                                               acct, mapid, now=now)
        if allow_prune and not read_ok:
            allow_prune, why = False, "eggs.txt 不是有效快照（缺 #snapshot=valid 或没写完），改用只显示"
        # 采集状态声明（复审第 3 轮 P1）：mod 拿不到单位表时不会重写 eggs.txt，
        # 只有 snapshot.txt 能说明「此刻的缺席是不是可信的」。
        snap_state, snap_reason, _snap_age = core.read_snapshot(now=now)
        if allow_prune and snap_state != "valid":
            allow_prune, why = False, "采集状态=%s（%s）" % (snap_state, snap_reason)
        if allow_prune:
            if core.prune_eggs(data, acct, mapid, current_ids, allow=True):
                changed = True
        self._egg_prune_note = "" if allow_prune else (why or "证据不足")
        if changed:
            self.egg_dirty = True
            self._flush_eggs()

    def _flush_known(self, force=False):
        if not self.known_dirty:
            return
        now = time.time()
        if not force and now - self.known_saved_at < core.KNOWN_SAVE_SECONDS:
            return
        if core.save_known(self.known):
            self.known_dirty = False
            self.known_saved_at = now

    def _flush_eggs(self, force=False):
        if not self.egg_dirty:
            return
        now = time.time()
        if not force and now - self.egg_saved_at < core.KNOWN_SAVE_SECONDS:
            return
        data = self._egg_data
        if data is None:
            data, _err = core.load_eggs_cached()
        if data is None:
            return
        _backup, error = core._write_eggs_file(core.eggs_path(), data, backup=False)
        if not error:
            self.egg_dirty = False
            self.egg_saved_at = now

    # ----------------------------- scan flow ------------------------------
    def on_scan_click(self):
        if self.scanning:
            return
        rstate, rdetail = core.runtime_health()
        if rstate == "failed":
            self._show_dialog(
                "扫描不可用 · E-107",
                "AzurLua 的 Lua 运行时已经停止，mod 不再响应扫描请求。\n\n%s\n\n"
                "先重启游戏（或在 AzurLua 管理器里重新加载 mod），"
                "界面回到「游戏在线」后再扫描。" % (rdetail or ""),
                [("关闭", None)], C["red"])
            return
        self._show_dialog("扫描建库", self.SCAN_CONFIRM_TEXT,
                          [("取消", None), ("开始扫描", self._begin_scan)], C["gold"])

    def _done_ts(self):
        try:
            return float(core.read_scan_done().get("finished_at") or 0)
        except Exception:
            return 0.0

    def _begin_scan(self):
        if self.scanning:
            return
        # 先看 mod 是不是正在扫。scan_once=1 是"一次性触发位"，
        # 如果上一次的 1 没被消费掉（GUI 没开 / 切号重载），mod 会自己开扫；
        # 这时用户再点按钮，mod 因为 phase!=idle 直接忽略，GUI 白等 60 秒超时。
        prog = core.read_scan_progress()
        phase = str(prog.get("phase", "") or "")
        if phase in ("scanning", "settling", "collecting", "restoring"):
            self.scan_status.config(
                text="Mod 已经在扫描了（%s），等它结束再点" % (self.PHASE_LABEL.get(phase, phase)),
                fg=C["gold"])
            return
        self.scan_click_ts = time.time()
        self.scan_base_done_ts = self._done_ts()
        # 快照点击前的 progress 内容。scan_id 只从「点击后内容变化的」
        # progress 里取，否则会把上一次扫描残留的 id 认到本次。
        self.scan_id = None
        self.scan_progress_sig = core.read_text("scan-progress.txt")
        ok, error, code = core.set_ini_value("scan_once", 1, retries=8)
        if not ok:
            self._scan_start_failed(code, error)
            return
        self.scanning = True
        self.btn_scan.set_enabled(False)
        self.btn_scan.config_text("扫描中…")
        self.scan_status.config(text="已发送扫描请求，等待游戏 Mod 响应…", fg=C["gold"])
        self._set_progress(0.0)
        self._scan_tick()

    def _scan_start_failed(self, code, error):
        """扫描请求发不出去：给错误码 + 可执行的下一步，而不是原始异常。"""
        code = code or "E-301"
        # 诊断留痕：写到状态目录（GUI 在这里有写权限，eggs.json 就在这），
        # 免得再出现「只看到 E-301，看不到真正原因」的情况。
        try:
            base = core.STATE or ""
            if base and os.path.isdir(base):
                with open(os.path.join(base, "gui-scan.log"), "a", encoding="utf-8") as f:
                    f.write("%s begin_scan FAIL code=%s err=%s\n"
                            % (time.strftime("%Y-%m-%d %H:%M:%S"), code, error))
        except Exception:
            pass
        self.scan_status.config(text="扫描未启动（%s）" % code, fg=C["red"])
        if code == "E-309":
            body = (
                "找不到 mod 配置文件：\n%s\n\n"
                "工具没法靠配置文件触发扫描了。三个办法任选一个：\n"
                "① 直接在游戏里按 F9（默认热键）扫描，界面会自动接管进度；\n"
                "② 在 AzurLua 管理器里改一次任意 mod 选项（会生成这个文件），再点扫描；\n"
                "③ 点左下「路径」，把工具指到 AzurLua 安装目录（装在别的盘时用）。"
                % error)
        else:
            body = (
                "写入 mod 配置失败：\n%s\n\n"
                "常见原因：配置文件被占用 / 目录只读 / 杀软拦截。\n"
                "也可以直接在游戏里按 F9 扫描，界面会自动接管。" % error)
        self._show_dialog("扫描未启动 · %s" % code, body, [("关闭", None)], C["red"])

    def _scan_tick(self):
        self.scan_after = None
        if not self.scanning:
            return
        try:
            progress = core.read_scan_progress()
            # scan_id 只认「点击后新写出的」progress
            if not self.scan_id:
                prog_text = core.read_text("scan-progress.txt")
                if prog_text and prog_text != self.scan_progress_sig:
                    sid = str(progress.get("scan_id") or "").strip()
                    if sid:
                        self.scan_id = sid
            phase = str(progress.get("phase", "") or "")
            wall = time.time() - self.scan_click_ts
            elapsed = wall
            try:
                elapsed = float(progress.get("elapsed"))
            except Exception:
                pass
            done = core.read_scan_done()
            try:
                done_ts = float(done.get("finished_at") or 0)
            except Exception:
                done_ts = 0.0
            done_id = str(done.get("scan_id") or "").strip()
            if done_ts >= self.scan_click_ts - 1.0 and done_ts > self.scan_base_done_ts:
                # 先校验 ok（失败分支只写 ok=0，不重写 scan-eggs.txt）
                if str(done.get("ok", "")).strip() not in ("1", "true", "True"):
                    self._abort_scan("游戏 Mod 返回扫描失败（ok=%s）；未读取旧扫描文件，也未更新蛋库。"
                                     % (str(done.get("ok") or "空")))
                    return
                # 两侧都有 scan_id 却不一致 = 别的扫描，继续等本次的；
                # 任一侧缺失（旧版文件）退回 finished_at + ok 旧逻辑。
                mismatch = bool(self.scan_id and done_id and self.scan_id != done_id)
                if not mismatch:
                    self._finish_scan(done)
                    return
            if phase == "aborted":
                self._abort_scan("游戏 Mod 报告扫描中断。")
                return
            name = self.PHASE_LABEL.get(phase, phase or "等待中")
            self.scan_status.config(
                text="%s · %.0fs · 蛋 %s · 单位 %s" % (
                    name, elapsed, progress.get("eggs", "—"), progress.get("units", "—")),
                fg=C["gold"])
            self._set_progress(min(1.0, max(0.0, elapsed / core.SCAN_EST_SECONDS)))
            if wall > core.SCAN_TIMEOUT:
                self._abort_scan("扫描超时，未收到完成信号。")
                return
            self.scan_after = self.root.after(core.SCAN_POLL_MS, self._scan_tick)
        except Exception:
            if self.scanning:
                self.scan_after = self.root.after(core.SCAN_POLL_MS, self._scan_tick)

    def _finish_scan(self, done):
        # Important safety gate: don't consume scan-eggs.txt on an explicit Mod failure.
        if str(done.get("ok", "0")).strip() not in ("1", "true", "True"):
            self._abort_scan("游戏 Mod 返回扫描失败（ok=0）；未读取旧扫描文件，也未更新蛋库。")
            return
        # 完整性 / scan_id / 周期一致性统一交给 core.scan_done_verdict（可离线单测）。
        # ok=1 只说明流程跑完，不代表扫全了；数量相等也不代表结果属于本次扫描。
        progress = core.read_scan_progress()
        result_id, entries = core.read_scan_eggs_meta()
        cycle = core.current_cycle()
        if not cycle:
            # 没有权威周期就整表提交，会把今天的蛋写进「周期未知」，
            # 之后既不算今日待清理、也不会被跨周期作废。
            self._abort_scan("当前世界周期未知（heartbeat / targets 都没有 #cycle）；"
                             "为避免把结果写进错误日期，本次不提交。等心跳恢复后重扫。")
            return
        verdict, reasons = core.scan_done_verdict(
            done, progress_id=progress.get("scan_id"), result_id=result_id,
            current_cycle=cycle)
        if not verdict:
            self._abort_scan("扫描结果不可提交，未更新蛋库：\n"
                             + "\n".join("· " + s for s in reasons))
            return
        self._stop_scan_wait()
        acct = str(done.get("acct") or "").strip()
        mapid = str(done.get("map") or "").strip()
        if not acct or not mapid:
            acct2, map2, _rows = core.read_kibos()
            acct = acct or acct2
            mapid = mapid or map2
        # If the Mod reports a count, require the result file to match it before commit.
        expected_raw = done.get("eggs")
        if expected_raw is not None and str(expected_raw).strip() != "":
            try:
                expected_count = int(float(expected_raw))
            except (TypeError, ValueError):
                self._abort_scan("扫描结果中的 eggs 数量字段无效；未更新蛋库。")
                return
            if expected_count != len(entries):
                self._abort_scan(
                    "扫描结果数量不一致：完成标记声明 %d 个，结果文件读取到 %d 个；未更新蛋库。"
                    % (expected_count, len(entries)))
                return
        status, count, total, backup, error = core.replace_scan_eggs(
            core.STATE, acct, mapid, entries, cycle=cycle)
        ini_ok, ini_err, ini_code = core.set_ini_value("scan_once", 0, retries=8)
        self._set_progress(1.0, C["green"])
        self.btn_scan.set_enabled(True)
        self.btn_scan.config_text("⌕  扫描建库")
        # 同一次扫描顺带产出 scan-chests.txt，这里把数量一起报出来
        chest_n = len(core.read_chests("scan-chests.txt"))
        # 全图点位索引落盘（复审 P2-3）：mod 的并集只活在 Lua 内存里，重启就没了。
        # 索引按坐标累积（id 每次登录都会变），保证「多次扫描累积」跨重启仍成立。
        try:
            index_data = core.load_chest_index()
            if core.merge_chest_index(index_data, acct, mapid,
                                      core.read_chests("scan-chests.txt", with_spawner=True)):
                core.save_chest_index(index_data)
            chest_n = max(chest_n, len(core.chest_index_points(acct, mapid)))
        except Exception:
            pass
        # 标题只写「结果」，不把具体数量塞进去——这一版扫描同时产出蛋和宝箱，
        # 全部写标题会过长；数量在正文逐行给。
        if status == "empty":
            self.scan_status.config(
                text="本次未发现蛋 · 蛋库 %d · 紫箱 %d" % (total, chest_n), fg=C["gold"])
            title, accent = "扫描完成", C["gold"]
            lines = ["蛋：本次 0 个，待清理库保留 %d 个。" % total]
        elif status == "error":
            self.scan_status.config(text="蛋库刷新失败：%s" % error, fg=C["red"])
            title, accent = "扫描结束 · 有错误", C["red"]
            lines = ["蛋库刷新失败：%s" % error]
        else:
            self.scan_status.config(
                text="建库完成 · 蛋 %d · 蛋库 %d · 紫箱 %d" % (count, total, chest_n),
                fg=C["green"])
            title, accent = "扫描完成", C["green"]
            lines = ["蛋：本次 %d 个，待清理库共 %d 个。" % (count, total)]
        # 每句自成一行，避免长句在弹窗里被折成「数字 / 个」两截
        lines.append("紫色宝箱：%d 个点位（跨扫描、跨重启累积）。" % chest_n)
        if backup:
            lines.append("已备份：%s" % os.path.basename(backup))
        if str(done.get("restore_ok", "1")).strip() in ("0", "false", "False"):
            lines.append("⚠ AOI 尚未还原（restore_ok=0）：mod 会每秒重试，期间不要再次扫描。")
        if not ini_ok:
            lines.append("注意：scan_once 写回 0 失败（%s）：%s" % (ini_code or "E-301", ini_err))
        # 蛋的数量上行已经写了，这里只留「单位 / 地图」这类环境信息
        lines.append("扫描数据：单位 %s · 地图 %s" % (
            done.get("units", "—"),
            core.map_name(self.map_labels, mapid)))
        self._show_dialog(title, "\n".join(lines), [("知道了", None)], accent)
        self.render_eggs()
        self.render_chests()

    def _abort_scan(self, reason):
        self._stop_scan_wait()
        ini_ok, ini_err, ini_code = core.set_ini_value("scan_once", 0, retries=8)
        message = reason
        if not ini_ok:
            message += "\n\n提醒：scan_once 写回 0 失败（%s）：%s" % (ini_code or "E-301", ini_err)
        self.scan_status.config(text=reason, fg=C["red"])
        self._set_progress(0.0, C["red"])
        self._show_dialog("扫描未完成", message, [("关闭", None)], C["red"])

    def _stop_scan_wait(self):
        self.scanning = False
        if self.scan_after is not None:
            try:
                self.root.after_cancel(self.scan_after)
            except Exception:
                pass
            self.scan_after = None
        try:
            self.btn_scan.set_enabled(True)
            self.btn_scan.config_text("⌕  扫描建库")
        except Exception:
            pass

    def _set_progress(self, fraction, color=None):
        try:
            canvas = self.scan_canvas
            canvas.delete("all")
            width = max(canvas.winfo_width(), canvas.winfo_reqwidth(), 300)
            canvas.create_rectangle(0, 0, width, 5, fill=C["field"], outline="")
            fill_width = int(width * max(0.0, min(1.0, fraction)))
            if fill_width:
                canvas.create_rectangle(0, 0, fill_width, 5,
                                        fill=color or C["gold"], outline="")
        except Exception:
            pass

    def _show_dialog(self, title, message, buttons, accent=None):
        if self.dialog_ref is not None:
            try:
                self.dialog_ref.lift()
                return
            except Exception:
                self.dialog_ref = None
        accent = accent or C["gold"]
        dlg = tk.Toplevel(self.root)
        self.dialog_ref = dlg
        dlg.overrideredirect(True)
        dlg.attributes("-topmost", True)
        dlg.configure(bg=C["bg"])
        outer = tk.Frame(dlg, bg=C["panel"], highlightthickness=1,
                         highlightbackground=accent)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        tk.Label(outer, text=title, fg=accent, bg=C["panel"],
                 font=FONT_TITLE, anchor="w").pack(fill="x", padx=16, pady=(14, 8))
        tk.Label(outer, text=message, fg=C["text"], bg=C["panel"],
                 font=FONT, justify="left", anchor="w", wraplength=WIN_W - 44).pack(
                     fill="both", padx=16, pady=(0, 14))
        bar = tk.Frame(outer, bg=C["panel"])
        bar.pack(fill="x", padx=12, pady=(0, 12))
        for label, callback in buttons:
            def invoke(cb=callback):
                self._close_dialog()
                if cb:
                    cb()
            tk.Button(bar, text=label, command=invoke,
                      bg=C["panel2"] if callback is None else C["gold_soft"],
                      fg=C["muted"] if callback is None else C["gold"],
                      activebackground=C["line"], activeforeground=C["white"],
                      bd=0, padx=14, pady=6, font=FONT_BOLD).pack(side="right", padx=4)
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dlg.winfo_height()) // 2
        dlg.geometry("+%d+%d" % (max(0, x), max(0, y)))
        dlg.grab_set()

    def _close_dialog(self):
        dlg = self.dialog_ref
        self.dialog_ref = None
        if dlg is None:
            return
        try:
            dlg.grab_release()
        except Exception:
            pass
        try:
            dlg.destroy()
        except Exception:
            pass

    # ----------------------------- 数据目录 / 路径 -------------------------
    def _show_path_banner(self, text, fg, bg, action="pick"):
        try:
            self._banner_action = action
            self.path_banner.config(text=text, fg=fg, bg=bg)
            if not self._path_banner_shown:
                # holder 平时不占位，显示时插回统计卡前面，再放 label。
                self.path_banner_holder.pack(fill="x", before=self.stats_frame)
                self.path_banner.pack(fill="x", padx=8, pady=(0, 2))
                self._path_banner_shown = True
        except Exception:
            pass

    def _on_banner_click(self):
        if self._banner_action == "runtime":
            _state, detail = core.runtime_health()
            self._show_dialog(
                "MOD 运行时已终止 · E-107",
                "AzurLua 已经把 Lua 运行时停掉了，mod 不再写任何数据，"
                "所以界面和地图都只会显示旧值。\n\n%s\n\n"
                "恢复办法：重启游戏（或在 AzurLua 管理器里重新加载 kibo.hudrange）。\n"
                "恢复后心跳会自动回来，不需要重启本工具。" % (detail or ""),
                [("关闭", None)], C["red"])
            return
        self.on_pick_dir()

    def _hide_path_banner(self):
        try:
            if self._path_banner_shown:
                self.path_banner.pack_forget()
                self._path_banner_shown = False
            # holder 必须整块撤掉，不能只 hide label：
            # Tk 的 pack 在容器的最后一个 slave 被 pack_forget 之后，
            # 不会把容器自身的请求尺寸收回（空容器沿用上一次的高度），
            # 于是「我的位置」和「特殊奇波 / 待清理蛋」之间会留下一条
            # 与上次提示等高的空白栏。撤掉 holder 才是真的不占位。
            if self.path_banner_holder.winfo_manager():
                self.path_banner_holder.pack_forget()
        except Exception:
            pass

    def _update_path_banner(self, runtime_state=None, runtime_detail=""):
        """数据/运行时异常时给一条可点的提示，而不是让界面静默空着。

        优先级：运行时已终止（E-107）> 找不到数据目录（E-101）> 目录还没生成（E-105）。
        运行时被 AzurLua 终止时，刷新/重试都没有意义，必须让用户看到「要重启游戏」。
        """
        try:
            level, code, detail = core.state_health()
        except Exception:
            level, code, detail = ("ok", "", "")
        if runtime_state == "failed":
            brief = runtime_detail or ""
            if "FAILED" in brief:
                brief = brief.split("FAILED", 1)[1].strip().lstrip(": ")
            text = ("[E-107] AzurLua 运行时已终止：%s · 重启游戏或在管理器重载 mod"
                    % (brief[:80] or "runtime failed"))
            self._show_path_banner(text, C["red"], C["red_soft"], action="runtime")
            return
        if level == "missing":
            self._show_path_banner(
                "[E-101] 没找到 AzurLua 数据目录 · 点这里指定安装目录",
                C["red"], C["red_soft"])
        elif level == "leaf-missing":
            if detail:
                text = ("[E-105] 已找到 %s，但 mod 还没写出数据目录 · 进游戏一次会自动恢复"
                        % detail)
            else:
                text = ("[E-105] 数据目录还不存在：%s · 进游戏一次会自动创建" % (core.STATE or "—"))
            self._show_path_banner(text, C["gold"], C["gold_soft"])
        else:
            self._hide_path_banner()

    def on_pick_dir(self):
        """手动指定 AzurLua 目录（任意盘符 / 任意目录名）。"""
        try:
            start = core.AZURUA_ROOT
            if not start and core.STATE:
                start = os.path.dirname(os.path.dirname(core.STATE))
            chosen = filedialog.askdirectory(
                parent=self.root,
                title="选择 AzurLua 安装目录（含 enabled.ini 的那一层）",
                initialdir=start or os.path.expanduser("~"),
                mustexist=True)
        except Exception as exc:
            self._show_dialog("选择目录失败 · E-101", "打开目录选择器失败：%s" % exc,
                              [("关闭", None)], C["red"])
            return
        if not chosen:
            return
        ok, code, detail = core.set_state_dir(chosen)
        if not ok:
            self._show_dialog(
                "路径不可用 · %s" % (code or "E-101"),
                "%s\n\n请选择 AzurLua 的安装目录：里面应有 enabled.ini、mods、state 三项。"
                % detail, [("关闭", None)], C["red"])
            return
        # 切换后把本地缓存全部作废，重新按新目录读
        self.map_labels = core.load_map_labels()
        self.known = core.load_known()
        self._known_load_error = getattr(core, "KNOWN_LOAD_ERROR", "")
        self._known_ctx = None
        self._egg_data = None
        self.egg_dirty = False
        level, lcode, ldetail = core.state_health()
        if code == "E-106":
            body = detail
            accent = C["gold"]
        elif level == "ok":
            body = ("已改用：\n%s\n\n数据目录：\n%s" % (chosen, core.STATE))
            accent = C["green"]
        else:
            body = ("已改用：\n%s\n\n但数据目录还没生成：\n%s\n\n"
                    "进一次游戏（mod 加载后）会自动创建；地图页需重启本地服务才会跟着换目录。"
                    % (chosen, core.STATE))
            accent = C["gold"]
        self._update_path_banner()
        self.render_kibos()
        self.render_eggs()
        self._show_dialog("路径已切换", body, [("关闭", None)], accent)

    # ----------------------------- refresh / shutdown ---------------------
    def refresh(self):
        try:
            self._update_path_banner(*core.runtime_health())
            px, pz, py = core.read_player()
            # with_meta：拿到「这份 targets 是否是可采信的完整快照」，
            # 后面删除奇波记忆时必须依赖它（读失败/只解析出一半都不能当成"目标消失"）。
            acct, mapid, targets, kb_meta = core.read_kibos(with_meta=True)
            self._update_context(acct, mapid, px, pz, py)
            prev = self._known_ctx
            if prev is not None and (acct, mapid) != (prev[0], prev[1]):
                if core.snapshot_known(self.known, prev[0], prev[1], prev[2]):
                    self.known_dirty = True
            self._known_ctx = (acct, mapid, targets)
            now = time.time()
            dt = now - self._known_last_tick if self._known_last_tick else 0.0
            if dt <= 0 or dt > (core.REFRESH_MS / 1000.0) * 5:
                dt = core.REFRESH_MS / 1000.0
            self._known_last_tick = now
            # 判活只看 heartbeat。状态文件的 #updated 在正文不变时不推进，
            # 拿它判活会把「站在蛋旁边」误判成数据失效。
            hb = core.read_heartbeat()
            conn_state, conn_detail = core.session_state(
                core.read_meta("player.txt"), core.read_meta("targets.txt"), hb=hb, now=now)
            allow_dwell = conn_state in ("live", "no-heartbeat", "unknown")
            if core.maintain_known(self.known, acct, mapid, px, pz, dt=dt,
                                   allow_dwell=allow_dwell):
                self.known_dirty = True
            # 同图内清理也要能从记忆库删掉：snapshot_known 只在切图时跑，
            # 玩家清完目标不切图的话条目会一直留着（2026-12-05 实测踩到）。
            targets_ids = set()
            for row in targets or []:
                try:
                    targets_ids.add(int(row[0]))
                except Exception:
                    continue
            # 删除门槛比 dwell 更严：心跳新鲜 + 状态 world + 会话/周期一致 +
            # targets 本次确实完整可读。任一不满足就暂停计时（并清空起点）。
            allow_prune_known = bool(kb_meta.get("ok")) and conn_state == "live" \
                and str((hb or {}).get("state") or "") == "world"
            if not allow_prune_known:
                self._prune_known_blocked = kb_meta.get("error") or conn_detail or conn_state
            else:
                self._prune_known_blocked = ""
            if core.prune_known_gone(self.known, acct, mapid, targets_ids,
                                     now_ts=now, gone_since=self._gone_since,
                                     allow_prune=allow_prune_known):
                self.known_dirty = True
            # 跨周期作废（含 1.0.2 时代的无 cycle 旧库）：这类记录永远不会被
            # 「消失删除」清掉（用户从没靠近过），会一直挂在地图和列表上。
            stale_n = core.prune_known_stale(self.known, acct, mapid,
                                             core.current_cycle())
            if stale_n:
                if not self._known_stale_bak:
                    self._known_stale_bak = core.backup_known_json()
                self.known_dirty = True
                self.known_stale_n = stale_n
            # 蛋库同一套跨周期作废：契约写的是「整批作废」，旧实现只隐藏不删，
            # 这些蛋永远不走「dwell 达标且消失」，会一直堆在 eggs.json 里。
            if self._egg_data:
                cyc_now = core.current_cycle()
                egg_stale = core.prune_egg_stale(self._egg_data, acct, mapid, cyc_now)
                if egg_stale:
                    if not self._egg_stale_bak:
                        self._egg_stale_bak = core.backup_eggs_json()
                    self.egg_dirty = True
                    self.egg_stale_n = egg_stale
            # 宝箱「已开启」持久化：mod 只有会话内记忆，重载即丢，
            # 而 scan-chests 是跨扫描并集，不落盘的话重启后已开点位会全部复现。
            # 2.1：宝箱是**玩家个人浮动刷新**，不绑定每日周期 —— 开启状态不随世界
            # 刷新重置，只有「后续扫描/实时又看到它」才撤销（merge 的 visible_coords）。
            cycle_now = core.current_cycle()
            opened_data = core.load_chests_opened()
            if core.migrate_cycle_keyed_opened(opened_data):
                # 2.0 期间按周期存的键，去掉周期段后合并
                core.backup_chests_opened('bak-cyclekey')
                core.save_chests_opened(opened_data)
            if core.migrate_legacy_opened(opened_data):
                # 更早版本按 id 存的键，无法对应坐标 —— 清掉，先留个底
                core.backup_chests_opened()
                core.save_chests_opened(opened_data)
            mod_opened = core.read_chests("chests-opened.txt")          # [(id, x, z)]
            # 这两个文件可能是上个会话/别的账号地图留下的，必须核对上下文，
            # 否则会把别人的开启记录算到当前身上。**周期不参与判定**（宝箱不按日重置），
            # 只核对账号 / 地图 / 会话。
            opened_meta = core.read_meta("chests-opened.txt")
            hb_session = str((hb or {}).get("session") or "")

            def _same_ctx(meta):
                return (
                    str(acct) == str(meta.get("acct") or "")
                    and str(mapid) == str(meta.get("map") or "")
                    and (not hb_session or hb_session == str(meta.get("session") or ""))
                )

            # 实时快照必须**整份**可信才谈得上「缺席」：
            # 文件可读、头行合法、#snapshot=valid、#updated 新鲜、账号/地图/会话一致。
            # 审核方第六次复审 §5 的 P1：旧实现只看全局 snapshot.txt，
            # chests.txt 缺失/上下文不匹配时 visible_now 被置空，仍继续跑缺席判定，
            # 把「没拿到数据」当成「宝箱消失」，误写 opened（fail-open）。
            live_snap = core.read_chests_snapshot("chests.txt", now=now)
            live_usable, live_why = core.chests_snapshot_usable(
                live_snap, acct, mapid, hb_session, now=now)
            visible_now = ({"%.1f,%.1f" % (c[1], c[2]) for c in live_snap["rows"]}
                           if live_usable else set())
            if not _same_ctx(opened_meta):
                mod_opened = []
            changed_opened = core.merge_chests_opened(opened_data, acct, mapid,
                                                      mod_opened, visible_now)
            # mod 的 track 只能发现「本会话见过、后来又消失」的点位。
            # 如果第一次走近时它就已经没了（在别的机器/别的时段开的），mod 根本没有它的记忆，
            # 永远不会判。这里用同一条证据链补上盲区：
            #   实时快照整份可信 + 全局 snapshot 有效 + 玩家在 20 米内 + 连续 3 轮缺席
            #   → 判已消失。
            # 证据不成立时必须**清空**缺席计数：否则中断前后会拼成「连续 3 轮」。
            try:
                snap_state, _sr, _sa = core.read_snapshot(now=now)
                snap_meta = core.read_meta("snapshot.txt")
                # 缺席推断的最后一道门：heartbeat 必须新鲜且 state=world。
                # 审核方第七次复审 §4：旧签名只传 hb_session 字符串，
                # heartbeat 缺失/超时/非 world 时会被跳过，仍能误写 opened。
                gone_ok, gone_why = core.chest_gone_evidence(
                    live_snap, acct, mapid, hb, snap_state, snap_meta, now=now)
                if gone_ok and px is not None and pz is not None:
                    opened_now = set()
                    opened_prefix = '%s|%s|' % (core._norm_token(acct),
                                                core._norm_token(mapid))
                    for ok_ in opened_data:
                        if isinstance(ok_, str) and ok_.startswith(opened_prefix):
                            opened_now.add(ok_[len(opened_prefix):])
                    gone = core.near_gone_chests(
                        core.chest_index_points(acct, mapid, with_seen=True),
                        visible_now, opened_now, px, pz, self._chest_gone)
                    for cid, cx, cz in gone:
                        if core.merge_chests_opened(opened_data, acct, mapid,
                                                    [(cid, cx, cz)], set()):
                            changed_opened = True
                else:
                    # 证据链断了：清空缺席计数，避免中断前后被拼成「连续 3 轮」。
                    self._chest_gone.clear()
                    self._chest_gone_why = gone_why or ("采集状态=%s" % snap_state)
            except Exception:
                self._chest_gone.clear()
            if changed_opened:
                core.save_chests_opened(opened_data)
            self._flush_known()
            self.render_kibos()
            self.render_eggs()
            self.render_chests()
            # F9 触发的扫描不经过 _begin_scan，这里检测 mod 的 progress，
            # 把 GUI 接管到扫描态，否则进度条不动、用户以为没扫。
            if not self.scanning:
                self._adopt_external_scan()
        except Exception as exc:
            self.refresh_tag.config_text("读取异常")
            self.refresh_tag.set_style(fg=C["red"], bg=C["red_soft"])
            self.scan_status.config(text="状态读取异常：%s" % exc, fg=C["red"])
        else:
            self._set_conn_state(conn_state, hb)
        try:
            self.root.after(core.REFRESH_MS, self.refresh)
        except Exception:
            pass

    def _set_conn_state(self, state, hb):
        """顶部连接状态：在线 / 等待场景 / 数据过期 / 读取失败 / 会话不一致。"""
        hb = hb or {}
        if state == "live":
            try:
                age = max(0.0, time.time() - float(hb.get("ts", 0)))
            except Exception:
                age = 0.0
            world = str(hb.get("state") or "world") != "world"
            if world:
                self.refresh_tag.config_text("等待场景 · %s" % hb.get("state"))
                self.refresh_tag.set_style(fg=C["gold"], bg=C["gold_soft"])
            else:
                self.refresh_tag.config_text("游戏在线 · 心跳 %.1fs" % age)
                self.refresh_tag.set_style(fg=C["green"], bg=C["green_soft"])
        elif state == "no-heartbeat":
            self.refresh_tag.config_text("自动刷新 · 无心跳")
            self.refresh_tag.set_style(fg=C["gold"], bg=C["gold_soft"])
        elif state == "unknown":
            self.refresh_tag.config_text("周期未知")
            self.refresh_tag.set_style(fg=C["gold"], bg=C["gold_soft"])
        elif state == "stale":
            self.refresh_tag.config_text("数据过期")
            self.refresh_tag.set_style(fg=C["gold"], bg=C["gold_soft"])
        else:
            self.refresh_tag.config_text("会话不一致")
            self.refresh_tag.set_style(fg=C["red"], bg=C["red_soft"])

    def _adopt_external_scan(self):
        """接管 mod 端已启动的扫描（典型场景：用户在游戏里按了 F9）。

        扫描状态机跑在 mod 里，GUI 只是消费者。以前只有点按钮才会把
        self.scanning 置 True，F9 触发的扫描在界面上完全没反应——进度条不动、
        按钮还能点，用户会以为没扫成功。这里主动读 scan-progress.txt，
        只要 phase 处于进行中就把界面切到扫描态，后续交给 _scan_tick 轮询结束。
        """
        try:
            prog = core.read_scan_progress()
            phase = str(prog.get("phase", "") or "")
            if phase not in ("scanning", "settling", "collecting"):
                return
            self.scanning = True
            self.scan_click_ts = time.time()
            self.scan_base_done_ts = self._done_ts()
            sid = str(prog.get("scan_id") or "").strip()
            self.scan_id = sid or None
            self.scan_progress_sig = core.read_text("scan-progress.txt")
            self.btn_scan.set_enabled(False)
            self.btn_scan.config_text("扫描中…")
            self.scan_status.config(
                text="检测到 Mod 正在扫描（F9 / 配置触发）· 等待完成…", fg=C["gold"])
            self._set_progress(0.0)
            self.scan_after = self.root.after(core.SCAN_POLL_MS, self._scan_tick)
        except Exception:
            pass

    def _on_close(self):
        """点 × 直接结束进程。先落盘，再 os._exit(0) 兜底。"""
        try:
            self._flush_known(force=True)
        except Exception:
            pass
        try:
            self._flush_eggs(force=True)
        except Exception:
            pass
        try:
            if self.scan_after:
                self.root.after_cancel(self.scan_after)
                self.scan_after = None
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)

    def _on_destroy(self, event):
        if event.widget is not self.root:
            return
        try:
            self._flush_known(force=True)
            self._flush_eggs(force=True)
        except Exception:
            pass


def main():
    """程序入口：单实例检查 → 建窗口 → 主循环。"""
    if not core.acquire_single_instance():
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, "Kibo Tool 已经在运行了。\n\n"
                      "请用任务栏/桌面上的那个窗口；\n"
                      "如果找不到，先在任务管理器结束 kibo-tool.exe 再启动。",
                "Kibo Tool", 0x40)
        except Exception:
            pass
        return 0
    root = tk.Tk()
    KiboRedesign(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
