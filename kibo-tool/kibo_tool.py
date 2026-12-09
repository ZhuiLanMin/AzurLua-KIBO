# -*- coding: utf-8 -*-
"""
kibo tool - 特殊奇波 / 蛋 可视化追踪窗口

数据来源：D:\\AzurLuaModLoader\\state\\kibo.hudrange
- targets.txt     奇波（id,x,y,z，头行 #acct= / #map=）
- interacts.txt   交互物（type,x,z,dist,dir 或 type,x,z,dist,dir,sId）；
                  radar 仍用，但 GUI 蛋表自 起不再读它
- eggs.json       蛋表数据源（键 acct|map|id，值 x/y/z/seen/minD），按 acct|map 过滤
- player.txt      玩家坐标（第 1 行 x,z[,y]；第 2 行 相机 fx,fz）—— 缺失时回退 radar.txt
- radar.txt       玩家坐标兜底（第 1 行「我 (x,z) …」）
- map-labels.json 地图真名映射（缺失 / 缺 key 时用内置真名表兜底）

建库（扫描）用到的 mod 侧协议文件（只读，eggs.json 除外）：
- scan-progress.txt  phase/elapsed/eggs/units/scan_id/... 每 2 秒刷新
- scan-done.txt      finished_at/eggs/elapsed/ok/units/acct/map/scan_id
- scan-eggs.txt      首行 #scan_id=<id>（注释，），其后每行 id,x,y,z
- eggs.json          历史库，键 acct|map|id，值 {x,y,z,seen,minD}；建库时整表刷新当前 acct|map
- ini 触发：<ini> 的 scan_once=1（默认 D:\\AzurLuaModLoader\\config\\kibo.hudrange.ini）

环境变量覆盖（便于用临时目录做无副作用测试）：
  KIBO_STATE  状态目录（默认上面的 kibo.hudrange）
  KIBO_INI    mod 配置 ini 路径

配置文件（与本程序/EXE 同目录）：config.json
    {"track": {"kibo_ids": []}}
  kibo_ids  非空时，奇波区只显示这些 id；为空 = 不过滤（显示全部）

> 原来的 item_sids（蛋按 sId 过滤）从未接通，已从配置与 UI 中移除。

设计约束：仅用标准库 tkinter；所有文件读写异常一律吞掉，GUI 不允许崩溃。
"""
import os
import re
import sys
import json
import math
import time
import shutil
import socket
import tkinter as tk
from datetime import datetime, timedelta, timezone

def _app_dir():
    """程序自身所在目录（兼容 PyInstaller 冻结）。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


# ---- 路径解析：不写死任何开发机路径 -------------------------------------
# 需求：用户把 AzurLua 装在哪个盘、哪个目录名，工具都要能用；真找不到时
# 必须让用户点一下就能指定，而不是弹一串 errno。
#
# 解析优先级（高 → 低）：
#   1. 内存覆盖（本次运行里用户刚点「路径」选的）
#   2. 环境变量 KIBO_STATE（测试 / 临时目录）
#   3. server-config.json 的 state_dir（用户显式指定，且目录真实存在）
#   4. 自动探测到的 AzurLua 安装根（<root>\state\kibo.hudrange 已存在）
#   5. 配置里的 state_dir（目录还不存在，但它的 AzurLua 根真实存在）
#   6. 自动探测到的安装根（数据目录还没被 mod 建出来）
#   7. 都没有 → STATE = ''（界面显示 E-101 + 「路径」按钮）
CONFIG_NAME = 'server-config.json'

STATE = ''
INI_PATH = ''
AZURUA_ROOT = ''        # 数据目录所属的 AzurLua 安装根（可能为 ''）
STATE_SOURCE = ''       # 见 _SOURCE_LABEL
PATH_ROOTS = []         # 自动探测命中的 [(score, root)]，仅用于报错时给用户看
_STATE_OVERRIDE = ''    # 本次运行内用户手选的目录（不落盘也能先用）


def _app_dirs():
    """程序目录 + 上一级（onefile / onedir / 源码运行都在这里找配置）。"""
    base = _app_dir()
    out = [base]
    parent = os.path.dirname(base)
    if parent and os.path.normcase(parent) != os.path.normcase(base):
        out.append(parent)
    return out


def config_candidates():
    return [os.path.join(d, CONFIG_NAME) for d in _app_dirs()]


def read_user_config():
    """读 server-config.json（GUI 与地图服务共用），读不到返回 {}。"""
    for p in config_candidates():
        try:
            with open(p, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def write_user_config(updates):
    """把 updates 合并进 server-config.json（原子写）。返回 (ok, err, path)。

    包根通常有写权限；若包放在受保护目录，退回程序目录再试一次。
    """
    if not isinstance(updates, dict):
        return False, '参数不是对象', ''
    data = read_user_config()
    data.update(updates)
    body = json.dumps(data, ensure_ascii=False, indent=4) + '\n'
    targets = [p for p in config_candidates() if os.path.isfile(p)]
    targets += [p for p in reversed(config_candidates()) if p not in targets]
    last = ''
    for path in targets:
        tmp = path + '.kibo-tmp'
        try:
            d = os.path.dirname(path)
            if d and not os.path.isdir(d):
                continue
            with open(tmp, 'wb') as f:
                f.write(body.encode('utf-8'))
            os.replace(tmp, path)
            return True, '', path
        except Exception as e:
            last = '%s: %s' % (type(e).__name__, e)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
    return False, last or '没有可写的位置', targets[0] if targets else ''


def _fixed_drive_roots():
    """本机固定磁盘的盘符根（不碰网络盘 / 光驱，避免卡住）。"""
    if os.name != 'nt':
        return ['/']
    roots = []
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        mask = int(k32.GetLogicalDrives())
        for i in range(26):
            if not (mask & (1 << i)):
                continue
            root = '%s:\\' % chr(ord('A') + i)
            try:
                if int(k32.GetDriveTypeW(root)) == 3:   # 3 = DRIVE_FIXED
                    roots.append(root)
            except Exception:
                continue
    except Exception:
        pass
    return roots


def _squash(name):
    return re.sub(r'[^a-z0-9]', '', str(name or '').lower())


def _looks_like_loader(name):
    """目录名里带 azurlua（AzurLua / azur-lua / AzurLuaModLoader…）都算。"""
    return 'azurlua' in _squash(name)


def _candidate_dirs():
    """列出可能装着 AzurLua 的目录（只做一层列举，不递归整盘）。"""
    out = []
    home = os.path.expanduser('~')
    bases = []
    for key in ('LOCALAPPDATA', 'APPDATA', 'ProgramFiles', 'ProgramFiles(x86)',
                'ProgramData'):
        v = os.environ.get(key)
        if v:
            bases.append(v)
    bases.append(home)
    for sub in ('Downloads', 'Desktop', 'Documents', 'Games'):
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            bases.append(p)
    for base in bases:
        out.append(os.path.join(base, 'AzurLuaModLoader'))
        try:
            for name in os.listdir(base):
                if _looks_like_loader(name):
                    out.append(os.path.join(base, name))
        except Exception:
            pass
    for drive in _fixed_drive_roots():
        out.append(os.path.join(drive, 'AzurLuaModLoader'))
        try:
            for name in os.listdir(drive):
                if _looks_like_loader(name):
                    out.append(os.path.join(drive, name))
        except Exception:
            pass
    seen = set()
    result = []
    for p in out:
        try:
            key = os.path.normcase(os.path.abspath(p))
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        try:
            if os.path.isdir(p):
                result.append(os.path.abspath(p))
        except Exception:
            continue
    return result


def _root_score(root):
    """AzurLua 安装根的可信度打分；0 表示不像。"""
    score = 0
    if os.path.isdir(os.path.join(root, 'state', 'kibo.hudrange')):
        score += 8      # 数据目录已经在 → 基本可以确定
    if os.path.isfile(os.path.join(root, 'enabled.ini')):
        score += 4      # 加载器开关文件
    if os.path.isfile(os.path.join(root, 'config', 'kibo.hudrange.ini')):
        score += 2      # 这个 mod 的配置文件
    if os.path.isdir(os.path.join(root, 'mods')):
        score += 1
    if os.path.isdir(os.path.join(root, 'state')):
        score += 1
    return score


def find_loader_roots():
    """自动探测 AzurLua 安装根，返回 [(score, root)]，按可信度降序。

    同分时比数据目录的新鲜度（多份安装时挑还在用的那份）。
    """
    found = []
    for d in _candidate_dirs():
        try:
            s = _root_score(d)
        except Exception:
            continue
        if s >= 2:
            found.append((s, d))
    found.sort(key=lambda kv: (-kv[0], -_leaf_mtime(kv[1]), kv[1]))
    return found


def _leaf_mtime(root):
    """数据目录的修改时间，用于多安装时排序（读不到当 0）。"""
    try:
        return os.path.getmtime(os.path.join(root, 'state', 'kibo.hudrange'))
    except Exception:
        return 0.0


def normalize_state_dir(path):
    """把用户/配置给的任意层级路径归一成 <root>\\state\\kibo.hudrange。

    接受：AzurLua 根 / <root>\\state / <root>\\state\\kibo.hudrange /
    任意包含 kibo.hudrange 子目录的路径。识别不了返回 ''。
    """
    if not path:
        return ''
    try:
        p = os.path.abspath(os.path.expanduser(str(path).strip().strip('"')))
    except Exception:
        return ''
    if not p:
        return ''
    name = os.path.basename(p).lower()
    if name == 'kibo.hudrange':
        return p
    leaf = os.path.join(p, 'state', 'kibo.hudrange')
    if os.path.isdir(leaf):
        return leaf
    if name == 'state':
        # 选的是 <root>\state：有 kibo.hudrange 子目录就用它，
        # 否则这个目录本身就是状态目录（例如 KIBO_STATE 指向脱敏样本目录）
        sub = os.path.join(p, 'kibo.hudrange')
        return sub if os.path.isdir(sub) else p
    sub = os.path.join(p, 'kibo.hudrange')
    if os.path.isdir(sub):
        return sub
    # 选的是 AzurLua 根，但数据目录还没被 mod 建出来
    if os.path.isfile(os.path.join(p, 'enabled.ini')) or os.path.isdir(os.path.join(p, 'mods')):
        return leaf
    return ''


def _ini_from_state(state_dir):
    """由 <root>\\state\\kibo.hudrange 反推 ini 与安装根。"""
    try:
        leaf = os.path.abspath(state_dir)
    except Exception:
        return '', ''
    root = os.path.dirname(os.path.dirname(leaf))
    return os.path.join(root, 'config', 'kibo.hudrange.ini'), root


def resolve_paths():
    """重算 STATE / INI_PATH / AZURUA_ROOT（进程内可反复调用）。"""
    global STATE, INI_PATH, AZURUA_ROOT, STATE_SOURCE, PATH_ROOTS
    env = os.environ.get('KIBO_STATE', '').strip()
    env_ini = os.environ.get('KIBO_INI', '').strip()
    cfg = read_user_config()
    raw_cfg = cfg.get('state_dir') if isinstance(cfg.get('state_dir'), str) else ''
    cfg_state = normalize_state_dir(raw_cfg) if raw_cfg.strip() else ''

    state = ''
    source = ''
    root = ''
    if _STATE_OVERRIDE:
        state, source = _STATE_OVERRIDE, 'local'
    if not state and env:
        state, source = normalize_state_dir(env) or env, 'env'
    if not state and cfg_state and os.path.isdir(cfg_state):
        state, source = cfg_state, 'config'

    PATH_ROOTS = []
    if not state:
        roots = find_loader_roots()
        PATH_ROOTS = roots
        for _score, r in roots:
            leaf = os.path.join(r, 'state', 'kibo.hudrange')
            if os.path.isdir(leaf):
                state, source, root = leaf, 'auto', r
                break
        if not state and cfg_state:
            # 配置里的数据目录还没建出来，但它的 AzurLua 根在 → 采纳这个位置
            _ini, r2 = _ini_from_state(cfg_state)
            if os.path.isfile(os.path.join(r2, 'enabled.ini')) or \
                    os.path.isdir(os.path.join(r2, 'mods')):
                state, source, root = cfg_state, 'config-missing', r2
        if not state and roots:
            _score, r = roots[0]
            state = os.path.join(r, 'state', 'kibo.hudrange')
            source, root = 'auto-missing', r

    ini = env_ini
    if not ini and state:
        ini, r3 = _ini_from_state(state)
        root = root or r3
    if not ini and root:
        ini = os.path.join(root, 'config', 'kibo.hudrange.ini')

    STATE, INI_PATH = state, ini
    AZURUA_ROOT, STATE_SOURCE = root, source
    return {'state': STATE, 'ini': INI_PATH, 'root': AZURUA_ROOT, 'source': STATE_SOURCE}


_SOURCE_LABEL = {
    'env': '环境变量 KIBO_STATE',
    'config': 'server-config.json',
    'config-missing': 'server-config.json（目录待 mod 创建）',
    'auto': '自动探测',
    'auto-missing': '自动探测（目录待 mod 创建）',
    'local': '本次选择',
}


def state_health():
    """状态目录健康度 → (level, code, detail)。

    level: 'ok' 正常 / 'missing' 完全没找到 / 'leaf-missing' 有位置但目录还没生成
    detail: leaf-missing 时返回真实存在的 AzurLua 根；返回 '' 说明只知道一个
            还不存在的路径（此时界面用 STATE 自己拼提示）。
    """
    if not STATE:
        return 'missing', 'E-101', ''
    if not os.path.isdir(STATE):
        if AZURUA_ROOT and os.path.isdir(AZURUA_ROOT):
            return 'leaf-missing', 'E-105', AZURUA_ROOT
        return 'leaf-missing', 'E-105', ''
    return 'ok', '', ''


def state_file(name):
    """状态目录下的文件路径；没解析到目录时返回 ''（调用方必须判空）。"""
    if not STATE:
        return ''
    return os.path.join(STATE, name)


def ini_ready():
    """写 mod 配置前的前置检查 → (ok, code, 说明)。

    文件/目录不存在时立刻返回 E-309，不再走 8 次重试 + PowerShell 兜底
    （那条路对「文件不存在」100% 无效，只会把界面卡住 5 秒再吐乱码）。
    """
    if not INI_PATH:
        return False, 'E-309', '没找到 AzurLua 的 mod 配置文件（config\\kibo.hudrange.ini）'
    folder = os.path.dirname(INI_PATH)
    if folder and not os.path.isdir(folder):
        return False, 'E-309', 'mod 配置目录不存在：%s（应包含 kibo.hudrange.ini）' % folder
    if not os.path.isfile(INI_PATH):
        return False, 'E-309', 'mod 配置文件不存在：%s' % INI_PATH
    return True, '', ''


def set_state_dir(path):
    """用户手选 AzurLua 目录：归一 → 记住 → 写配置 → 重解析。

    返回 (ok, code, detail)；detail 是最终采用的状态目录或失败原因。
    """
    global _STATE_OVERRIDE
    leaf = normalize_state_dir(path)
    if not leaf:
        return False, 'E-101', ('这个目录不像 AzurLua：没找到 enabled.ini、mods 或 '
                                'state\\kibo.hudrange')
    _STATE_OVERRIDE = leaf
    resolve_paths()
    ok, err, cfg = write_user_config({'state_dir': leaf})
    if not ok:
        return True, 'E-106', '已临时切换，但写入 %s 失败（重启后需要重新选）：%s' % (
            CONFIG_NAME, err)
    return True, '', leaf


def path_report():
    """给用户看的路径诊断（E-101 对话框用）。"""
    lines = []
    if STATE:
        lines.append('数据目录：%s（%s）' % (STATE, _SOURCE_LABEL.get(STATE_SOURCE, STATE_SOURCE)))
    else:
        lines.append('数据目录：未找到')
    if INI_PATH:
        lines.append('mod 配置：%s%s' % (INI_PATH, '' if os.path.isfile(INI_PATH) else '（不存在）'))
    if PATH_ROOTS:
        lines.append('自动探测命中：' + '、'.join(r for _s, r in PATH_ROOTS[:4]))
    else:
        lines.append('自动探测命中：无')
    return '\n'.join(lines)


resolve_paths()
REFRESH_MS = 300
# ---- 宝箱「已不存在」判定（GUI 侧补 mod 的盲区）----
# mod 只能发现「本会话见过、后来又消失」的点位；第一次走近时就已经没了的点位
# （在别的机器/别的时段开的）它完全没有记忆。GUI 用同一条证据链补上：
# 快照有效 + 玩家在 CHEST_GONE_RADIUS 内 + 连续 CHEST_GONE_ROUNDS 轮不在实时列表。
CHEST_GONE_RADIUS = 20.0
CHEST_GONE_ROUNDS = 3
# ---- 建库（扫描）参数 ----
SCAN_EST_SECONDS = 25.0   # 进度条估算时长（mod 侧实测约 20~25 秒）
SCAN_TIMEOUT = 60.0       # 等待 scan-done 的上限
SCAN_POLL_MS = 1000       # 等待态轮询间隔（after，不 sleep）

# ---- 视觉风格 ----
BG = '#0a0c10'
BG_FIELD = '#12161d'
BG_BTN = '#1a1f28'
FG_GOLD = '#f0c85a'
FG_GREEN = '#9fe0a0'
FG_BLUE = '#78b4f0'
FG_DIM = '#888888'
FG_WARN = '#e07a7a'

FONT = ('Microsoft YaHei UI', 9)
FONT_S = ('Microsoft YaHei UI', 8)
FONT_B = ('Microsoft YaHei UI', 10, 'bold')

# 交互物区只显示蛋（E）；采集 / 攻击采集不再显示
KIND_ORDER = ('E',)
# 交互动作类型 → 中文短名
# 契约 §3：E=EggTakeup 蛋（S=SimpleCollection / H=HitCollection 已停用，解析时跳过）
KIND_LABEL = {'E': '蛋'}

# 地图 id → 真名（内置默认表；map-labels.json 缺失 / 缺 key 时兜底）
MAP_NAMES = {'100': '新芽山谷', '101': '弗利斯城邦', '200': '夏露露村', '701': '家园'}
# 旧版地图字母别名（A/B/C…），读到时不覆盖内置真名
LEGACY_MAP_LETTER = re.compile(r'^[A-Z]+[0-9]*$')

MAX_KIBO_FULL = 4      # 奇波 ≤4 只：全部显示
MAX_KIBO_DETAIL = 3    # 奇波 >4 只：只显示距离最近的 3 只详情
MAX_ITEM_ROWS = 3      # 单一 sId 类别的明细条数
MAX_SID_GROUPS = 6     # 多 sId 类别的分组条数
MAX_EGG_ROWS = 4       # 蛋表最多显示行数（与 GUI 实际行数一致，其余折叠为「…另有 N 个」）
EGG_CACHE_SECONDS = 1.5  # eggs.json 缓存时长（避免每帧解析大文件）
DEFAULT_ALPHA = 0.88

# ---- 接管 radar 的 known / 蛋拾取维护 ----
KNOWN_CYCLE_HOUR = 4       # 奇波每天 04:00 刷新（跨周期历史作废）
KNOWN_KEEP_HOURS = 2       # 已废弃：记忆表 seen 只在切图时刷新，按小时兜底会误删
KNOWN_SAVE_SECONDS = 2.0   # known.json 写盘节流
EGG_PICK_DIST = 10         # 蛋的「靠近」判定半径（保留给旧数据兼容）
EGG_SYNC_SECONDS = 1.0     # eggs.txt 每秒检查一次

# 「被捕捉 / 被拾取」的逐条删除条件：
#   主控角色先靠近到 CAPTURE_RADIUS 米以内，并在该范围内连续停留 CAPTURE_DWELL_SEC 秒，
#   之后该目标从当帧列表消失，才判定为「已被抓走 / 已捡走」并删掉记忆。
# 只靠 minD 会把「路过」误判成「抓了」；补上停留时长后，路过不计数、站着交互才计数。
CAPTURE_RADIUS = 10.0      # 米
CAPTURE_DWELL_SEC = 2.0    # 秒（连续，离开半径即清零）

# 「靠近过」判定半径：比 CAPTURE_RADIUS 宽，用来记住「玩家曾经走到目标附近」。
# 为什么不直接用 minD <= CAPTURE_RADIUS：实测玩家清理特殊奇波时可能站在 11~15 米外
# （交互距离比捕捉判定宽），用 10 米会漏掉真实清理动作。
NEAR_RADIUS = 20.0         # 米

# 目标从 targets 消失后，连续这么多秒都不在才认定「已清理」，防 tips 抖动误删。
GONE_GRACE_SEC = 3.0       # 秒

# 心跳阈值。mod 每 2 秒写一次 heartbeat.txt，超过 6 秒没更新 = 不在线。
# 判活只能看它；状态文件的 #updated 在正文不变时不推进，不能用来判活。
HEARTBEAT_MAX_AGE = 6.0    # 秒

NUM_RE = re.compile(r'-?\d+(?:\.\d+)?')


# --------------------------------------------------------------------------
# 基础读取（全部吞异常）
# --------------------------------------------------------------------------
def read_text(name):
    path = state_file(name)
    if not path:
        return ''
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return f.read()
    except Exception:
        return ''


def parse_floats(text):
    out = []
    for tok in NUM_RE.findall(text or ''):
        try:
            out.append(float(tok))
        except Exception:
            pass
    return out


def read_player():
    """返回 (x, z, y)；读不到则 (None, None, None)。

    优先 player.txt 第 1 行（玩家 x,z,y），
    否则回退 radar.txt 第 1 行「我 (x,z) ... y=...」。
    """
    try:
        for line in read_text('player.txt').splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            nums = parse_floats(s)
            if len(nums) >= 2:
                y = nums[2] if len(nums) >= 3 else None
                return nums[0], nums[1], y
            break
    except Exception:
        pass

    try:
        for line in read_text('radar.txt').splitlines():
            s = line.strip()
            if not s:
                continue
            if not s.startswith('我'):
                break
            m = re.search(r'\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)', s)
            if not m:
                break
            y = None
            my = re.search(r'y\s*=\s*(-?\d+(?:\.\d+)?)', s)
            if my:
                y = float(my.group(1))
            return float(m.group(1)), float(m.group(2)), y
    except Exception:
        pass
    return None, None, None


def read_kibos(with_meta=False):
    """解析 targets.txt → (acct, mapid, rows[, meta])；rows 元素为 (id, x, y, z)。

    ``with_meta=True`` 时多返回一个 dict，用来区分「合法的空列表」和「读取失败/格式不完整」：

    | meta 字段 | 含义 |
    | --- | --- |
    | ``ok`` | True 表示这是一份可采信的完整快照（有 session/cycle 头且没有坏行） |
    | ``error`` | ok=False 时的原因，直接给人看 |
    | ``has_session`` / ``has_cycle`` | 是否带 1.3+ 的元数据头 |
    | ``data_lines`` / ``bad_lines`` | 数据行数 / 解析失败的行数 |

    为什么不能直接 ``read_text``：``read_text`` 读不到时返回空字符串，
    于是「文件不存在」「IO 失败」「合法空快照」三者无法区分——而删除奇波记忆
    恰恰必须依赖这个区分（否则 targets 读失败会被当成「目标都没了」）。
    """
    acct, mapid = '0', '0'
    rows = []
    meta = {'ok': False, 'error': '', 'has_session': False, 'has_cycle': False,
            'data_lines': 0, 'bad_lines': 0}

    def _done():
        if with_meta:
            return acct, mapid, rows, meta
        return acct, mapid, rows

    path = state_file('targets.txt')
    if not path:
        meta['error'] = '找不到 targets.txt'
        return _done()
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except Exception as e:
        meta['error'] = '%s: %s' % (type(e).__name__, e)
        return _done()

    if not text.strip():
        meta['error'] = 'targets.txt 是空文件'
        return _done()

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('#'):
            m = re.match(r'#session=(\S+)', s)
            if m:
                meta['has_session'] = True
                meta['session'] = m.group(1)
                continue
            m = re.match(r'#cycle=(\S+)', s)
            if m:
                meta['has_cycle'] = True
                meta['cycle'] = m.group(1)
                continue
            m = re.match(r'#acct=(\S+)', s)
            if m:
                acct = m.group(1)
                continue
            m = re.match(r'#map=(\S+)', s)
            if m:
                mapid = m.group(1)
                continue
            continue
        parts = s.split(',')
        if len(parts) < 4:
            meta['bad_lines'] += 1
            continue
        try:
            kid = int(float(parts[0]))
            kx = float(parts[1])
            ky = float(parts[2])
            kz = float(parts[3])
        except Exception:
            meta['bad_lines'] += 1
            continue
        rows.append((kid, kx, ky, kz))
        meta['data_lines'] += 1

    if meta['bad_lines'] > 0:
        meta['error'] = 'targets.txt 有 %d 行无法解析' % meta['bad_lines']
    elif not (meta['has_session'] or meta['has_cycle']):
        meta['error'] = 'targets.txt 缺少 #session/#cycle 头，不能确认是完整快照'
    else:
        meta['ok'] = True
    return _done()


def read_chests_snapshot(name='chests.txt', with_spawner=False, now=None):
    """把宝箱类文件读成**结构化快照**，而不是静默折叠成空列表。

    返回 dict：

    ``ok``         文件可读、头行合法、所有数据行都能解析
    ``rows``       ``[(id, x, z)]`` 或带 spawner
    ``bad_lines``  解析失败 / 头行出现在正文之后的行数
    ``session`` / ``acct`` / ``map`` / ``cycle`` / ``snapshot``   头行原值
    ``updated``    ``#updated`` 的数值（没有则 None）
    ``age``        ``#updated`` 距今秒数
    ``error``      ``ok=False`` 的原因

    ``ok`` 只说明「文件本身可信」；是否属于当前账号/地图/会话，
    还要再走 :func:`chests_snapshot_usable`。
    """
    path = state_file(name)
    out = {'ok': False, 'rows': [], 'bad_lines': 0, 'session': '', 'acct': '',
           'map': '', 'cycle': '', 'updated': None, 'snapshot': '',
           'age': None, 'error': ''}
    if not path:
        out['error'] = '没有可用的状态目录'
        return out
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except FileNotFoundError:
        out['error'] = '文件不存在'
        return out
    except Exception as exc:
        out['error'] = '读取失败：%s' % exc
        return out

    rows = []
    seen = set()
    meta = {}
    body_started = False
    for line in text.splitlines():
        t = line.strip()
        if not t:
            continue
        if t.startswith('#'):
            if body_started:
                out['bad_lines'] += 1      # 头行夹在正文里 → 文件不干净
                continue
            body = t[1:]
            if '=' in body:
                k, v = body.split('=', 1)
                meta[k.strip()] = v.strip()
            continue
        body_started = True
        parts = [p.strip() for p in t.split(',')]
        if len(parts) < 3:
            out['bad_lines'] += 1
            continue
        try:
            chest_id = int(float(parts[0]))
            x = float(parts[1])
            z = float(parts[2])
        except Exception:
            out['bad_lines'] += 1
            continue
        key = '%.1f,%.1f' % (x, z)
        if key in seen:
            continue
        seen.add(key)
        if with_spawner:
            try:
                sp = int(float(parts[3]))
            except Exception:
                sp = 0
            rows.append((chest_id, x, z, sp))
        else:
            rows.append((chest_id, x, z))

    out['rows'] = rows
    out['session'] = str(meta.get('session') or '')
    out['acct'] = str(meta.get('acct') or '')
    out['map'] = str(meta.get('map') or '')
    out['cycle'] = str(meta.get('cycle') or '')
    out['snapshot'] = str(meta.get('snapshot') or '')
    if 'updated' in meta:
        try:
            out['updated'] = float(meta['updated'])
        except Exception:
            out['updated'] = None
    if out['updated'] is not None:
        out['age'] = max(0.0, float(now or time.time()) - out['updated'])
    if out['bad_lines']:
        out['error'] = '%d 行无法解析' % out['bad_lines']
        return out
    out['ok'] = True
    return out


def chests_snapshot_usable(snap, acct, mapid, session=None, now=None,
                           require_snapshot=True, max_age=None):
    """一份宝箱快照能不能当「当前实时缺席证据」→ ``(usable, reason)``。

    **fail-closed**：任何一项不确定都返回 False。调用方据此清空缺席计数、
    不写 opened —— 宁可这一轮不撤点，也不能把「没拿到数据」当成「箱子没了」。
    """
    if not isinstance(snap, dict):
        return False, '没有快照'
    if not snap.get('ok'):
        return False, snap.get('error') or '文件不可用'
    if snap.get('bad_lines'):
        return False, '有无法解析的数据行'
    if require_snapshot and str(snap.get('snapshot') or '') != 'valid':
        return False, '缺少 #snapshot=valid'
    if snap.get('updated') is None:
        return False, '缺少 #updated'
    age = snap.get('age')
    limit = SNAPSHOT_MAX_AGE if max_age is None else float(max_age)
    if age is None or age > limit:
        return False, '#updated 已过期'
    a = _norm_token(acct)
    m = _norm_token(mapid)
    if not a or not m:
        return False, '当前账号/地图未知'
    if str(snap.get('acct') or '') != a:
        return False, '账号不一致'
    if str(snap.get('map') or '') != m:
        return False, '地图不一致'
    sess = str(session or '')
    snap_sess = str(snap.get('session') or '')
    if require_snapshot and not snap_sess:
        return False, '缺少 #session'
    if sess and snap_sess and snap_sess != sess:
        return False, '会话不一致'
    return True, ''


def chest_gone_evidence(live_snap, acct, mapid, heartbeat, snapshot_state,
                        snapshot_meta=None, now=None):
    """「可以据此判宝箱已消失」的完整证据链 → ``(usable, reason)``。

    这是 GUI 每轮轮询的实际判断入口，抽出来是为了能离线回归。

    必须具备（缺一不可，否则 fail-closed）：

      1. 全局 ``snapshot.txt`` 是 ``valid``（枚举成功）；
      2. ``heartbeat.txt`` 存在、在 ``HEARTBEAT_MAX_AGE`` 内、``state=world``
         —— 游戏退出/加载/回标题时 heartbeat 会停或不是 world，
         此时文件可能还停在窗口内，绝不能当成「当前采集仍可信」；
      3. heartbeat 的 session 存在，且 acct / map 与当前上下文一致；
      4. ``snapshot.txt`` 的 session 与 heartbeat 一致；
      5. ``chests.txt`` 整份可信（可读 / 无坏行 / #snapshot=valid /
         #updated 未过期 / 账号地图会话都与当前一致）。

    任何一条不满足都返回 False —— 调用方必须清空缺席计数、不写 opened。
    """
    if str(snapshot_state or '') != 'valid':
        return False, '采集状态=%s' % (snapshot_state or '?')

    hb = heartbeat if isinstance(heartbeat, dict) else {}
    if not hb:
        return False, '缺少 heartbeat（无法确认游戏在线）'
    if heartbeat_fresh(hb, HEARTBEAT_MAX_AGE, now) is not True:
        return False, 'heartbeat 已超时'
    if str(hb.get('state') or '').strip().lower() != 'world':
        return False, '游戏状态=%s（不在世界）' % (hb.get('state') or '?')
    hb_sess = str(hb.get('session') or '')
    if not hb_sess:
        return False, 'heartbeat 缺 session'

    a = _norm_token(acct)
    m = _norm_token(mapid)
    hb_acct = _norm_token(hb.get('acct'))
    hb_map = _norm_token(hb.get('map'))
    if hb_acct and a and hb_acct != a:
        return False, 'heartbeat 账号与当前不一致'
    if hb_map and m and hb_map != m:
        return False, 'heartbeat 地图与当前不一致'

    if isinstance(snapshot_meta, dict):
        s_sess = str(snapshot_meta.get('session') or '')
        if s_sess and s_sess != hb_sess:
            return False, 'snapshot 会话与 heartbeat 不一致'

    return chests_snapshot_usable(live_snap, acct, mapid, hb_sess, now=now)


def read_chests(name='chests.txt', with_spawner=False):
    """解析紫色宝箱快照，返回 [(id, x, z)] 或 [(id, x, z, spawner)]。

    `chests.txt`     = 当前 AOI 内加载着的宝箱（实时，每 0.25 秒刷新）
    `scan-chests.txt`= 扫描建库得到的全图清单（带 spawner 列，这里忽略）
    两处格式前 3 列一致：`id,x,z`。刷新时间刻意不记录——刷新由服务端驱动。
    """
    rows = []
    seen = set()
    try:
        for line in read_text(name).splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            parts = [p.strip() for p in s.split(',')]
            if len(parts) < 3:
                continue
            try:
                chest_id = int(float(parts[0]))
                x = float(parts[1])
                z = float(parts[2])
            except Exception:
                continue
            key = '%.1f,%.1f' % (x, z)
            if key in seen:
                continue
            seen.add(key)
            if with_spawner:
                spawner = 0
                if len(parts) > 3:
                    try:
                        spawner = int(float(parts[3]))
                    except Exception:
                        spawner = 0
                rows.append((chest_id, x, z, spawner))
            else:
                rows.append((chest_id, x, z))
    except Exception:
        pass
    return rows


# mod 的 write_snapshot 只在「状态变化」或「每 5 秒」写一次，
# 新鲜度阈值必须留 2 倍余量；设 6 秒会卡在边界上，
# GUI 每 0.3 秒轮询就会间歇报「采集状态=invalid（已 N 秒未更新）」。
# 删除判定本身安全（invalid 只暂停、不误删），但提示会误导用户。
SNAPSHOT_MAX_AGE = 10.0


def read_snapshot(now=None):
    """读 `snapshot.txt` → ``(state, reason, age)``。

    ``state`` 取值 ``valid`` / ``partial`` / ``invalid`` / ``missing``；
    ``age`` 是 ``#updated`` 距今的秒数（``None`` 表示文件里没有该头行）。

    **为什么需要这个文件**（复审第 3 轮 P1）：`eggs.txt` / `chests.txt` 在采集
    无效时不会被重写（保留上一份有效内容），读方只看正文分不清「此刻真的没有
    目标」和「根本没采到」。mod 每 5 秒声明一次当前状态，这里据此把关。

    1.9 起多一个 ``partial``：枚举撞上 20000 上限被截断。它代表「数据能用、
    但不完整」，**同样不允许**用于缺席推断——调用方只应把 ``valid`` 当可用。

    缺失 / 没有 ``#updated`` / 超过 ``SNAPSHOT_MAX_AGE`` 一律按 ``invalid`` 处理
    —— 「拿不到声明」不能当成「采集正常」，这是 fail-closed。
    """
    if now is None:
        now = time.time()
    text = read_text('snapshot.txt')
    if not text or not text.strip():
        return 'missing', '没有 snapshot.txt（旧版 mod？）', None
    state = ''
    reason = ''
    age = None
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('#updated='):
            try:
                age = max(0.0, now - float(s.split('=', 1)[1]))
            except Exception:
                age = None
            continue
        if s.startswith('#'):
            continue
        if s.startswith('state='):
            state = s.split('=', 1)[1].strip().lower()
        elif s.startswith('reason='):
            reason = s.split('=', 1)[1].strip()
    if state not in ('valid', 'partial', 'invalid'):
        return 'missing', 'snapshot.txt 没有 state 行', age
    if age is None:
        return 'invalid', 'snapshot.txt 缺 #updated', None
    if age > SNAPSHOT_MAX_AGE:
        return 'invalid', 'snapshot.txt 已 %.0f 秒未更新' % age, age
    return state, reason, age


CHESTS_OPENED_NAME = 'chests-opened.json'


def chests_opened_path():
    return state_file(CHESTS_OPENED_NAME)


def load_chests_opened():
    """读「已开启宝箱」持久表：{ "acct|map|id": 1 }。损坏时返回空表（不抛）。"""
    path = chests_opened_path()
    if not path:
        return {}
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_chests_opened(data):
    """原子写回；失败只返回 False（这份表丢了只会让已开点位重新出现，不会误删）。"""
    path = chests_opened_path()
    if not path:
        return False
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def backup_chests_opened(suffix='bak-nocycle'):
    """把当前 chests-opened.json 复制一份（迁移/清理前留底）。失败返回 None。"""
    path = chests_opened_path()
    if not path or not os.path.exists(path):
        return None
    dst = path + '.' + suffix
    try:
        shutil.copy2(path, dst)
        return dst
    except Exception:
        return None


def near_gone_chests(index_pts, live_coords, opened_coords, px, pz, miss,
                     rounds=None, radius=None):
    """宝箱「玩家走到 20 米内、连续几轮都不在实时列表」→ 判为已消失。

    这是 GUI 侧用来补 mod 盲区的：mod 的 `track()` 只能发现「本会话见过、后来又消失」，
    如果第一次走近时它就已经没了（在别的机器/别的时段开的），mod 根本没有它的记忆。

    - ``index_pts``     ``[(id, x, z, seen)]``（来自 :func:`chest_index_points`）
    - ``live_coords``   实时快照里的坐标集合 ``{"x,z"}``
    - ``opened_coords`` 已经撤掉的坐标集合 ``{"x,z"}``
    - ``miss``          ``{coord: 连续缺失轮数}``，**原地更新**
    返回本轮应判为已消失的 ``[(id, x, z)]``（调用方写入开启表）。
    """
    rounds = CHEST_GONE_ROUNDS if rounds is None else rounds
    radius = CHEST_GONE_RADIUS if radius is None else radius
    gone = []
    if px is None or pz is None:
        return gone
    for cid, cx, cz, _seen in index_pts or ():
        k = "%.1f,%.1f" % (cx, cz)
        if k in live_coords or k in opened_coords:
            miss.pop(k, None)
            continue
        if math.hypot(cx - px, cz - pz) > radius:
            miss.pop(k, None)
            continue
        n = miss.get(k, 0) + 1
        miss[k] = n
        if n >= rounds:
            miss.pop(k, None)
            gone.append((cid, cx, cz))
    return gone


def merge_chests_opened(data, acct, mapid, from_rows, visible_coords):
    """把 mod 本会话发现的已开启并入持久表，并把「此刻真的加载着」的坐标移出。

    **键 = `acct|map|x,z`**（2.1 去掉了 2.0 的周期段）：宝箱是**玩家个人浮动刷新**——
    开启后经过游戏自己设定的时间才回来，不同箱子时点不同，**不绑定每日 04:00**。
    所以开启状态不能随世界周期重置；它只在「后续扫描/实时又看到这个箱子」时撤销。

    - ``from_rows``       mod 的 chests-opened.txt 解析结果 [(id, x, z)]
    - ``visible_coords``  当前 AOI / 本次扫描里实际看到的宝箱坐标集合 {"x,z"}
    """
    a = _norm_token(acct)
    m = _norm_token(mapid)
    if not a or not m or a == '0' or m == '0':
        return False
    prefix = '%s|%s|' % (a, m)
    changed = False
    for row in from_rows or ():
        try:
            _cid, x, z = row[0], float(row[1]), float(row[2])
        except Exception:
            continue
        k = '%s%.1f,%.1f' % (prefix, x, z)
        if k not in data:
            data[k] = 1
            changed = True
    for coord in visible_coords or ():
        k = prefix + str(coord)
        if k in data:
            data.pop(k, None)
            changed = True
    return changed


def migrate_cycle_keyed_opened(data):
    """把 2.0 期间写下的 `acct|map|cycle|x,z` 转成 `acct|map|x,z`。

    2.0 按每日周期隔离开启状态是错的（宝箱不绑定每日刷新），带周期段的键会让
    同一个箱子在周期切换后变成两条记录、并且新周期「忘记」已经开过。返回迁移条数。
    """
    moved = 0
    for k in list(data.keys()):
        if not isinstance(k, str):
            continue
        parts = k.split('|')
        if len(parts) != 4:
            continue
        acct_s, map_s, cyc, coord = parts
        if len(cyc) != 8 or not cyc.isdigit() or ',' not in coord:
            continue
        data.pop(k, None)
        nk = '%s|%s|%s' % (acct_s, map_s, coord)
        if nk not in data:
            data[nk] = 1
        moved += 1
    return moved


def prune_old_cycles(data, acct, mapid, keep_cycle):
    """**已停用**（2.1）。宝箱不按每日周期重置，这里保留空实现避免旧调用方崩。

    真正的「重新出现」由 :func:`merge_chests_opened` 的 ``visible_coords`` 完成。
    """
    return 0


def migrate_legacy_opened(data):
    """清掉更早版本里「按 id」的键（`acct|map|id`），它们无法对应到任何坐标点位。"""
    drop = []
    for k in list(data.keys()):
        if not isinstance(k, str):
            continue
        parts = k.split('|')
        if len(parts) != 3:
            continue
        if ',' not in parts[2] and parts[2].isdigit():
            drop.append(k)
    for k in drop:
        data.pop(k, None)
    return len(drop)


def chests_opened_coords(acct, mapid):
    """给地图/界面用：当前账号+地图下已开启宝箱的坐标集合（"x,z"）。

    不带周期（2.1）：开启状态一直有效，直到后续扫描/实时**再次发现**该点位。
    """
    a = _norm_token(acct)
    m = _norm_token(mapid)
    if not a or not m:
        return set()
    prefix = '%s|%s|' % (a, m)
    out = set()
    for k in load_chests_opened():
        if isinstance(k, str) and k.startswith(prefix):
            tail = k[len(prefix):]
            if ',' in tail:          # 只认坐标键，兼容残留的 id 键
                out.add(tail)
    return out


CHEST_INDEX_NAME = 'chest-index.json'


def chest_index_path():
    return state_file(CHEST_INDEX_NAME)


def load_chest_index():
    """读「全图宝箱点位索引」：{ "acct|map|x,z": {"id":,"x":,"z":,"spawner":,"seen":} }。

    为什么要这份文件（复审 P2-3）：全图点位并集原本只存在 Lua 进程的
    ``chestScan.mem`` 里，而 AzurLua 只给 ``ctx.write_state``、没有读 state 的接口，
    mod 重启后无法恢复。于是「多次扫描累积」的承诺活不过一次重启：远处只在
    局部扫描里出现过的点位会从地图和建库清单里消失。

    这里由 GUI 负责持久化，按坐标做键（同 BUG-062：WorldMapId 每次登录都会变）。
    损坏或缺失时返回空表，不影响启动。
    """
    path = chest_index_path()
    if not path:
        return {}
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_chest_index(data):
    """原子写回；失败只返回 False（这份表丢了只影响「跨重启仍显示远处点位」）。"""
    path = chest_index_path()
    if not path:
        return False
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def merge_chest_index(data, acct, mapid, rows, now=None):
    """把一次扫描的宝箱点位并入索引。同坐标**覆盖为最新 id**（id 会变，坐标不会）。

    - ``rows`` 可以是 ``[(id,x,z)]`` 或带 spawner 的 ``[(id,x,z,spawner)]``
    - 返回是否有变化（调用方据此决定是否落盘）
    """
    a = _norm_token(acct)
    m = _norm_token(mapid)
    if not a or not m or a == '0' or m == '0':
        return False
    prefix = '%s|%s|' % (a, m)
    stamp = int(now if now is not None else time.time())
    changed = False
    for row in rows or ():
        try:
            cid = int(float(row[0]))
            x = float(row[1])
            z = float(row[2])
        except Exception:
            continue
        spawner = 0
        if len(row) > 3:
            try:
                spawner = int(float(row[3]))
            except Exception:
                spawner = 0
        k = '%s%.1f,%.1f' % (prefix, x, z)
        old = data.get(k)
        rec = {'id': cid, 'x': round(x, 1), 'z': round(z, 1),
               'spawner': spawner, 'seen': stamp}
        if not isinstance(old, dict):
            data[k] = rec
            changed = True
            continue
        if int(old.get('id') or 0) != cid or int(old.get('spawner') or 0) != spawner:
            data[k] = rec
            changed = True
        else:
            old['seen'] = stamp
    return changed


def cycle_start_ts(cycle=None):
    """某个世界刷新周期开始的时刻（该日 04:00 UTC+8）→ unix 秒。

    cycle 为空或格式不对时返回 None（调用方不得据此判断「本周期」）。
    """
    cyc = str(cycle or '').strip()
    if not re.match(r'^\d{8}$', cyc):
        return None
    try:
        base = datetime(int(cyc[:4]), int(cyc[4:6]), int(cyc[6:]),
                        4, 0, tzinfo=timezone(timedelta(hours=8)))
        return base.timestamp()
    except Exception:
        return None


def chest_index_points(acct, mapid, with_seen=False):
    """给面板/地图用：当前账号+地图下已发现的全图点位。

    默认 ``[(id, x, z)]``；``with_seen=True`` 时返回 ``[(id, x, z, seen)]``，
    ``seen`` 是最近一次观察到它的 unix 秒（缺失为 0）。
    调用方用它区分「本周期确认过」和「只在以前发现过」。
    """
    a = _norm_token(acct)
    m = _norm_token(mapid)
    if not a or not m:
        return []
    prefix = '%s|%s|' % (a, m)
    out = []
    for k, rec in load_chest_index().items():
        if not (isinstance(k, str) and k.startswith(prefix)):
            continue
        if not isinstance(rec, dict):
            continue
        try:
            seen = int(float(rec.get('seen') or 0))
        except Exception:
            seen = 0
        try:
            if with_seen:
                out.append((int(rec.get('id') or 0), float(rec['x']),
                            float(rec['z']), seen))
            else:
                out.append((int(rec.get('id') or 0), float(rec['x']), float(rec['z'])))
        except Exception:
            continue
    out.sort(key=lambda r: r[0])
    return out


def read_interacts():
    """解析 interacts.txt，兼容 5 字段（旧）与 6 字段（带 sId）。

    只保留蛋（E）；采集 / 攻击采集（S/H）行直接跳过。
    返回 [(kind, x, z, dist, dir, sid)]，sid 为 None 表示文件里没有该字段。
    """
    rows = []
    try:
        for line in read_text('interacts.txt').splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            parts = [p.strip() for p in s.split(',')]
            if len(parts) < 5:
                continue
            kind = parts[0].upper()[:1]
            if kind not in KIND_LABEL:
                continue
            try:
                x = float(parts[1])
                z = float(parts[2])
                d = float(parts[3])
            except Exception:
                continue
            dr = parts[4]
            sid = None
            if len(parts) >= 6 and parts[5] != '':
                try:
                    sid = int(float(parts[5]))
                except Exception:
                    sid = None
            rows.append((kind, x, z, d, dr, sid))
    except Exception:
        pass
    return rows


def parse_kv(text):
    """解析 key=value 行（兼容 \\r\\n、忽略空行与 # 注释）。"""
    out = {}
    for line in (text or '').splitlines():
        s = line.strip()
        if not s or s.startswith('#') or '=' not in s:
            continue
        k, v = s.split('=', 1)
        out[k.strip()] = v.strip()
    return out


def read_scan_progress():
    """scan-progress.txt → dict（phase/elapsed/eggs/units/...）。"""
    return parse_kv(read_text('scan-progress.txt'))


def read_scan_done():
    """scan-done.txt → dict（finished_at/eggs/elapsed/ok/units/acct/map）。"""
    return parse_kv(read_text('scan-done.txt'))


def read_scan_eggs_meta():
    """scan-eggs.txt → (scan_id, [(id, x, y, z)])。

    契约 1.3 起首行必须是 ``#scan_id=``，GUI 拿它和 progress/done 比对，
    不能只比蛋数量（数量相等只证明两份文件自洽，不证明结果属于本次扫描）。
    旧版文件没有该行时 scan_id 为 None。
    """
    scan_id = None
    rows = []
    try:
        for line in read_text('scan-eggs.txt').splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith('#'):
                body = s[1:]
                if '=' in body:
                    k, v = body.split('=', 1)
                    if k.strip() == 'scan_id':
                        scan_id = v.strip() or None
                continue
            parts = [p.strip() for p in s.split(',')]
            if len(parts) < 4:
                continue
            try:
                eid = int(float(parts[0]))
                x = float(parts[1])
                y = float(parts[2])
                z = float(parts[3])
            except Exception:
                continue
            rows.append((eid, x, y, z))
    except Exception:
        pass
    return scan_id, rows


def read_scan_eggs():
    """scan-eggs.txt → [(id, x, y, z)]（旧签名，内部复用 read_scan_eggs_meta）。"""
    return read_scan_eggs_meta()[1]


def load_map_labels():
    """读取 map-labels.json 并叠加内置真名；文件缺失 / 损坏时只用内置表。"""
    labels = dict(MAP_NAMES)
    path = state_file('map-labels.json')
    if not path:
        return labels
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except Exception:
        return labels
    if not isinstance(data, dict):
        return labels
    for k, v in data.items():
        key = str(k)
        val = str(v).strip() if v is not None else ''
        if not val:
            continue
        # 旧版字母别名（A/B/C…）不覆盖内置真名
        if LEGACY_MAP_LETTER.match(val) and key in MAP_NAMES:
            continue
        labels[key] = val
    return labels


def map_name(labels, mapid):
    """地图 id → 展示名：真名 > 内置真名 >「地图<id>」；不再显示 A/B/C 字母。"""
    key = str(mapid)
    if key == '0':
        return '未知地图'
    val = str(labels.get(key, '') or '').strip()
    if val and not LEGACY_MAP_LETTER.match(val):
        return val
    return MAP_NAMES.get(key) or ('地图' + key)


def compass(dx, dz):
    """+Z=北, +X=东"""
    a = math.degrees(math.atan2(dx, dz)) % 360
    dirs = ['北', '东北', '东', '东南', '南', '西南', '西', '西北']
    return dirs[int((a + 22.5) // 45) % 8]


# --------------------------------------------------------------------------
# 配置文件
# --------------------------------------------------------------------------
def app_dir():
    try:
        if getattr(sys, 'frozen', False):
            return os.path.dirname(os.path.abspath(sys.executable))
    except Exception:
        pass
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()


CONFIG_PATH = os.path.join(app_dir(), 'config.json')


def int_list(value):
    """把任意输入规整成去重的 int 列表（支持 list / 逗号分隔字符串 / 单个数字）。"""
    if isinstance(value, (list, tuple)):
        raw_items = list(value)
    elif isinstance(value, str):
        raw_items = re.split(r'[,，;；\s]+', value)
    elif isinstance(value, (int, float)):
        raw_items = [value]
    else:
        raw_items = []
    out = []
    for it in raw_items:
        try:
            n = int(float(str(it).strip()))
        except Exception:
            continue
        if n not in out:
            out.append(n)
    return out


def save_config(cfg):
    """原子写 config.json；返回是否成功。"""
    tmp = CONFIG_PATH + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, CONFIG_PATH)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def load_config():
    """读取 config.json（不存在则创建默认）；任何异常都回退默认值。

    去掉 item_sids —— 蛋库按蛋 ID 管理，sId 筛选从未接通，
    留着只会让配置里出现一个不起作用的键。
    """
    cfg = {'track': {'kibo_ids': []}}
    need_create = False
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg = data
    except FileNotFoundError:
        need_create = True
    except Exception:
        pass

    tr = cfg.get('track')
    if not isinstance(tr, dict):
        tr = {}
    tr['kibo_ids'] = int_list(tr.get('kibo_ids'))
    # 旧配置里的 item_sids 顺手清掉，并写回磁盘（只在内存里 pop 的话下次还在）
    had_legacy = 'item_sids' in tr
    tr.pop('item_sids', None)
    cfg['track'] = tr

    if need_create or had_legacy:
        save_config(cfg)
    return cfg


# --------------------------------------------------------------------------
# mod ini 读写（真实文件是 UTF-16 LE + BOM，必须原样保留编码 / 空行 / 其他键）
# --------------------------------------------------------------------------
def _detect_ini_encoding(raw):
    if raw.startswith(b'\xff\xfe'):
        return b'\xff\xfe', 'utf-16-le'
    if raw.startswith(b'\xfe\xff'):
        return b'\xfe\xff', 'utf-16-be'
    if raw.startswith(b'\xef\xbb\xbf'):
        return b'\xef\xbb\xbf', 'utf-8'
    return b'', 'utf-8'


def read_ini():
    """返回 (bom, encoding, text)；读不到抛异常（由调用方处理）。"""
    with open(INI_PATH, 'rb') as f:
        raw = f.read()
    bom, enc = _detect_ini_encoding(raw)
    return bom, enc, raw[len(bom):].decode(enc, 'replace')


def _decode_console(raw):
    """解码子进程 stderr。

    PowerShell 重定向出来的字节是控制台代码页（中文 Windows = CP936），
    按 UTF-8 硬解就是 1.0.2 弹窗里那堆 `áâ2†…`。这里先试 UTF-8，
    失败退回本地代码页，最后兜底 replace，绝不把乱码再抛给用户。
    """
    if not raw:
        return ''
    try:
        return raw.decode('utf-8')
    except Exception:
        pass
    try:
        import locale
        candidates = [locale.getpreferredencoding(False), 'gbk', 'mbcs']
    except Exception:
        candidates = ['gbk', 'mbcs']
    for enc in candidates:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode('utf-8', 'replace')


def _replace_ini_line(text, key, value):
    """只改 key 所在行的值；保留行尾、空行、注释与其他键。

    键不存在时插到 [options] 段首（无该段则追加到末尾）。
    """
    pat = re.compile(r'^([ \t]*' + re.escape(key) + r'[ \t]*=[ \t]*)'
                     r'([^\r\n]*)([\r\n]*)$', re.MULTILINE)
    if pat.search(text):
        return pat.sub(lambda m: m.group(1) + str(value) + m.group(3), text)

    eol = '\r\n' if '\r\n' in text else '\n'
    ins = '%s=%s%s' % (key, value, eol)
    m = re.search(r'^\[options\][ \t]*(?:\r\n|\n)', text, re.MULTILINE)
    if m:
        return text[:m.end()] + ins + text[m.end():]
    if text and not text.endswith(('\n', '\r')):
        text += eol
    return text + ins


def set_ini_value(key, value, retries=8):
    """把 ini 的 key 写成 value：保留原编码/BOM/格式；原子替换。

    返回 (ok, err, code)：
      ok=False 时 code 是错误码（E-309 文件不存在 / E-301 写入失败），
      err 是给人看的一句话（不含错误码前缀，界面自己拼）。

    前置检查先做：文件或目录不存在时立刻返回 E-309。这条分支以前会被
    当成「文件被占用」重试 8 次（≈5.6 秒）+ 直写 + PowerShell 兜底，
    三条路对不存在的文件全是白费——用户看到的就是卡 5 秒再弹乱码。

    临时文件用 pid 后缀：固定名字（*.kibo-tmp）会被杀软/加载器反复扫描，
    新建瞬间经常拿到瞬时的 PermissionError。重试间隔指数退避（0.15s → 1.2s）。
    """
    ok, code, why = ini_ready()
    if not ok:
        return False, why, code

    tmp = '%s.%d.kibo-tmp' % (INI_PATH, os.getpid())
    err = ''
    total = max(1, int(retries))
    for attempt in range(total):
        try:
            bom, enc, text = read_ini()
            new_text = _replace_ini_line(text, key, value)
            with open(tmp, 'wb') as f:
                f.write(bom + new_text.encode(enc))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, INI_PATH)
            return True, '', ''
        except Exception as e:
            err = '%s: %s' % (type(e).__name__, e)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            if attempt + 1 < total:
                time.sleep(min(0.15 * (1.7 ** attempt), 1.2))
    # 兜底：所有原子替换都失败时，直接覆写目标文件。
    # 某些杀软/EDR 会拦截"新建临时文件 + rename"，但允许就地写已有文件。
    try:
        bom, enc, text = read_ini()
        new_text = _replace_ini_line(text, key, value)
        with open(INI_PATH, 'r+b') as f:
            f.seek(0)
            f.truncate(0)
            f.write(bom + new_text.encode(enc))
            f.flush()
            os.fsync(f.fileno())
        return True, '', ''
    except Exception as e2:
        err = '%s（原子替换失败后直写也失败: %s: %s）' % (err, type(e2).__name__, e2)
    # 最后兜底：用 PowerShell 子进程写。打包成 exe 后对某些目录的写操作
    # 可能被环境拦截（同目录下 python 脚本可写、exe 不可写），PowerShell 通常不受影响。
    try:
        import subprocess
        safe_key = str(key).replace("'", "''")
        safe_val = str(value).replace("'", "''")
        ps = (
            "$ErrorActionPreference='Stop';"
            "$p='" + INI_PATH.replace("'", "''") + "';"
            "$t=[IO.File]::ReadAllText($p,[Text.Encoding]::Unicode);"
            "$t=$t -replace '(?m)^" + safe_key + "=[^\\r\\n]*','" + safe_key + "=" + safe_val + "';"
            "[IO.File]::WriteAllText($p,$t,(New-Object Text.UnicodeEncoding($false,$true)))"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=15,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        if proc.returncode == 0:
            return True, '', ''
        tail = ' '.join(_decode_console(proc.stderr or b'').split())[:120]
        # 把前两步的真实错误一起带回去，否则弹窗里只剩 PowerShell 这一句，
        # 看不到「原子替换 / 直写」到底为什么失败（排查时被这条盖掉过）。
        msg = '%s；PowerShell 兜底失败（返回码 %d）：%s' % (err, proc.returncode, tail)
        _log_ini_error(key, value, msg)
        return False, msg, 'E-301'
    except Exception as e3:
        err = '%s；PowerShell 兜底异常: %s: %s' % (err, type(e3).__name__, e3)
    _log_ini_error(key, value, err)
    return False, err, 'E-301'


def _log_ini_error(key, value, err):
    """写入失败时留一份带时间戳的诊断记录。

    优先写状态目录（GUI 在那里确定有写权限，eggs.json 就写在那）；
    状态目录不可用时退回临时目录。
    """
    line = '[%s] key=%s value=%s\n  INI_PATH=%s\n  %s\n\n' % (
        time.strftime('%Y-%m-%d %H:%M:%S'), key, value, INI_PATH, err)
    for base in (STATE, None):
        try:
            if base is None:
                import tempfile
                base = tempfile.gettempdir()
            if not base:
                continue
            path = os.path.join(base, 'gui-ini.log')
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line)
            return
        except Exception:
            continue


# --------------------------------------------------------------------------
# 历史库 eggs.json（键 acct|map|id；未知字段原样保留，向后兼容）
# --------------------------------------------------------------------------
def eggs_path():
    return state_file('eggs.json')


def _read_eggs_file(path):
    """读指定 eggs.json → (dict, err)。文件不存在视为空库；损坏返回 (None, err)。"""
    if not path:
        return {}, ''
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}, ''
    except Exception as e:
        return None, '%s: %s' % (type(e).__name__, e)
    if not isinstance(data, dict):
        return None, 'eggs.json 顶层不是对象'
    return data, ''


def _write_eggs_file(path, data, backup=True):
    """原子写 eggs.json（沿用原文件 BOM 状态）；backup=True 时先备份。

    返回 (backup_path, err)；备份失败时不写（避免丢历史）。
    """
    backup_path = ''
    if backup:
        try:
            if os.path.exists(path):
                stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
                backup_path = path + '.bak-' + stamp
                shutil.copy2(path, backup_path)
        except Exception as e:
            return '', '备份 eggs.json 失败，未写入（%s: %s）' % (
                type(e).__name__, e)

    tmp = path + '.kibo-tmp'
    try:
        # 沿用原文件的 UTF-8 BOM 状态（mod 写出的 eggs.json 带 BOM）
        bom = b''
        try:
            with open(path, 'rb') as f:
                if f.read(3) == b'\xef\xbb\xbf':
                    bom = b'\xef\xbb\xbf'
        except Exception:
            pass
        body = json.dumps(data, ensure_ascii=False, indent=4) + '\n'
        with open(tmp, 'wb') as f:
            f.write(bom + body.encode('utf-8'))
        os.replace(tmp, path)
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return backup_path, '写入 eggs.json 失败（%s: %s）' % (
            type(e).__name__, e)
    return backup_path, ''


def load_eggs():
    """读 STATE/eggs.json → (dict, err)。"""
    return _read_eggs_file(eggs_path())


_EGG_CACHE = {'path': None, 'mtime': None, 'at': 0.0, 'data': None, 'err': ''}


def load_eggs_cached(max_age=EGG_CACHE_SECONDS):
    """按 mtime + 时间窗缓存 eggs.json，避免 300ms 一帧反复解析。

    返回 (dict | None, err)：文件不存在 → ({}, '')；损坏 → (None, err)。
    mtime 变化或超过 max_age 时自动重新读取。
    """
    path = eggs_path()
    try:
        mtime = os.path.getmtime(path)
    except Exception:
        mtime = None
    now = time.time()
    c = _EGG_CACHE
    if (c['data'] is not None and c['path'] == path
            and c['mtime'] == mtime and now - c['at'] < max_age):
        return c['data'], c['err']
    data, err = _read_eggs_file(path)
    _EGG_CACHE.update({'path': path, 'mtime': mtime, 'at': now,
                       'data': data, 'err': err})
    return data, err


def current_cycle():
    """当前世界刷新周期 yyyymmdd。

    优先 heartbeat 的 ``#cycle``（mod 的权威口径），回退 targets.txt 的 ``#cycle``，
    都没有就返回 None（表示周期未知，读方不得把它当成今天的数据）。
    """
    for meta in (read_heartbeat(), read_meta('targets.txt')):
        cyc = str((meta or {}).get('cycle') or '').strip()
        if re.match(r'^\d{8}$', cyc):
            return cyc
    return None


def cycle_from_clock_utc8(now=None):
    """按**固定 UTC+8** 的 04:00 边界算周期 id（不读本机时区）。

    只用于「没有任何 game 侧周期信息时的对照/测试」，不替代 heartbeat：
    mod 的 cycle 由游戏侧刷新时刻决定，本机时钟只能近似。
    """
    if now is None:
        now = datetime.now(timezone.utc)
    try:
        ts = now.timestamp()
    except Exception:
        ts = time.time()
    return time.strftime('%Y%m%d', time.gmtime(ts + 8 * 3600 - 4 * 3600))


def backup_known_json(suffix='bak-stale'):
    """把当前 known.json 复制一份（跨周期清理前留底）。失败返回 None。"""
    path = state_file('known.json')
    if not path or not os.path.exists(path):
        return None
    dst = path + '.' + suffix
    try:
        shutil.copy2(path, dst)
        return dst
    except Exception:
        return None


def _prune_stale_records(data, acct=None, mapid=None, cycle=None):
    """按周期清理 known / eggs 这类「acct|map|id → {cycle, seen, ...}」的表。"""
    if not isinstance(data, dict) or not cycle or len(str(cycle)) != 8:
        return 0
    a = _norm_token(acct)
    m = _norm_token(mapid)
    cur_day = '%s-%s-%s' % (str(cycle)[:4], str(cycle)[4:6], str(cycle)[6:])
    drop = []
    for k, v in list(data.items()):
        if not isinstance(k, str):
            continue
        parts = k.split('|')
        if len(parts) != 3:
            continue
        if a and parts[0] != a:
            continue
        if m and parts[1] != m:
            continue
        if not isinstance(v, dict):
            drop.append(k)
            continue
        rec = str(v.get('cycle') or '').strip()
        if rec:
            if rec != str(cycle):
                drop.append(k)
            continue
        seen = str(v.get('seen') or '').strip()[:10]
        if seen and seen < cur_day:
            drop.append(k)
    for k in drop:
        data.pop(k, None)
    return len(drop)


def prune_known_stale(data, acct=None, mapid=None, cycle=None):
    """清掉「不可能属于当前周期」的奇波记录 → 返回删除条数。

    两类：

    * 记录带 ``cycle`` 且与当前周期不同 → 上一周期的目标，按契约作废；
    * 记录**缺** ``cycle``（1.0.2 时代的旧库）且 ``seen`` 的日期早于当前周期
      → 只能靠时间兜底：旧库没有周期字段，但两天前的记录绝不可能属于今天。

    只处理指定账号/地图（都为 None 时处理全部）。没有 cycle（周期未知）直接返回 0，
    宁可留着也不在无法判断时乱删。
    """
    return _prune_stale_records(data, acct, mapid, cycle)


def prune_egg_stale(data, acct=None, mapid=None, cycle=None):
    """蛋库的同一套跨周期清理。

    契约 §10 写的是「跨过 04:00 刷新周期后整批作废」，但旧实现只把上一周期
    的记录**隐藏**、不删除：它们既不走「dwell 达标且消失」那条（从没靠近过），
    也不按时间过期（注释里写的是「蛋长期封存」），于是一直堆在 eggs.json 里。
    地图的 `eggLib` 又不看周期，会把这些旧蛋画成红点。
    """
    return _prune_stale_records(data, acct, mapid, cycle)


def backup_eggs_json(suffix='bak-stale'):
    """把当前 eggs.json 复制一份（跨周期清理前留底）。失败返回 None。"""
    path = eggs_path()
    if not path or not os.path.exists(path):
        return None
    dst = path + '.' + suffix
    try:
        shutil.copy2(path, dst)
        return dst
    except Exception:
        return None


def known_cycle_bucket(record, cycle):
    """把一条 known.json 记录归到 today / stale / unknown（与蛋库同一口径）。"""
    rec = str((record or {}).get('cycle') or '').strip()
    if not rec or not cycle:
        return 'unknown'
    return 'today' if rec == cycle else 'stale'


def egg_cycle_bucket(record, cycle):
    """把一条蛋记录归到 today / stale / unknown。

    - 记录带 cycle 且等于当前周期 → today
    - 记录带 cycle 且不等 → stale（上一周期缓存，不得计入今日待清理）
    - 记录没有 cycle → unknown（旧库，保留显示但要标记）
    - 当前周期未知（None）→ 一律 unknown
    """
    rec = str((record or {}).get('cycle') or '').strip()
    if not rec or not cycle:
        return 'unknown'
    return 'today' if rec == cycle else 'stale'


def replace_scan_eggs(state_dir, acct, map_id, scan_rows, seen=None, cycle=None):
    """整表刷新某个 acct|map 的蛋记录（扫描完成后调用，）。

    - 删除 eggs.json 里所有 `acct|map|*` 键；
    - 用本次扫描结果整体替换（字段 x/y/z/seen/minD）；
    - 其他账号 / 其他地图的键原样保留；
    - 空结果保护：本次 0 条（含全部坏行）→ 不动文件，返回 'empty'。

    返回 (status, count, total, backup, err)：
      status='replaced' 已替换：count=本次写入条数，total=库总条数
      status='empty'    空结果，未改动任何文件
      status='error'    解析 / 备份 / 写入失败，未改动
    """
    path = os.path.join(state_dir, 'eggs.json') if state_dir else eggs_path()
    if not path:
        return 'error', 0, 0, '', '没有可用的状态目录，未刷新蛋库'
    data, err = _read_eggs_file(path)
    if data is None:
        return 'error', 0, 0, '', 'eggs.json 解析失败，未刷新（%s）' % err
    if seen is None:
        seen = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    acct_s = str(acct if acct not in (None, '') else '0')
    map_s = str(map_id if map_id not in (None, '') else '0')
    prefix = '%s|%s|' % (acct_s, map_s)

    fresh = {}
    for row in scan_rows or []:
        try:
            eid, x, y, z = row
            eid = int(eid)
            x = float(x)
            y = float(y)
            z = float(z)
        except Exception:
            continue
        rec = {'x': x, 'y': y, 'z': z, 'seen': seen, 'minD': 9999}
        # 记录本次扫描属于哪个刷新周期，跨周期后旧数据才能被识别成缓存
        if cycle:
            rec['cycle'] = str(cycle)
        fresh['%s%d' % (prefix, eid)] = rec

    # 空结果保护：不清空、不写盘、不备份
    if not fresh:
        cur_total = sum(1 for k in data if isinstance(k, str) and k.startswith(prefix))
        return 'empty', 0, cur_total, '', ''

    for key in [k for k in data if isinstance(k, str) and k.startswith(prefix)]:
        del data[key]
    data.update(fresh)
    # 只统计当前 acct|map 的条目：文件里还存着其他账号/地图的记录，
    # 用 len(data) 会把它们算进来，看起来像「隔离失效」。
    total = sum(1 for k in data if isinstance(k, str) and k.startswith(prefix))

    backup, werr = _write_eggs_file(path, data)
    if werr:
        return 'error', 0, total, backup, werr
    return 'replaced', len(fresh), total, backup, ''


def merge_scan_eggs(entries, acct, mapid, seen=None):
    """把本次扫描的蛋按「并集」合并进 STATE/eggs.json（先备份，再原子写）。

    注意：起扫描流程改用 replace_scan_eggs（整表刷新），
    本函数仅作为「补录 / 旧口径」的工具函数保留，GUI 不再调用。

    键 acct|map|id；已存在则跳过；新条目补 x/y/z、seen=今天、minD=9999。
    返回 (added, total, backup_path, err)；added=0 时不写盘、不备份。
    """
    path = eggs_path()
    data, err = load_eggs()
    if data is None:
        return 0, 0, '', 'eggs.json 解析失败，未合并（%s）' % err
    if seen is None:
        seen = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    acct_s = str(acct if acct not in (None, '') else '0')
    map_s = str(mapid if mapid not in (None, '') else '0')

    added = 0
    for row in entries or []:
        try:
            eid, x, y, z = row
            eid = int(eid)
            x = float(x)
            y = float(y)
            z = float(z)
        except Exception:
            continue
        key = '%s|%s|%d' % (acct_s, map_s, eid)
        if key in data:
            continue
        data[key] = {'x': x, 'y': y, 'z': z, 'seen': seen, 'minD': 9999}
        added += 1

    total = len(data)
    if added == 0:
        return 0, total, '', ''

    backup, werr = _write_eggs_file(path, data)
    if werr:
        return 0, total, backup, '合并失败：%s' % werr
    return added, total, backup, ''


# --------------------------------------------------------------------------
# 奇波历史 known.json（接管 radar 的 known 维护）
# --------------------------------------------------------------------------
def known_path():
    return state_file('known.json')


# 最近一次 load_known() 的解析错误（'' = 正常）。GUI 用它区分
# 「文件坏了」和「今天确实没有目标」，不再把损坏渲染成空列表。
KNOWN_LOAD_ERROR = ''


def load_known():
    """读 known.json（UTF-8 BOM）→ {acct|map|id: {x,y,z,seen,minD}}。

    只有「文件存在但读不出来 / JSON 坏了」才算错误（E-601）。
    文件或目录还不存在属于正常状态（首次运行、mod 还没写过），返回空库，
    绝不把 [Errno 2] 甩到界面上——那是 1.0.2 的用户投诉点。
    """
    global KNOWN_LOAD_ERROR
    KNOWN_LOAD_ERROR = ''
    data = {}
    path = known_path()
    if not path:
        return data
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
    except FileNotFoundError:
        return data
    except Exception as exc:
        KNOWN_LOAD_ERROR = 'E-601 known.json 无法解析（%s）' % (exc,)
        return data
    if not isinstance(raw, dict):
        KNOWN_LOAD_ERROR = 'E-601 known.json 顶层不是 JSON object'
        return data
    for key, val in raw.items():
        if not isinstance(key, str) or not re.match(r'^\d+\|\d+\|\d+$', key):
            continue
        if not isinstance(val, dict):
            continue
        try:
            md = float(val.get('minD', 99999.0))
        except Exception:
            md = 99999.0
        try:
            x = float(val.get('x', 0.0))
            y = float(val.get('y', 0.0))
            z = float(val.get('z', 0.0))
        except Exception:
            continue
        data[key] = {'x': x, 'y': y, 'z': z,
                     'seen': str(val.get('seen', '') or ''), 'minD': md}
    return data


def save_known(known):
    """原子写 known.json（保持 UTF-8 BOM）；返回是否成功。"""
    path = known_path()
    if not path:
        return False
    tmp = path + '.kibo-tmp'
    try:
        body = json.dumps(known, ensure_ascii=False, indent=2) + '\n'
        with open(tmp, 'wb') as f:
            f.write(b'\xef\xbb\xbf' + body.encode('utf-8'))
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def maintain_known(known, acct, mapid, px, pz, now=None, dt=0.0, allow_dwell=True):
    """每帧维护记忆表（原地修改）：刷新 minD / 停留计时 + 清跨周期的旧条目。

    「新增」不在每帧做（见 snapshot_known），这里只做三件与当帧 targets 无关的事：
      - 用玩家坐标刷新 minD（历史最近距离，仅作参考）；
      - 维护 dwell：主控角色进入 CAPTURE_RADIUS 内开始累计，离开立刻清零。
        只有 dwell >= CAPTURE_DWELL_SEC 的目标，切图时才允许按「已被抓走」删除，
        这样路过不算、站在旁边交互才算；
      - 删掉 cycle 不等于当前周期的条目（跨世界刷新周期作废）。
        周期只认 heartbeat/targets 的 #cycle（UTC+8 04:00 边界由 mod 决定），
        不再用运行 GUI 的电脑本地 04:00 去推算。
        没有 cycle 字段的旧条目保留（进「周期未知」区），不按时间猜。
    只处理当前 acct|map，其他图/账号的条目原样保留。
    返回是否发生改动。
    """
    if now is None:
        now = datetime.now()
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return False
    prefix = '%s|%s|' % (acct_s, map_s)
    cycle = current_cycle()
    changed = False
    have_player = px is not None and pz is not None
    try:
        dt = float(dt)
    except Exception:
        dt = 0.0
    if dt < 0:
        dt = 0.0
    for key in [k for k in known if isinstance(k, str) and k.startswith(prefix)]:
        e = known[key]
        rec_cycle = str(e.get('cycle') or '').strip()
        # 有周期标记且不是当前周期 → 上一周期的目标，作废；
        # 没有标记（旧库）不按本机时间猜，保留给界面标「周期未知」。
        if cycle and rec_cycle and rec_cycle != cycle:
            del known[key]
            changed = True
            continue
        if not have_player:
            continue
        try:
            x = float(e.get('x'))
            z = float(e.get('z'))
        except Exception:
            continue
        d = math.hypot(x - px, z - pz)
        try:
            md = float(e.get('minD', 99999.0))
        except Exception:
            md = 99999.0
        if d < md:
            e['minD'] = d
            changed = True
        # 「曾经靠近过」的持久标记：一旦进入 NEAR_RADIUS 就置位，不再回退。
        # dwell 会因为玩家离开而清零，但清理动作本身是「走到旁边 → 清掉 → 走开」，
        # 所以删除判定不能依赖 dwell，只能看这个标记（旧数据用 minD 兜底）。
        if d <= NEAR_RADIUS and not e.get('touched'):
            e['touched'] = True
            changed = True
        try:
            dwell = float(e.get('dwell', 0.0))
        except Exception:
            dwell = 0.0
        if d <= CAPTURE_RADIUS:
            if allow_dwell:
                # 只有玩家坐标与目标列表同属一个新鲜会话才累计停留，
                # 否则 AOI 卸载/旧文件会让「路过」变成「停留」。
                dwell += dt
                e['dwell'] = dwell
                changed = True
        elif dwell > 0.0:
            # 离开判定半径即清零：必须是「连续停留」才算数
            e['dwell'] = 0.0
            changed = True
    return changed


def prune_known_gone(known, acct, mapid, cur_ids, now_ts=None,
                     grace_sec=GONE_GRACE_SEC, gone_since=None, allow_prune=True):
    """每帧调用：靠近过的目标从 targets 消失并持续一段时间 → 判定已清理，删条目。

    为什么必须有它：`snapshot_known` 只在**切图/切号**时跑（避免 tips 瞬态目标入库），
    所以玩家在同一张图里清掉目标、不切图，条目就永远留在记忆库里
    （2026-12-05 用户实测：清了 2 个奇波，记忆库 4 条一条没少）。

    判据（全部满足才删）：
      1. 目标当前不在 targets；
      2. 已经连续 ``grace_sec`` 秒不在（防 tips 抖动误删）；
      3. 曾经靠近过：``touched`` 标记为真，或历史最近距离 ``minD <= NEAR_RADIUS``
         （后者兼容没有 touched 字段的旧库）。

    ``gone_since`` 是调用方持有的 dict（key → 首次发现消失的时间戳），
    不写进 known.json，避免污染数据契约。

    返回是否发生改动。
    """
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return False
    if not allow_prune:
        # 快照不可信（心跳过期 / 会话不一致 / targets 读取失败或格式不完整）：
        # 暂停计时并清空起点，避免异常恢复后「一恢复就立刻过期删除」。
        if gone_since:
            gone_since.clear()
        return False
    if now_ts is None:
        now_ts = time.time()
    if gone_since is None:
        gone_since = {}
    prefix = '%s|%s|' % (acct_s, map_s)
    cur = set()
    for value in cur_ids or ():
        try:
            cur.add(int(value))
        except Exception:
            continue

    changed = False
    for key in [k for k in known if isinstance(k, str) and k.startswith(prefix)]:
        try:
            kid = int(key[len(prefix):])
        except Exception:
            continue
        if kid in cur:
            gone_since.pop(key, None)
            continue
        e = known[key]
        first = gone_since.get(key)
        if first is None:
            gone_since[key] = now_ts
            continue
        if now_ts - first < grace_sec:
            continue
        try:
            md = float(e.get('minD', 99999.0))
        except Exception:
            md = 99999.0
        if e.get('touched') or md <= NEAR_RADIUS:
            del known[key]
            gone_since.pop(key, None)
            changed = True
        else:
            # 从没靠近过：不删，也不再累积计时（等玩家真正走过去）
            gone_since.pop(key, None)
    return changed


def snapshot_known(known, acct, mapid, targets, now=None):
    """切图/切号瞬间，把「离开前最后一帧」的奇波快照写进记忆表（原地修改）。

    为什么只在切图时写：
      m_MainScreenTipsTargets 里除了真怪，还会短暂出现服务器下发但客户端
      生成失败的「刷新槽位」条目，存活只有 1~2 帧。逐帧入库会把它当成真奇波
      记下来，而它距离通常很远，永远碰不到删除规则。
      改成切图瞬间快照后，这些条目在离开时早已消失，自然不会进库 —— 能进库的
      都是「离开时仍在提示表里」= 确定存在且没被抓走的目标。

    规则：
      - 在 targets 里 → 新增或更新坐标 + seen，并写入当前周期 cycle；
      - 不在 targets 里且 cycle 与当前周期不同 → 删（跨刷新周期作废）；
      - 不在 targets 里且 dwell >= CAPTURE_DWELL_SEC → 删（靠近并停留过又消失 =
        已被抓走，见 ）；
      - 不在 targets 里但没达到停留时长 → 保留（只是路过或远处没加载）。
    周期只认 heartbeat/targets 的 #cycle；没有周期信息时不猜、不写 cycle。
    返回是否发生改动。
    """
    if now is None:
        now = datetime.now()
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return False
    prefix = '%s|%s|' % (acct_s, map_s)
    cycle = current_cycle()
    seen_now = now.strftime('%Y-%m-%d %H:%M:%S')

    changed = False
    cur = set()
    for row in targets or []:
        try:
            kid, x, y, z = row
            kid = int(kid)
            x = float(x)
            y = float(y)
            z = float(z)
        except Exception:
            continue
        if abs(x) < 0.01 and abs(z) < 0.01:
            # (0,0) 是 RefreshPosition 未同步时的占位值，不能进库
            continue
        cur.add(kid)
        key = '%s%d' % (prefix, kid)
        e = known.get(key)
        if e is None:
            rec = {'x': x, 'y': y, 'z': z, 'seen': seen_now, 'minD': 99999.0}
            if cycle:
                rec['cycle'] = cycle
            known[key] = rec
            changed = True
            continue
        if e.get('x') != x or e.get('y') != y or e.get('z') != z:
            e['x'], e['y'], e['z'] = x, y, z
            changed = True
        if e.get('seen') != seen_now:
            e['seen'] = seen_now
            changed = True
        # 旧库条目在快照时补上周期（只在确实看到它的这一刻迁移）
        if cycle and e.get('cycle') != cycle:
            e['cycle'] = cycle
            changed = True

    for key in [k for k in known if isinstance(k, str) and k.startswith(prefix)]:
        try:
            kid = int(key[len(prefix):])
        except Exception:
            continue
        if kid in cur:
            continue
        e = known[key]
        rec_cycle = str(e.get('cycle') or '').strip()
        try:
            dwell = float(e.get('dwell', 0.0))
        except Exception:
            dwell = 0.0
        if (cycle and rec_cycle and rec_cycle != cycle) \
                or dwell >= CAPTURE_DWELL_SEC:
            del known[key]
            changed = True
    return changed


EGGS_SNAPSHOT_MAX_AGE = 10.0


def read_eggs_live(now=None):
    """实时 `eggs.txt` → ``(rows, usable, why)``；``rows`` 是 ``[(id, x, y, z)]``。

    和 `chests.txt` 一样必须整份可信才算「当前观察」：文件可读、无坏行、
    有 ``#snapshot=valid``、``#updated`` 未过期。**不**校验账号/地图——
    调用方拿它做列表填充，上下文由调用方自己比对。

    为什么单独一个函数：`eggs.txt` 是 ``id,x,y,z`` 四列，第三列是高度，
    不能复用宝箱那个「前 3 列 = id,x,z」的解析器（会把 y 当 z）。
    """
    path = state_file('eggs.txt')
    if not path:
        return [], False, '没有可用的状态目录'
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except FileNotFoundError:
        return [], False, '文件不存在'
    except Exception as exc:
        return [], False, '读取失败：%s' % exc

    rows = []
    seen = set()
    meta = {}
    bad = 0
    body_started = False
    for line in text.splitlines():
        t = line.strip()
        if not t:
            continue
        if t.startswith('#'):
            if body_started:
                bad += 1
                continue
            body = t[1:]
            if '=' in body:
                k, v = body.split('=', 1)
                meta[k.strip()] = v.strip()
            continue
        body_started = True
        parts = [p.strip() for p in t.split(',')]
        if len(parts) < 3:
            bad += 1
            continue
        try:
            egg_id = int(float(parts[0]))
            x = float(parts[1])
        except Exception:
            bad += 1
            continue
        y = 0.0
        z = 0.0
        try:
            if len(parts) >= 4:
                y = float(parts[2])
                z = float(parts[3])
            else:
                z = float(parts[2])
        except Exception:
            bad += 1
            continue
        if egg_id in seen:
            continue
        seen.add(egg_id)
        rows.append((egg_id, x, y, z))

    if bad:
        return rows, False, '%d 行无法解析' % bad
    if str(meta.get('snapshot') or '') != 'valid':
        return rows, False, '缺少 #snapshot=valid'
    try:
        updated = float(meta.get('updated'))
    except Exception:
        return rows, False, '缺少 #updated'
    if now is None:
        now = time.time()
    if now - updated > EGGS_SNAPSHOT_MAX_AGE:
        return rows, False, '#updated 已过期'
    return rows, True, ''


def read_eggs_txt_ids(now=None):
    """eggs.txt（当前帧 AOI 内的蛋）→ (ids, ok)。

    ``ok=False`` 表示这份文件**不能当作「当前没有蛋」的证据**，调用方不得据此删除。
    四种情况都算 False：

    * 文件读不到 / 空文件；
    * 连 ``#session`` ``#cycle`` 头行都没有（写到一半的瞬态）；
    * 没有 ``#snapshot=valid``（复审第 3 轮 P1）；
    * ``#updated`` 缺失或超过 ``EGGS_SNAPSHOT_MAX_AGE`` 秒（复审第 4 轮 P1-B）。

    最后一条是这一轮加的：关掉蛋雷达后 Lua 不再重写 `eggs.txt`，
    文件会带着旧的 ``#snapshot=valid`` 和新 heartbeat 配对，
    GUI 就会把「昨天那一刻之后就没更新过的列表」当成「这些蛋现在都不在」。
    正常情况雷达 0.25 秒一轮、正文变化即写，10 秒阈值足够宽松。

    正常「这张图没有蛋」仍然是 ok=True + 空集合（头行会写出来）。
    """
    if now is None:
        now = time.time()
    ids = set()
    try:
        text = read_text('eggs.txt')
        if not text or not text.strip():
            return ids, False
        has_meta = False
        has_snap = False
        updated = None
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith('#'):
                if s.startswith('#session') or s.startswith('#cycle'):
                    has_meta = True
                elif s.startswith('#snapshot='):
                    has_snap = s.split('=', 1)[1].strip().lower() == 'valid'
                elif s.startswith('#updated='):
                    try:
                        updated = float(s.split('=', 1)[1])
                    except Exception:
                        updated = None
                continue
            parts = [p.strip() for p in s.split(',')]
            if len(parts) < 4:
                continue
            try:
                ids.add(int(float(parts[0])))
            except Exception:
                continue
        if updated is None:
            # mod 偶尔拿不到游戏内墙钟，这时 #updated 会缺席。
            # 退回「文件自身的修改时间」——它同样能回答「这份列表还在不在更新」。
            try:
                updated = os.path.getmtime(state_file('eggs.txt') or '')
            except Exception:
                updated = None
        if updated is None:
            return ids, False
        if now - updated > EGGS_SNAPSHOT_MAX_AGE:
            return ids, False
        return ids, (has_meta and has_snap)
    except Exception:
        return ids, False


def read_meta(name):
    """读状态文件头部的 ``#key=value`` → dict。

    认的键：``session`` / ``cycle`` / ``updated`` / ``acct`` / ``map`` /
    ``scan_id`` / ``snapshot``。其余忽略。
    文件不存在或旧版没有头行时返回空 dict，调用方按「未知」处理。

    > 2.1 补上 ``acct`` / ``map``：读方要用它们核对「这份文件是不是当前账号/地图的」，
    > 只认 session/cycle 会让所有跨上下文校验永远不匹配（表现为「宝箱全变待确认」）。
    """
    meta = {}
    try:
        for line in read_text(name).splitlines():
            s = line.strip()
            if not s:
                continue
            if not s.startswith('#'):
                break          # 头行只在最前面连续出现
            body = s[1:]
            if '=' not in body:
                continue
            k, v = body.split('=', 1)
            k = k.strip()
            if k in ('session', 'cycle', 'updated', 'acct', 'map',
                     'scan_id', 'snapshot'):
                meta[k] = v.strip()
    except Exception:
        pass
    return meta


def meta_fresh(meta, max_age_sec=6.0, now=None):
    """``#updated`` 是否在 max_age_sec 内。缺 updated → 未知，返回 None。"""
    try:
        ts = float(meta.get('updated'))
    except Exception:
        return None
    if now is None:
        now = time.time()
    return (now - ts) <= max_age_sec


def read_heartbeat():
    """heartbeat.txt → dict（session/cycle/ts/state/acct/map）。

    这是**唯一**可以用来判断 mod 是否在线的依据。状态文件的 ``#updated``
    只在正文变化时推进，静止的目标列表可能几十秒不更新，拿它判活必然误判。
    """
    meta = {}
    try:
        for line in read_text('heartbeat.txt').splitlines():
            s = line.strip()
            if not s:
                continue
            if not s.startswith('#'):
                break          # 心跳文件只有头行
            body = s[1:]
            if '=' not in body:
                continue
            k, v = body.split('=', 1)
            k = k.strip()
            if k in ('session', 'cycle', 'ts', 'state', 'acct', 'map'):
                meta[k] = v.strip()
    except Exception:
        pass
    return meta


def heartbeat_fresh(hb, max_age=HEARTBEAT_MAX_AGE, now=None):
    """心跳是否在 max_age 内。True/False；None = 没有心跳文件（旧版 mod）。"""
    if not hb:
        return None
    try:
        ts = float(hb.get('ts'))
    except Exception:
        return None
    if now is None:
        now = time.time()
    return (now - ts) <= max_age


def scan_done_verdict(done, progress_id=None, result_id=None, current_cycle=None):
    """扫描完成标记能不能作为「完整结果」提交（/ 契约 1.8）。

    返回 ``(ok, reasons)``；ok=False 时 reasons 是能直接给用户看的中文原因。

    门槛（缺一不可）：
      1. ok=1（流程跑完）
      2. complete=1 / truncated=0 / aoi_applied=1（真的扫全了、没截断、AOI 真生效）
      3. progress / done / scan-eggs 三处 scan_id **都存在且一致**
      4. cycle_ok=1 且 done 里的 cycle 是确定值（复审 P2-2 / 契约 1.8）；
         给了 ``current_cycle`` 时还要求与它一致

    ``restore_ok`` 不阻断提交，但界面必须单独告警（数据可用 ≠ 参数已还原）。
    """
    reasons = []
    if str(done.get('ok', '0')).strip() not in ('1', 'true', 'True'):
        reasons.append('ok=%s（mod 报告扫描失败）' % (done.get('ok') or '空'))
        return False, reasons
    for field, want, label in (
        ('complete', True, '枚举没有正常结束'),
        ('truncated', False, '撞到单位上限被截断'),
        ('aoi_applied', True, 'AOI 写入未通过读回验证'),
    ):
        raw = str(done.get(field, '')).strip().lower()
        if raw == '':
            reasons.append('%s 缺失（mod 版本过旧，请同步更新）' % field)
            continue
        val = raw in ('1', 'true')
        if val != want:
            reasons.append('%s=%s（%s）' % (field, raw, label))
    if reasons:
        return False, reasons

    ids = {
        'progress': str(progress_id or '').strip(),
        'done': str(done.get('scan_id') or '').strip(),
        'result': str(result_id or '').strip(),
    }
    # 三处都必须有（契约 §12.5）。旧实现用 any() 跳过全缺的情况，
    # 会让「三处都没有 scan_id」的 malformed 结果被当成合格提交。
    if not all(ids.values()):
        reasons.append('scan_id 缺失：progress=%s / done=%s / 结果=%s（三处都必须有）'
                       % (ids['progress'] or '缺失', ids['done'] or '缺失',
                          ids['result'] or '缺失'))
        return False, reasons
    if len(set(ids.values())) != 1:
        reasons.append('scan_id 不一致：progress=%s / done=%s / 结果=%s'
                       % (ids['progress'], ids['done'], ids['result']))
        return False, reasons

    # 周期一致性（复审 P2-2）。「扫描开始时周期未知」不允许用「完成时的周期」顶替：
    # 那等于事后替数据挑一个日期，跨 04:00 时会把两天的目标混进同一天。
    done_cycle = str(done.get('cycle') or '').strip()
    cycle_ok = str(done.get('cycle_ok') or '').strip().lower()
    if cycle_ok == '':
        reasons.append('cycle_ok 缺失（mod 版本过旧，请同步更新）')
    elif cycle_ok in ('0', 'false'):
        reasons.append('cycle_ok=0（扫描开始时周期未知，或期间跨过了 04:00 世界刷新）')
    elif not done_cycle or done_cycle == '?':
        reasons.append('cycle 缺失或未知（无法证明这批数据属于同一天）')
    elif current_cycle and done_cycle != str(current_cycle).strip():
        reasons.append('扫描周期 %s 与当前周期 %s 不一致'
                       % (done_cycle, str(current_cycle).strip()))
    if reasons:
        return False, reasons
    return True, []


def session_state(a, b, hb=None, max_age=6.0, now=None):
    """判定两份状态文件能不能用来累计 dwell。

    返回 ``(state, detail)``：

    | state | 含义 | 允许 dwell |
    | --- | --- | --- |
    | ``live`` | 心跳新鲜，session / cycle 都一致 | 是 |
    | ``no-heartbeat`` | 旧版 mod 没有心跳文件，降级只比对 session | 是 |
    | ``unknown`` | 两份文件都没有 session，无法判定 | 是（界面标「周期未知」） |
    | ``stale`` | 心跳超时，mod 已不在线 | 否 |
    | ``session-mismatch`` | 两份文件属于不同 mod 会话 | 否 |
    | ``cycle-mismatch`` | 两份文件属于不同刷新周期 | 否 |
    """
    if now is None:
        now = time.time()
    sa, sb = a.get('session'), b.get('session')
    ca, cb = a.get('cycle'), b.get('cycle')

    if sa and sb and sa != sb:
        return ('session-mismatch', 'session %s != %s' % (sa, sb))
    if ca and cb and ca != cb:
        return ('cycle-mismatch', 'cycle %s != %s' % (ca, cb))

    if hb:
        fresh = heartbeat_fresh(hb, max_age, now)
        if fresh is False:
            return ('stale', 'heartbeat 已超时 %.1fs' % (now - float(hb.get('ts'))))
        hs, hc = hb.get('session'), hb.get('cycle')
        if hs and sa and hs != sa:
            return ('session-mismatch', 'heartbeat session %s != %s' % (hs, sa))
        if hc and ca and hc != ca:
            return ('cycle-mismatch', 'heartbeat cycle %s != %s' % (hc, ca))
        return ('live', '')

    if sa and sb:
        return ('no-heartbeat', '缺少 heartbeat.txt，按 session 降级判定')
    return ('unknown', '缺少 heartbeat 与 session')


def session_ok(a, b, hb=None, max_age=6.0, now=None):
    """两份 meta 能否一起用（bool 包装，语义见 session_state）。"""
    state, _detail = session_state(a, b, hb, max_age, now)
    return state in ('live', 'no-heartbeat', 'unknown')


# --------------------------------------------------------------------------
# AzurLua 运行时状态（runtime failed 时数据一定停，必须和「只是没数据」分开）
# --------------------------------------------------------------------------
def read_loader_status():
    """读 <AzurLua>\\status.json → dict（附带 _path / _mtime）；读不到返回 {}。"""
    root = AZURUA_ROOT
    if not root:
        return {}
    path = os.path.join(root, 'status.json')
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    data['_path'] = path
    try:
        data['_mtime'] = os.path.getmtime(path)
    except Exception:
        data['_mtime'] = 0.0
    return data


def _runtime_failure_line(pid):
    """从 <AzurLua>\\logs\\azlua-<pid>.log 尾部取最后一条 [runtime] FAILED 行。"""
    root = AZURUA_ROOT
    if not root or not pid:
        return ''
    path = os.path.join(root, 'logs', 'azlua-%s.log' % pid)
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            tail = f.read().decode('utf-8', 'replace')
    except Exception:
        return ''
    for line in reversed(tail.splitlines()):
        if 'FAILED' in line:
            return line.strip()
    return ''


def runtime_health():
    """AzurLua 运行时 → (state, detail)。

    state: 'ok' 运行中 / 'failed' 已被加载器终止 / 'unknown' 读不到 status.json
    detail: failed 时是日志里的 FAILED 行（例如 Lua callback exceeded its 100 ms budget）

    结果按 status.json 的 mtime / pid / runtime 缓存 5 秒：GUI 每 300ms 调一次，
    不能每次都去读日志尾巴。
    """
    status = read_loader_status()
    if not status:
        return 'unknown', ''
    runtime = str(status.get('runtime') or '').strip().lower()
    key = (status.get('_mtime'), status.get('pid'), runtime)
    now = time.time()
    cached = _RUNTIME_CACHE
    if cached['key'] == key and now - cached['at'] < 5.0:
        return cached['value']
    if runtime in ('ready', 'ok'):
        value = ('ok', '')
    elif runtime in ('failed', 'error', 'crashed', 'stopped'):
        line = _runtime_failure_line(status.get('pid'))
        value = ('failed', line or ('runtime=%s' % (runtime or '?')))
    else:
        value = ('unknown', runtime)
    _RUNTIME_CACHE.update({'key': key, 'at': now, 'value': value})
    return value


_RUNTIME_CACHE = {'key': None, 'at': 0.0, 'value': ('unknown', '')}


def update_eggs_min_d(eggs, acct, mapid, px, pz, dt=0.0, allow_dwell=True,
                      cur_ids=None):
    """刷新当前 acct|map 蛋条的 minD（历史最近距离）、dwell（连续停留秒数）与 miss。

    radar.ps1 下线后 minD 没人维护，一直是建库时写的 99999，蛋永远删不掉。
    dwell 与奇波同一套判据：主控角色进入 CAPTURE_RADIUS 内开始累计，
    离开立刻清零；只有 dwell >= CAPTURE_DWELL_SEC 才允许按「已拾取」删除。

    ``cur_ids``（当前 eggs.txt 里的蛋 id 集合）：给了就顺带维护 ``miss`` ——
    本轮**没**在快照里出现就 +1，出现就清零。删除要求 miss 也够，这样
    「单轮漏采集」（规则 bug、短暂枚举异常）不会立刻把一个还在的蛋判成已拾取。
    返回是否发生改动。
    """
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return False
    if px is None or pz is None:
        return False
    prefix = '%s|%s|' % (acct_s, map_s)
    try:
        dt = float(dt)
    except Exception:
        dt = 0.0
    if dt < 0:
        dt = 0.0
    changed = False
    for key in eggs:
        if not (isinstance(key, str) and key.startswith(prefix)):
            continue
        e = eggs[key]
        try:
            x = float(e.get('x', 0.0))
            z = float(e.get('z', 0.0))
        except Exception:
            continue
        d = math.hypot(x - px, z - pz)
        try:
            old = float(e.get('minD', 99999.0))
        except Exception:
            old = 99999.0
        if d < old:
            e['minD'] = d
            changed = True
        try:
            dwell = float(e.get('dwell', 0.0))
        except Exception:
            dwell = 0.0
        if d <= CAPTURE_RADIUS:
            if allow_dwell:
                e['dwell'] = dwell + dt
                changed = True
        elif dwell > 0.0:
            e['dwell'] = 0.0
            changed = True
        # 连续缺席计数：本轮快照里没有它就 +1，有就清零。
        # 删除时要求这个计数也够（见 prune_eggs），避免「单轮漏采集」被当成已拾取。
        if cur_ids is not None:
            try:
                kid = int(key[len(prefix):])
            except Exception:
                kid = None
            if kid is not None:
                try:
                    miss = int(e.get('miss') or 0)
                except Exception:
                    miss = 0
                new_miss = 0 if kid in cur_ids else miss + 1
                if new_miss != miss:
                    e['miss'] = new_miss
                    changed = True
    return changed


EGG_MISS_ROUNDS = 3       # 连续多少轮没在快照里出现才允许判「已拾取」


def prune_eggs(eggs, acct, mapid, cur_ids, allow=True, min_miss=None):
    """删除「已在判定半径内连续停留够久 且连续多轮不在 eggs.txt」的蛋（确认已拾取）。

    ``allow`` 是调用方算出来的证据门槛（见 :func:`prune_evidence`）：
    只有心跳新鲜、state=world、会话/周期/账号/地图全部一致、且 eggs.txt 读取成功时
    才允许传 True。传 False 时只刷新 minD/dwell，不删任何条目。

    ``min_miss``：要求「连续多少轮缺席」才删（默认 :data:`EGG_MISS_ROUNDS`）。
    2026-12-09 的真实事故：蛋被 spawner 规则误过滤，快照里连续几轮没有它，
    而玩家正站在 0.65 米内、dwell 早就达标 → 一条还在的蛋被当成「已拾取」删掉。
    加了这道门槛后，单轮/少轮漏采集不会立刻删，只有持续缺席才认。

    不按时间过期（蛋长期封存）；只处理当前 acct|map。返回是否发生改动。
    """
    if not allow:
        return False
    need = EGG_MISS_ROUNDS if min_miss is None else int(min_miss)
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return False
    prefix = '%s|%s|' % (acct_s, map_s)
    changed = False
    for key in [k for k in eggs if isinstance(k, str) and k.startswith(prefix)]:
        try:
            kid = int(key[len(prefix):])
        except Exception:
            continue
        if kid in cur_ids:
            continue
        try:
            dwell = float(eggs[key].get('dwell', 0.0))
        except Exception:
            dwell = 0.0
        try:
            miss = int(eggs[key].get('miss') or 0)
        except Exception:
            miss = 0
        if dwell >= CAPTURE_DWELL_SEC and miss >= need:
            del eggs[key]
            changed = True
    return changed


def prune_evidence(player_meta, eggs_meta, hb, acct, mapid, now=None):
    """蛋自动删除的证据门槛 → (allowed, reason)。

    只有下面全部成立才算「可信快照」：
      1. heartbeat 存在且新鲜；
      2. heartbeat 的 ``state`` 是 world（loading/标题界面不算）；
      3. session / cycle 三方一致（player / eggs / heartbeat）；
      4. heartbeat 的 acct / map 与当前处理的一致。
    旧版 mod（没有 heartbeat）降级为「只显示、不自动删除」。
    """
    if now is None:
        now = time.time()
    if not hb:
        return False, '缺少 heartbeat（旧版 mod）：只显示，不自动删除'
    if not heartbeat_fresh(hb, HEARTBEAT_MAX_AGE, now):
        return False, 'heartbeat 已超时'
    state = str(hb.get('state') or 'world').strip().lower()
    if state != 'world':
        return False, '游戏状态=%s（不在世界）' % (hb.get('state') or '?')
    sstate, detail = session_state(player_meta, eggs_meta, hb=hb, now=now)
    if sstate != 'live':
        return False, '会话不可用：%s %s' % (sstate, detail)
    hb_acct = _norm_token(hb.get('acct'))
    hb_map = _norm_token(hb.get('map'))
    cur_acct = _norm_token(acct)
    cur_map = _norm_token(mapid)
    if hb_acct and cur_acct and hb_acct != cur_acct:
        return False, 'heartbeat 账号 %s 与当前 %s 不一致' % (hb_acct, cur_acct)
    if hb_map and cur_map and hb_map != cur_map:
        return False, 'heartbeat 地图 %s 与当前 %s 不一致' % (hb_map, cur_map)
    return True, ''


# --------------------------------------------------------------------------
# 纯文本排版（便于单测，不依赖 Tk）
# --------------------------------------------------------------------------
def format_kibos(rows, px, pz, track_ids=None):
    """奇波区文本行（与悬浮窗 radar.ps1 一致的显示规则）。

    - 总数 N ≤ 5：全部显示；
    - N > 5：首行「奇波 共 N 只」，下面只显示距离最近的 4 只；
    - 距离 = 与玩家的水平距离 hypot(dx,dz)，升序（纯距离，不区分当帧/记忆）；
    - 玩家坐标未知时按 id 排序，详情不带距离；
    - track_ids 非空时只统计/显示这些 id。
    """
    track = set(track_ids or [])
    rows = [r for r in rows if (not track or r[0] in track)]
    have_player = px is not None and pz is not None
    if have_player:
        rows = sorted(rows, key=lambda r: math.hypot(r[1] - px, r[3] - pz))
    else:
        rows = sorted(rows, key=lambda r: r[0])

    total = len(rows)
    if total == 0:
        return ['奇波 -- (追踪无匹配)' if track else '奇波 --']

    detail = rows if total <= MAX_KIBO_FULL else rows[:MAX_KIBO_DETAIL]
    out = []
    if total > MAX_KIBO_FULL:
        out.append('奇波 共 %d 只' % total)
    for (kid, kx, ky, kz) in detail:
        if have_player:
            d = math.hypot(kx - px, kz - pz)
            out.append('奇波 %d (%.0f,%.0f) %.0fm %s'
                       % (kid, kx, kz, d, compass(kx - px, kz - pz)))
        else:
            out.append('奇波 %d (%.0f,%.0f)' % (kid, kx, kz))
    return out


def format_kibos_merged(targets, known, acct, mapid, px, pz, track_ids=None):
    """奇波区文本（当帧 + known 历史合并，沿用 折叠规则）。

    - 当帧：`奇波 (x,z) dm 方位`；只在历史里的：`奇波* (x,z) dm 方位`
    - 按与玩家的水平距离升序；玩家未知时按 id 升序
    - 总数 ≤5 全显示；>5 首行 `奇波 共 N 只` + 最近 4 只
    - track_ids 非空时只保留这些 id（当帧与历史都过滤）
    """
    acct_s, map_s = _norm_token(acct), _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return ['奇波 --（账号/地图未知）']
    prefix = '%s|%s|' % (acct_s, map_s)
    track = set(track_ids or [])
    cur_ids = set()
    items = []
    for row in targets or []:
        try:
            kid, x, y, z = row
            kid = int(kid)
            x = float(x)
            z = float(z)
        except Exception:
            continue
        cur_ids.add(kid)
        items.append((kid, x, z, True))
    for key, e in (known or {}).items():
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        try:
            kid = int(key[len(prefix):])
            x = float(e.get('x'))
            z = float(e.get('z'))
        except Exception:
            continue
        if kid in cur_ids:
            continue
        items.append((kid, x, z, False))
    if track:
        items = [it for it in items if it[0] in track]

    have_player = px is not None and pz is not None
    rows = []
    for (kid, x, z, is_cur) in items:
        if have_player:
            d = math.hypot(x - px, z - pz)
            rows.append((d, kid, x, z, is_cur, compass(x - px, z - pz)))
        else:
            rows.append((None, kid, x, z, is_cur, ''))
    rows.sort(key=lambda r: (r[0] is None,
                             r[0] if r[0] is not None else 0.0, r[1]))

    total = len(rows)
    if total == 0:
        return ['奇波 -- (追踪无匹配)' if track else '奇波 --']
    detail = rows if total <= MAX_KIBO_FULL else rows[:MAX_KIBO_DETAIL]
    out = []
    if total > MAX_KIBO_FULL:
        out.append('奇波 共 %d 只' % total)
    for d, kid, x, z, is_cur, dirw in detail:
        mark = '' if is_cur else '*'
        if have_player:
            out.append('奇波%s (%.0f,%.0f) %.0fm %s' % (mark, x, z, d, dirw))
        else:
            out.append('奇波%s (%.0f,%.0f)' % (mark, x, z))
    return out


def _item_detail(it):
    """单条交互物明细，旧格式末尾不带 sId。"""
    kind, x, z, d, dr, sid = it
    line = '(%.0f,%.0f) %.0fm %s' % (x, z, d, dr)
    if sid is None:
        return '  ' + line
    if sid == 0:
        return '  ' + line + ' sId=未知'
    return '  ' + line + ' sId=%d' % sid


def _sid_name(sid):
    return 'sId=未知' if sid == 0 else 'sId=%d' % sid


def format_interacts(items, sel, track_sids=None):
    """交互物区文本行（只显示蛋，按 sId 分组）。

    注意：起蛋表数据源改为 eggs.json（见 format_egg_library），
    本函数保留供旧逻辑 / 外部脚本使用，GUI 不再调用。

    - 只有一种 sId（含旧格式无 sId）时，逐条列明细并带 sId 后缀；
    - 有多种 sId 时，按 sId 汇总成「xN 最近 …」；
    - sId=0 归入「未知」；蛋勾选关闭时整区为空。
    """
    track = set(track_sids or [])
    if track:
        items = [it for it in items if it[5] is not None and it[5] in track]

    lines = []
    for kind in KIND_ORDER:
        if not sel.get(kind, True):
            continue
        sub = sorted([it for it in items if it[0] == kind], key=lambda t: t[3])
        if not sub:
            continue

        groups = {}
        for it in sub:
            sid = it[5] if (it[5] is not None and it[5] != 0) else 0
            groups.setdefault(sid, []).append(it)

        if len(groups) <= 1:
            lines.append('%s %d 个:' % (KIND_LABEL[kind], len(sub)))
            for it in sub[:MAX_ITEM_ROWS]:
                lines.append(_item_detail(it))
        else:
            lines.append('%s %d 个 (sId 细分):' % (KIND_LABEL[kind], len(sub)))
            ordered = sorted(groups.items(), key=lambda kv: kv[1][0][3])
            for sid, its in ordered[:MAX_SID_GROUPS]:
                near = its[0]
                lines.append('  %s x%d 最近 (%.0f,%.0f) %.0fm %s'
                             % (_sid_name(sid), len(its), near[1], near[2],
                                near[3], near[4]))
            if len(ordered) > MAX_SID_GROUPS:
                lines.append('  …另 %d 类' % (len(ordered) - MAX_SID_GROUPS))

    if not lines:
        return ['蛋 -- (追踪无匹配)' if track else '蛋 --']
    return lines


def _norm_token(v):
    """规整 acct/map 字符串：去空白、数字统一成整数文本（'101.0' → '101'）。"""
    s = str(v if v is not None else '').strip()
    if not s:
        return ''
    try:
        f = float(s)
        if f == int(f):
            return str(int(f))
    except Exception:
        pass
    return s


def format_egg_library(eggs, acct, mapid, px, pz, max_rows=MAX_EGG_ROWS):
    """蛋区文本行（数据源 = eggs.json 里当前 acct|map 的全部蛋）。

    - 第一行「蛋 共 N 个」（总数置顶）；
    - 每条「#id (x,z) 距离m 方位」，距离为与玩家的水平距离 hypot(dx,dz)；
    - 按距离从近到远；玩家坐标未知时距离/方位显示 --；
    - 超过 max_rows 行折叠为「…另有 N 个」；
    - acct/map 未知 → 「蛋 --（账号/地图未知）」；库缺失/损坏 → 「蛋 共 0 个」。
    """
    acct_s = _norm_token(acct)
    map_s = _norm_token(mapid)
    if not acct_s or not map_s or acct_s == '0' or map_s == '0':
        return ['蛋 --（账号/地图未知）']
    if not isinstance(eggs, dict):
        return ['蛋 共 0 个']

    prefix = '%s|%s|' % (acct_s, map_s)
    have_player = px is not None and pz is not None
    rows = []
    for key, val in eggs.items():
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        if not isinstance(val, dict):
            continue
        try:
            eid = int(key[len(prefix):])
            x = float(val.get('x'))
            z = float(val.get('z'))
        except Exception:
            continue
        if have_player:
            d = math.hypot(x - px, z - pz)
            rows.append((d, eid, x, z, compass(x - px, z - pz)))
        else:
            rows.append((None, eid, x, z, ''))

    rows.sort(key=lambda r: (r[0] is None,
                             r[0] if r[0] is not None else 0.0, r[1]))
    total = len(rows)
    out = ['蛋 共 %d 个' % total]
    for d, eid, x, z, dirw in rows[:max_rows]:
        if d is None:
            out.append('#%d (%.0f,%.0f) --m --' % (eid, x, z))
        else:
            out.append('#%d (%.0f,%.0f) %.0fm %s' % (eid, x, z, d, dirw))
    if total > max_rows:
        out.append('…另有 %d 个' % (total - max_rows))
    return out


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
class App:
    def __init__(self, root):
        self.root = root
        self.root.title('Kibo Tool 1.0.3')
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.attributes('-alpha', DEFAULT_ALPHA)
        self.root.configure(bg=BG)
        self.root.geometry('+16+420')
        try:
            self.root.minsize(340, 320)
        except Exception:
            pass

        self.map_labels = load_map_labels()
        self.acct_labels = {}
        self.sel = {'E': True}  # 只剩「蛋」开关
        self.cfg = load_config()
        self.track_kibo = list(self.cfg['track']['kibo_ids'])
        self.drag = None
        self.resize = None

        # known 历史库（内存 + 节流写盘）
        self.known = load_known()
        self.known_dirty = False
        self.known_saved_at = 0.0
        # 1.0.1：上一帧的 (acct, mapid, rows)，用于切图时做记忆快照
        self._known_ctx = None
        # dwell 计时用的上一帧时间戳
        self._known_last_tick = 0.0
        self.egg_dirty = False
        self.egg_saved_at = 0.0
        self._egg_data = None
        self._egg_sync_at = 0.0

        # 建库（扫描）状态
        self.scanning = False
        self.scan_after = None
        self.scan_click_ts = 0.0
        self.scan_base_done_ts = 0.0
        # 本次扫描的 scan_id（从点击后新写出的 scan-progress.txt 记住），
        # None = 还没读到 / 旧版 mod 不写 scan_id，退回 finished_at + ok 判断
        self.scan_id = None
        self.scan_progress_sig = ''
        self._dialog_ref = None

        # 底部控件先 pack（side='bottom'），保证窗口放大时它们不被挤出
        self._build_bottom()
        self._build_opts()
        self._build_track()

        header = tk.Frame(root, bg=BG)
        header.pack(side='top', fill='x', padx=6, pady=(4, 0))
        self.tag = tk.Label(header, text='用户1 未知地图', fg=FG_BLUE, bg=BG, font=FONT_B)
        self.tag.pack(side='left')
        tk.Button(header, text='×', command=self._on_close, bg=BG, fg=FG_DIM,
                  bd=0, activebackground=BG, activeforeground='#fff',
                  font=FONT_B).pack(side='right')

        self.player = tk.Label(root, text='我 (-,-)', fg=FG_GOLD, bg=BG,
                               font=('Microsoft YaHei UI', 9, 'bold'), anchor='w')
        self.player.pack(side='top', fill='x', padx=8)

        kf, self.kibo_box = self._section(' 特殊奇波 ', FG_GOLD, 5)
        self._build_scan()
        itf, self.item_box = self._section(' 交互物 ', FG_GREEN, 9)

        self.root.bind('<Button-1>', self.drag_start)
        self.root.bind('<B1-Motion>', self.drag_move)
        self.root.bind('<Destroy>', self._on_destroy)
        # 无边框窗口没有系统 ×，但保留协议回调，方便 Alt+F4 等路径也走同一套收尾
        try:
            self.root.protocol('WM_DELETE_WINDOW', self._on_close)
        except Exception:
            pass

        # 初始位置夹在屏幕内（窗口比原来高）
        try:
            self.root.update_idletasks()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            x = max(0, min(16, sw - w))
            y = max(0, min(420, sh - h - 48))
            self.root.geometry('+%d+%d' % (x, y))
        except Exception:
            pass

        self.refresh()

    # ---- 布局 ----
    def _section(self, title, color, height):
        lf = tk.LabelFrame(self.root, text=title, fg=color, bg=BG, font=FONT_B, bd=1)
        lf.pack(side='top', fill='both', expand=True, padx=6, pady=3)
        box = tk.Text(lf, height=height, width=52, bg=BG, fg=color, bd=0,
                      font=FONT, state='disabled', wrap='none', highlightthickness=0)
        box.pack(fill='both', expand=True, padx=2, pady=2)
        return lf, box

    def _build_opts(self):
        """交互物区开关：只保留「蛋」（采集 / 攻击采集已随 radar 改动删除）。"""
        opts = tk.Frame(self.root, bg=BG)
        opts.pack(side='bottom', fill='x', padx=8, pady=(0, 2))
        var = tk.BooleanVar(value=True)
        tk.Checkbutton(opts, text=KIND_LABEL['E'], variable=var, fg='#ccc', bg=BG,
                       selectcolor='#222', activebackground=BG,
                       activeforeground=FG_GREEN, bd=0, highlightthickness=0,
                       font=FONT_S,
                       command=lambda v=var: self.toggle('E', v)).pack(side='left', padx=4)

    def _build_track(self):
        tf = tk.LabelFrame(self.root, text=' 追踪 ', fg=FG_BLUE, bg=BG, font=FONT_B, bd=1)
        tf.pack(side='bottom', fill='x', padx=6, pady=3)

        row = tk.Frame(tf, bg=BG)
        row.pack(fill='x', padx=4, pady=(2, 2))
        # grid + 列权重：窗口拉窄时输入框收缩，按钮不会被挤出
        row.columnconfigure(1, weight=1)
        row.columnconfigure(3, weight=1)

        tk.Label(row, text='奇波ID', fg=FG_DIM, bg=BG, font=FONT_S).grid(
            row=0, column=0, sticky='w')
        self.kibo_entry = tk.Entry(row, width=10, bg=BG_FIELD, fg=FG_GOLD, bd=0,
                                   relief='flat', font=FONT_S, insertbackground=FG_GOLD,
                                   highlightthickness=1, highlightbackground='#1f2530',
                                   highlightcolor=FG_BLUE)
        self.kibo_entry.grid(row=0, column=1, sticky='ew', padx=(2, 8), ipady=2)
        self.kibo_entry.insert(0, ','.join(str(i) for i in self.track_kibo))
        self.kibo_entry.bind('<Return>', lambda e: self.apply_track())

        tk.Button(row, text='应用', command=self.apply_track, bg=BG_BTN, fg=FG_GREEN,
                  bd=0, activebackground='#243040', activeforeground='#fff',
                  font=FONT_S, padx=8).grid(row=0, column=2)

        self.track_status = tk.Label(tf, text=self._track_desc(), fg=FG_DIM, bg=BG,
                                     font=FONT_S, anchor='w')
        self.track_status.pack(fill='x', padx=6, pady=(0, 3))

    def _build_bottom(self):
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(side='bottom', fill='x', padx=8, pady=(2, 4))

        self.top_var = tk.BooleanVar(value=True)
        tk.Checkbutton(bar, text='置顶', variable=self.top_var, fg='#ccc', bg=BG,
                       selectcolor='#222', activebackground=BG, activeforeground=FG_GOLD,
                       bd=0, highlightthickness=0, font=FONT_S,
                       command=self.toggle_topmost).pack(side='left', padx=(0, 8))

        tk.Label(bar, text='透明度', fg=FG_DIM, bg=BG, font=FONT_S).pack(side='left')
        self.alpha_scale = tk.Scale(bar, from_=0.5, to=1.0, resolution=0.01,
                                    orient='horizontal', showvalue=0, length=110,
                                    bg=BG, fg=FG_GREEN, troughcolor=BG_BTN,
                                    activebackground=FG_GOLD, sliderrelief='flat',
                                    bd=0, highlightthickness=0, font=FONT_S,
                                    command=self.set_alpha)
        self.alpha_scale.set(DEFAULT_ALPHA)
        self.alpha_scale.pack(side='left', padx=(2, 4))

        self.alpha_label = tk.Label(bar, text='%d%%' % round(DEFAULT_ALPHA * 100),
                                    fg=FG_GREEN, bg=BG, font=FONT_S, width=4, anchor='w')
        self.alpha_label.pack(side='left')

        grip = tk.Label(bar, text='◢', fg='#4a5364', bg=BG,
                        font=('Segoe UI', 10))
        grip.pack(side='right', padx=(0, 2))
        grip.bind('<Button-1>', self.resize_start)
        grip.bind('<B1-Motion>', self.resize_move)

    def _build_scan(self):
        """建库按钮 + 等待态状态行 + 进度条（放在蛋/交互物区上方）。"""
        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(side='top', fill='x', padx=6, pady=(0, 0))

        row = tk.Frame(wrap, bg=BG)
        row.pack(fill='x')
        self.btn_scan = tk.Button(row, text='扫描建库', command=self.on_scan_click,
                                  bg=BG_BTN, fg=FG_GOLD, bd=0,
                                  activebackground='#243040',
                                  activeforeground='#fff',
                                  disabledforeground='#5f6673',
                                  font=FONT_S, padx=8)
        self.btn_scan.pack(side='left')

        self.scan_status = tk.Label(row, text='建库：读取当前场景蛋 → 写入历史库',
                                    fg=FG_DIM, bg=BG, font=FONT_S, anchor='w')
        self.scan_status.pack(side='left', fill='x', expand=True, padx=(8, 0))

        self.scan_canvas = tk.Canvas(wrap, height=4, bg=BG, bd=0,
                                     highlightthickness=0)
        self.scan_canvas.pack(fill='x', pady=(2, 0))
        self._set_progress(0.0)

    # ---- 建库（扫描）流程 ----
    SCAN_CONFIRM_TEXT = ('建库会清空这张地图的历史蛋记录并重新建立，'
                         '其他地图和账号不受影响。\n'
                         '请先换图/传送到新区域再点——已在内存里的区域再扫没有增量。\n'
                         '扫描约 25 秒，期间会卡顿，无需操作。')
    PHASE_LABEL = {'scanning': '扫描中', 'settling': '收敛中',
                   'collecting': '收集蛋', 'restoring': '恢复视野',
                   'done': '完成', 'aborted': '已中断'}

    def on_scan_click(self):
        if self.scanning:
            return
        self._show_dialog('扫描建库', self.SCAN_CONFIRM_TEXT,
                          [('取消', None), ('开始扫描', self._begin_scan)],
                          FG_GOLD)

    def _done_ts(self):
        try:
            return float(read_scan_done().get('finished_at') or 0)
        except Exception:
            return 0.0

    def _begin_scan(self):
        if self.scanning:
            return
        self.scan_click_ts = time.time()
        self.scan_base_done_ts = self._done_ts()
        # 点击时刻的 progress 快照。scan_id 只从「点击后内容变化的」progress 里取，
        # 否则会把上一次扫描残留的 id 认到这次头上。
        self.scan_id = None
        self.scan_progress_sig = read_text('scan-progress.txt')
        ok, err, code = set_ini_value('scan_once', 1, retries=8)
        if not ok:
            msg = ('写入 mod 配置失败（%s）：\n%s\n\n'
                   '也可以直接在游戏里按 F9 扫描，界面会接管进度。\n\n%s'
                   % (code or 'E-301', err, INI_PATH))
            self.scan_status.config(text='写 ini 失败（%s）' % (code or 'E-301'), fg=FG_WARN)
            self._show_dialog('扫描未启动 · %s' % (code or 'E-301'), msg, [('好', None)], FG_WARN)
            return

        self.scanning = True
        self.btn_scan.config(state='disabled', text='扫描中…')
        self.scan_status.config(text='已发送扫描请求，等待 mod 响应…', fg=FG_GOLD)
        self._set_progress(0.0)
        self._scan_tick()

    def _scan_tick(self):
        """等待态轮询（after 驱动，不阻塞 UI）。"""
        self.scan_after = None
        if not self.scanning:
            return
        try:
            prog = read_scan_progress()
            # scan_id 只认「点击后新写出的」progress。点击时的内容记在
            # scan_progress_sig 里，内容没变说明还是上一次扫描的残留。
            if not self.scan_id:
                prog_text = read_text('scan-progress.txt')
                if prog_text and prog_text != self.scan_progress_sig:
                    sid = str(prog.get('scan_id') or '').strip()
                    if sid:
                        self.scan_id = sid
            phase = str(prog.get('phase', '') or '')
            wall = time.time() - self.scan_click_ts
            shown = wall
            try:
                shown = float(prog.get('elapsed'))
            except Exception:
                pass

            done = read_scan_done()
            try:
                done_ts = float(done.get('finished_at') or 0)
            except Exception:
                done_ts = 0.0
            done_id = str(done.get('scan_id') or '').strip()

            # 以「点击时间 + 点击前旧 done」双基线判断，避免读到上次的 scan-done
            if done_ts >= self.scan_click_ts - 1.0 and done_ts > self.scan_base_done_ts:
                # 先校验 ok。失败分支（WorldAOIMgr 不可用等）只写
                # ok=0 的 scan-done，不会重写 scan-eggs.txt；若直接走完成流程，
                # 会读到上一次遗留的 scan-eggs.txt 并当成本次结果。
                ok = str(done.get('ok') or '').strip()
                if ok != '1':
                    self._abort_scan('扫描失败（mod 返回 ok=%s%s）'
                                     % (ok or '空',
                                        '，' + str(done.get('err'))
                                        if done.get('err') else ''))
                    return
                # 能关联就严格比对。两侧都有 scan_id 却不一致 = 别的扫描
                # （或上次残留）的完成标记，继续等本次的；任一侧缺失（旧版文件 /
                # 读不到 progress）退回 finished_at + ok 旧逻辑，保证向后兼容。
                mismatch = bool(self.scan_id and done_id and self.scan_id != done_id)
                if not mismatch:
                    self._finish_scan(done)
                    return
            if phase == 'aborted':
                self._abort_scan('扫描被中断（mod 被停用或游戏退出）')
                return

            self._update_scan_ui(phase, prog, shown)

            if wall > SCAN_TIMEOUT:
                self._abort_scan('扫描超时（%.0f 秒内未收到完成信号）'
                                 % SCAN_TIMEOUT)
                return
            self.scan_after = self.root.after(SCAN_POLL_MS, self._scan_tick)
        except Exception:
            # 轮询本身异常也不结束等待（交给超时兜底）
            if self.scanning:
                try:
                    self.scan_after = self.root.after(SCAN_POLL_MS, self._scan_tick)
                except Exception:
                    pass

    def _update_scan_ui(self, phase, prog, elapsed):
        try:
            name = self.PHASE_LABEL.get(phase, phase or '等待中')
            self.scan_status.config(
                text='%s · 已用 %.0fs · 蛋 %s · 单位 %s'
                     % (name, elapsed, prog.get('eggs', '-'), prog.get('units', '-')),
                fg=FG_GOLD)
        except Exception:
            pass
        self._set_progress(min(1.0, max(0.0, elapsed / SCAN_EST_SECONDS)))

    def _finish_scan(self, done):
        self._stop_scan_wait()
        # 二次保险。无论从哪条路径进来，ok 不是 '1' 一律不当结果用。
        if str(done.get('ok') or '').strip() != '1':
            self._abort_scan('扫描未成功（ok=%s），已丢弃本次结果'
                             % (str(done.get('ok') or '空')))
            return
        acct = str(done.get('acct') or '').strip()
        mapid = str(done.get('map') or '').strip()
        if not acct or not mapid:
            a2, m2, _rows = read_kibos()
            acct = acct or a2
            mapid = mapid or m2

        entries = read_scan_eggs()
        # 旧入口也要写 cycle，否则这里建出来的库永远带不上周期，
        # 新版 GUI 会把它当成「周期未知」的旧库。
        status, count, total, backup, err = replace_scan_eggs(
            STATE, acct, mapid, entries, cycle=current_cycle())
        ini_ok, ini_err, ini_code = set_ini_value('scan_once', 0, retries=8)
        self._set_progress(1.0, FG_GREEN)
        try:
            self.btn_scan.config(state='normal', text='扫描建库')
        except Exception:
            pass

        lines = []
        if status == 'empty':
            # 空结果保护：不清空、不写盘
            self.scan_status.config(
                text='本次扫描没有发现蛋，已保留原有记录（库里共 %d 个）' % total,
                fg=FG_GOLD)
            lines.append('本次扫描没有发现蛋，已保留原有记录（库里共 %d 个）' % total)
            title, accent = '扫描完成 · 无结果', FG_GOLD
        elif status == 'error':
            self.scan_status.config(text='刷新失败：%s' % err, fg=FG_WARN)
            lines.append('刷新失败：%s' % err)
            title, accent = '扫描结束（有错误）', FG_WARN
        else:
            self.scan_status.config(
                text='建库完成：已刷新 %d 个蛋，库里共 %d 个' % (count, total),
                fg=FG_GREEN)
            lines.append('已刷新 %d 个蛋，库里共 %d 个' % (count, total))
            title, accent = '扫描完成', FG_GREEN
        if backup:
            lines.append('已备份：%s' % os.path.basename(backup))
        if not ini_ok:
            lines.append('注意：scan_once 写回 0 失败（%s）' % ini_err)
        lines.append('')
        lines.append('扫描结果：蛋 %s · 单位 %s · 地图 %s'
                     % (done.get('eggs', '-'), done.get('units', '-'),
                        map_name(self.map_labels, mapid)))
        self._show_dialog(title, '\n'.join(lines), [('好', None)], accent)

    def _abort_scan(self, reason):
        self._stop_scan_wait()
        ini_ok, ini_err, ini_code = set_ini_value('scan_once', 0, retries=8)
        msg = reason
        if not ini_ok:
            msg += '\n\n注意：scan_once 写回 0 失败（%s）' % ini_err
        self.scan_status.config(text=reason, fg=FG_WARN)
        self._set_progress(0.0)
        self._show_dialog('扫描未完成', msg, [('好', None)], FG_WARN)

    def _stop_scan_wait(self):
        self.scanning = False
        if self.scan_after is not None:
            try:
                self.root.after_cancel(self.scan_after)
            except Exception:
                pass
            self.scan_after = None
        try:
            self.btn_scan.config(state='normal', text='扫描建库')
        except Exception:
            pass

    def _set_progress(self, frac, color=None):
        try:
            c = self.scan_canvas
            c.delete('all')
            w = c.winfo_width()
            if w <= 1:
                w = c.winfo_reqwidth()
            if w <= 1:
                w = 300
            h = 4
            c.create_rectangle(0, 0, w, h, fill='#151a22', outline='')
            fw = int(w * max(0.0, min(1.0, frac)))
            if fw > 0:
                c.create_rectangle(0, 0, fw, h, fill=color or FG_GOLD, outline='')
        except Exception:
            pass

    # ---- 深色弹窗 ----
    def _show_dialog(self, title, message, buttons, accent=None, wraplength=410):
        accent = accent or FG_GOLD
        if self._dialog_ref is not None:
            try:
                self._dialog_ref.lift()
                return
            except Exception:
                self._dialog_ref = None
        try:
            dlg = tk.Toplevel(self.root)
        except Exception:
            return
        self._dialog_ref = dlg
        dlg.overrideredirect(True)
        dlg.attributes('-topmost', True)
        dlg.configure(bg=BG)

        outer = tk.Frame(dlg, bg=BG, highlightthickness=1,
                         highlightbackground=accent)
        outer.pack(fill='both', expand=True)
        tk.Label(outer, text=title, fg=accent, bg=BG, font=FONT_B,
                 anchor='w').pack(fill='x', padx=12, pady=(10, 4))
        tk.Label(outer, text=message, fg='#d8dde6', bg=BG, font=FONT,
                 justify='left', anchor='w', wraplength=wraplength).pack(
                     fill='x', padx=12, pady=(0, 10))

        brow = tk.Frame(outer, bg=BG)
        brow.pack(fill='x', padx=12, pady=(0, 10))

        def close_then(cb):
            self._close_dialog()
            if cb is not None:
                try:
                    self.root.after(10, cb)
                except Exception:
                    pass

        for label, cb in reversed(buttons):
            tk.Button(brow, text=label,
                      command=lambda cb=cb: close_then(cb),
                      bg=BG_BTN, fg=FG_GREEN if cb else '#bbbbbb', bd=0,
                      activebackground='#243040', activeforeground='#fff',
                      font=FONT_S, padx=12).pack(side='right', padx=(6, 0))

        dlg.bind('<Escape>', lambda e: close_then(None))
        pos = {'p': None}

        def ds(e):
            pos['p'] = (e.x_root, e.y_root, dlg.winfo_x(), dlg.winfo_y())

        def dm(e):
            if not pos['p']:
                return
            sx, sy, wx, wy = pos['p']
            dlg.geometry('+%d+%d' % (wx + e.x_root - sx, wy + e.y_root - sy))
        dlg.bind('<Button-1>', ds)
        dlg.bind('<B1-Motion>', dm)

        try:
            dlg.update_idletasks()
            w = dlg.winfo_width()
            h = dlg.winfo_height()
            sw = dlg.winfo_screenwidth()
            sh = dlg.winfo_screenheight()
            dlg.geometry('+%d+%d' % (max(0, (sw - w) // 2),
                                     max(0, (sh - h) // 2)))
            dlg.focus_force()
            dlg.grab_set()
        except Exception:
            pass

    def _close_dialog(self):
        dlg = self._dialog_ref
        self._dialog_ref = None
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

    # ---- 交互 ----
    def toggle(self, kind, var):
        try:
            self.sel[kind] = bool(var.get())
        except Exception:
            pass
        self.render()

    def toggle_topmost(self):
        try:
            self.root.attributes('-topmost', bool(self.top_var.get()))
        except Exception:
            pass

    def set_alpha(self, value):
        try:
            a = max(0.5, min(1.0, float(value)))
            self.root.attributes('-alpha', a)
            self.alpha_label.config(text='%d%%' % round(a * 100))
        except Exception:
            pass

    def apply_track(self):
        try:
            kibo_raw = self.kibo_entry.get()
            kibo_ids = int_list(kibo_raw)
            bad = []
            if kibo_raw.strip() and not kibo_ids:
                bad.append('奇波ID')
            if bad:
                self.track_status.config(text='%s 输入无效，未保存' % '、'.join(bad),
                                         fg=FG_WARN)
                return

            self.cfg.setdefault('track', {})
            self.cfg['track']['kibo_ids'] = kibo_ids
            self.track_kibo = list(kibo_ids)
            ok = save_config(self.cfg)

            self.kibo_entry.delete(0, 'end')
            self.kibo_entry.insert(0, ','.join(str(i) for i in kibo_ids))

            if ok:
                self.track_status.config(text=self._track_desc(), fg=FG_DIM)
            else:
                self.track_status.config(text='config.json 写入失败（本次仍生效）',
                                         fg=FG_WARN)
            self.render()
        except Exception:
            pass

    def _track_desc(self):
        parts = []
        if self.track_kibo:
            parts.append('奇波 %d 个' % len(self.track_kibo))
        if not parts:
            return '追踪：全部（输入逗号分隔的 ID 后点「应用」）'
        return '追踪：' + ' / '.join(parts)

    # ---- 拖动 / 拉伸 ----
    def drag_start(self, e):
        try:
            # 输入框、文本区、滑块、按钮上的按下不触发窗口拖动
            if isinstance(e.widget, (tk.Entry, tk.Text, tk.Scale,
                                     tk.Checkbutton, tk.Button)):
                self.drag = None
                return
            self.drag = (e.x_root, e.y_root,
                         self.root.winfo_x(), self.root.winfo_y())
        except Exception:
            self.drag = None

    def drag_move(self, e):
        if not self.drag:
            return
        try:
            sx, sy, wx, wy = self.drag
            self.root.geometry('+%d+%d' % (wx + e.x_root - sx, wy + e.y_root - sy))
        except Exception:
            pass

    def resize_start(self, e):
        try:
            self.resize = (e.x_root, e.y_root,
                           self.root.winfo_width(), self.root.winfo_height())
        except Exception:
            self.resize = None

    def resize_move(self, e):
        if not self.resize:
            return
        try:
            sx, sy, w0, h0 = self.resize
            w = max(320, w0 + e.x_root - sx)
            h = max(280, h0 + e.y_root - sy)
            self.root.geometry('%dx%d' % (w, h))
        except Exception:
            pass

    # ---- 渲染 ----
    def refresh(self):
        try:
            self.render()
        except Exception:
            pass
        try:
            self.root.after(REFRESH_MS, self.refresh)
        except Exception:
            pass

    def render(self):
        self.render_player()
        self.render_kibos()
        self.render_items()

    def render_player(self):
        try:
            px, pz, py = read_player()
            if px is None:
                text = '我 (-,-)'
            elif py is not None:
                text = '我 (%.0f,%.0f) y=%.0f' % (px, pz, py)
            else:
                text = '我 (%.0f,%.0f)' % (px, pz)
            self.player.config(text=text)
        except Exception:
            pass

    def render_kibos(self):
        """奇波区：当帧 + known 历史合并显示，并维护 known.json。

        1.0.1：记忆表只在「切图 / 切号」瞬间写入 —— 用离开前最后一帧的
        targets 做快照。逐帧写入会把只活 1~2 帧的幽灵目标也记进库，而它们距离很远，
        永远碰不到删除规则。
        """
        try:
            px, pz, _py = read_player()
            acct, mapid, rows = read_kibos()
            self._update_tag(acct, mapid)

            prev = self._known_ctx
            if prev is not None and (acct, mapid) != (prev[0], prev[1]):
                if snapshot_known(self.known, prev[0], prev[1], prev[2]):
                    self.known_dirty = True
            self._known_ctx = (acct, mapid, rows)

            # dwell 需要真实时间增量：用上一帧的时间戳，异常时退回标称刷新周期
            now_t = time.time()
            dt = now_t - self._known_last_tick if self._known_last_tick else 0.0
            if dt <= 0 or dt > (REFRESH_MS / 1000.0) * 5:
                dt = REFRESH_MS / 1000.0
            self._known_last_tick = now_t
            # / 玩家坐标与目标列表必须同属一个新鲜会话才允许累计 dwell。
            # 判活看 heartbeat；旧版文件没有 #session 头 → 按「未知」降级放行。
            allow_dwell = session_ok(read_meta('player.txt'),
                                     read_meta('targets.txt'),
                                     hb=read_heartbeat(), now=now_t)
            if maintain_known(self.known, acct, mapid, px, pz, dt=dt,
                              allow_dwell=allow_dwell):
                self.known_dirty = True
            self._flush_known()
            self.set_text(self.kibo_box,
                          '\n'.join(format_kibos_merged(
                              rows, self.known, acct, mapid, px, pz,
                              self.track_kibo)))
        except Exception:
            pass

    def _flush_known(self, force=False):
        """known.json 写盘（有变化 + 2 秒节流）。"""
        try:
            if not self.known_dirty:
                return
            now = time.time()
            if not force and now - self.known_saved_at < KNOWN_SAVE_SECONDS:
                return
            if save_known(self.known):
                self.known_dirty = False
                self.known_saved_at = now
        except Exception:
            pass

    def _sync_eggs(self, acct, mapid):
        """蛋拾取删除：在判定半径内连续停留够久 且不在当帧 eggs.txt → 删。"""
        try:
            now = time.time()
            if now - self._egg_sync_at < EGG_SYNC_SECONDS:
                return
            # 实际间隔作为 dwell 增量；首次或长时间阻塞时退回标称周期
            dt = now - self._egg_sync_at if self._egg_sync_at else EGG_SYNC_SECONDS
            if dt <= 0 or dt > EGG_SYNC_SECONDS * 5:
                dt = EGG_SYNC_SECONDS
            self._egg_sync_at = now
            eggs_path = state_file('eggs.txt')
            if not eggs_path or not os.path.exists(eggs_path):
                return  # 当帧文件缺失时不判断拾取，避免误删
            data, _err = load_eggs_cached()
            if data is None:
                return
            self._egg_data = data
            # 先刷新 minD / dwell（radar.ps1 下线后没人维护），再判定拾取删除
            px, pz, _py = read_player()
            player_meta = read_meta('player.txt')
            eggs_meta = read_meta('eggs.txt')
            hb = read_heartbeat()
            allow_dwell = session_ok(player_meta, eggs_meta, hb=hb, now=now)
            changed = update_eggs_min_d(data, acct, mapid, px, pz, dt=dt,
                                        allow_dwell=allow_dwell)
            allow_prune, _why = prune_evidence(player_meta, eggs_meta, hb,
                                               acct, mapid, now=now)
            cur, read_ok = read_eggs_txt_ids()
            snap_state, _snap_reason, _snap_age = read_snapshot(now=now)
            if allow_prune and (not read_ok or snap_state != 'valid'):
                allow_prune = False
            if allow_prune and prune_eggs(data, acct, mapid, cur):
                changed = True
            if changed:
                self.egg_dirty = True
                self._flush_eggs()
        except Exception:
            pass

    def _flush_eggs(self, force=False):
        """eggs.json 写盘（有变化 + 2 秒节流，不生成备份）。"""
        try:
            if not self.egg_dirty:
                return
            now = time.time()
            if not force and now - self.egg_saved_at < KNOWN_SAVE_SECONDS:
                return
            data = self._egg_data
            if data is None:
                data, _err = load_eggs_cached()
            if data is None:
                return
            _backup, err = _write_eggs_file(eggs_path(), data, backup=False)
            if not err:
                self.egg_dirty = False
                self.egg_saved_at = now
        except Exception:
            pass

    def _on_close(self):
        """点 × 直接结束进程。

        窗口用 overrideredirect 无边框，没有系统关闭按钮，这个 × 是唯一入口。
        旧实现只调 root.destroy()，实测有残留进程的情况（用户不会去任务管理器找），
        所以这里先落盘、取消定时器，再 os._exit(0) 兜底。
        """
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
        try:
            if event.widget is not self.root:
                return
        except Exception:
            return
        self._flush_known(force=True)
        self._flush_eggs(force=True)

    def _update_tag(self, acct, mapid):
        try:
            if acct not in self.acct_labels:
                self.acct_labels[acct] = '用户%d' % (len(self.acct_labels) + 1)
            name = map_name(self.map_labels, mapid)
            # 首次见到的新地图持久化为真名 /「地图<id>」，不再分配字母别名
            if str(mapid) != '0' and str(mapid) not in self.map_labels:
                self.map_labels[str(mapid)] = name
                try:
                    with open(os.path.join(STATE, 'map-labels.json'), 'w',
                              encoding='utf-8') as f:
                        json.dump(self.map_labels, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass
            self.tag.config(text='%s %s' % (self.acct_labels[acct], name))
        except Exception:
            pass

    def render_items(self):
        """蛋表：eggs.json 里当前 acct|map 的全部蛋，并做拾取删除。"""
        try:
            if not self.sel.get('E', True):
                self.set_text(self.item_box, '蛋 --')
                return
            acct, mapid, _rows = read_kibos()
            self._sync_eggs(acct, mapid)
            data, _err = load_eggs_cached()
            px, pz, _py = read_player()
            self.set_text(self.item_box,
                          '\n'.join(format_egg_library(data or {}, acct, mapid,
                                                       px, pz)))
        except Exception:
            try:
                self.set_text(self.item_box, '蛋 --')
            except Exception:
                pass

    @staticmethod
    def set_text(box, text):
        try:
            box.config(state='normal')
            box.delete('1.0', 'end')
            box.insert('1.0', text)
            box.config(state='disabled')
        except Exception:
            pass


_SINGLETON_SOCK = None


def acquire_single_instance():
    """单实例锁：占住一个本地端口。

    两个 GUI 同时跑时，双方都是「读整个 json → 改 → 写回」，后写的会覆盖先写的，
    known.json / eggs.json 可能丢记录。这里用端口占用做互斥，拿不到就说明已有实例。
    """
    global _SINGLETON_SOCK
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        s.bind(('127.0.0.1', 39571))
        s.listen(1)
        _SINGLETON_SOCK = s
        return True
    except Exception:
        try:
            s.close()
        except Exception:
            pass
        return False


if __name__ == '__main__':
    if not acquire_single_instance():
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, 'Kibo Tool 已经在运行了。\n\n'
                      '请用任务栏/桌面上的那个窗口；\n'
                      '如果找不到，先在任务管理器结束 kibo-tool.exe 再启动。',
                'Kibo Tool', 0x40)
        except Exception:
            pass
        sys.exit(0)
    root = tk.Tk()
    app = App(root)
    root.mainloop()
