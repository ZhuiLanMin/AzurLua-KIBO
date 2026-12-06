#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kibo 离线自测（不启动游戏、不碰真实状态目录）。

覆盖第三方审查报告 §8 里"不需要实机"的那批用例：

  - scan_done_verdict：ok / complete / truncated / aoi_applied / scan_id 三处一致
  - session_state：live / stale / cycle-mismatch / session-mismatch / no-heartbeat / unknown
  - egg_cycle_bucket：today / stale / unknown
  - 04:00 周期边界公式（03:59 属于前一天、04:01 属于当天）
  - read_scan_eggs_meta：解析 #scan_id 与数据行
  - 损坏三态：load_eggs_cached / load_known 必须报错而不是静默空
  - 契约校验：对 fixtures\\state 跑 check_state.py 必须 exit 0

用法：
    python tools\\selftest.py
退出码 0 = 全过，1 = 有失败。
"""

from __future__ import annotations

import os
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'kibo-tool'))

import kibo_tool as core  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name, fn):
    global PASS, FAIL
    try:
        fn()
    except AssertionError as exc:
        FAIL += 1
        FAILURES.append((name, str(exc)))
        print('  FAIL  %s\n        %s' % (name, exc))
    except Exception as exc:  # noqa: BLE001
        FAIL += 1
        FAILURES.append((name, '%s: %s' % (type(exc).__name__, exc)))
        print('  ERROR %s\n        %s: %s' % (name, type(exc).__name__, exc))
    else:
        PASS += 1
        print('  ok    %s' % name)


# ---------------------------------------------------------------------------
# 1. 扫描完成判定
# ---------------------------------------------------------------------------
def t_verdict_good():
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1',
            'restore_ok': '1', 'scan_id': 'S1', 'eggs': '2'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert ok, reasons


def t_verdict_ok0():
    ok, reasons = core.scan_done_verdict({'ok': '0'}, 'S1', 'S1')
    assert not ok
    assert any('ok=' in r for r in reasons), reasons


def t_verdict_truncated():
    done = {'ok': '1', 'complete': '1', 'truncated': '1', 'aoi_applied': '1', 'scan_id': 'S1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok
    assert any('truncated' in r for r in reasons), reasons


def t_verdict_aoi_unverified():
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '0', 'scan_id': 'S1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok
    assert any('aoi_applied' in r for r in reasons), reasons


def t_verdict_incomplete_enum():
    done = {'ok': '1', 'complete': '0', 'truncated': '0', 'aoi_applied': '1', 'scan_id': 'S1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok
    assert any('complete' in r for r in reasons), reasons


def t_verdict_legacy_missing_fields():
    """旧版 mod 不写 complete 等字段 → 必须拒绝（同包发布，版本要一起升）。"""
    ok, reasons = core.scan_done_verdict({'ok': '1', 'scan_id': 'S1'}, 'S1', 'S1')
    assert not ok
    assert any('缺失' in r for r in reasons), reasons


def t_verdict_scan_id_mismatch():
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1', 'scan_id': 'S1'}
    ok, reasons = core.scan_done_verdict(done, 'S2', 'S1')
    assert not ok
    assert any('scan_id' in r for r in reasons), reasons


def t_verdict_scan_id_missing_one_side():
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1', 'scan_id': 'S1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', None)
    assert not ok, reasons


def t_verdict_scan_id_all_missing():
    """三处 scan_id 全缺也必须拒绝（复审 P2-2；旧实现 any() 会放行）。"""
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1'}
    ok, reasons = core.scan_done_verdict(done, None, None)
    assert not ok, '三处全缺不应放行'
    assert any('缺失' in r for r in reasons), reasons


# ---------------------------------------------------------------------------
# 2. 会话 / 周期判定
# ---------------------------------------------------------------------------
NOW = 1796000000.0


def _hb(session='S', cycle='20261205', ts=None):
    return {'session': session, 'cycle': cycle, 'ts': str(NOW if ts is None else ts)}


def t_session_live():
    a = {'session': 'S', 'cycle': '20261205'}
    b = {'session': 'S', 'cycle': '20261205'}
    state, _ = core.session_state(a, b, hb=_hb(), now=NOW)
    assert state == 'live', state


def t_session_stale():
    a = {'session': 'S', 'cycle': '20261205'}
    b = {'session': 'S', 'cycle': '20261205'}
    state, _ = core.session_state(a, b, hb=_hb(ts=NOW - 30), now=NOW)
    assert state == 'stale', state


def t_session_cycle_mismatch():
    a = {'session': 'S', 'cycle': '20261205'}
    b = {'session': 'S', 'cycle': '20261204'}
    state, _ = core.session_state(a, b, hb=_hb(), now=NOW)
    assert state == 'cycle-mismatch', state


def t_session_session_mismatch():
    a = {'session': 'S1', 'cycle': '20261205'}
    b = {'session': 'S2', 'cycle': '20261205'}
    state, _ = core.session_state(a, b, hb=_hb(), now=NOW)
    assert state == 'session-mismatch', state


def t_session_no_heartbeat_degrades():
    a = {'session': 'S', 'cycle': '20261205'}
    b = {'session': 'S', 'cycle': '20261205'}
    state, _ = core.session_state(a, b, hb=None, now=NOW)
    assert state == 'no-heartbeat', state
    assert core.session_ok(a, b, hb=None, now=NOW) is True


def t_session_unknown():
    state, _ = core.session_state({}, {}, hb=None, now=NOW)
    assert state == 'unknown', state


def t_session_stale_blocks_dwell():
    """心跳超时必须拒绝累计 dwell（早期版本的根因不再复现）。"""
    a = {'session': 'S', 'cycle': '20261205'}
    b = {'session': 'S', 'cycle': '20261205'}
    assert core.session_ok(a, b, hb=_hb(ts=NOW - 60), now=NOW) is False


def t_session_static_file_not_punished():
    """目标文件正文不变（#updated 很旧）但心跳新鲜 → 仍应允许 dwell（回归）。"""
    a = {'session': 'S', 'cycle': '20261205', 'updated': str(NOW - 300)}
    b = {'session': 'S', 'cycle': '20261205', 'updated': str(NOW - 300)}
    assert core.session_ok(a, b, hb=_hb(), now=NOW) is True


# ---------------------------------------------------------------------------
# 3. 蛋库周期分桶
# ---------------------------------------------------------------------------
def t_cycle_bucket():
    assert core.egg_cycle_bucket({'cycle': '20261205'}, '20261205') == 'today'
    assert core.egg_cycle_bucket({'cycle': '20261204'}, '20261205') == 'stale'
    assert core.egg_cycle_bucket({}, '20261205') == 'unknown'
    assert core.egg_cycle_bucket({'cycle': '20261205'}, None) == 'unknown'


# ---------------------------------------------------------------------------
# 4. 04:00 周期边界公式（与 main.lua today_str 同一条公式）
# ---------------------------------------------------------------------------
def _cycle_of(local_dt):
    """复刻 main.lua：ymd(unix + 8h - 4h)。local_dt 是 UTC+8 墙上时间。"""
    unix = int(local_dt.replace(tzinfo=timezone(timedelta(hours=8))).timestamp())
    return time.strftime('%Y%m%d', time.gmtime(unix + 8 * 3600 - 4 * 3600))


def t_cycle_boundary_0359():
    assert _cycle_of(datetime(2026, 12, 5, 3, 59)) == '20261204'


def t_cycle_boundary_0401():
    assert _cycle_of(datetime(2026, 12, 5, 4, 1)) == '20261205'


def t_cycle_boundary_midnight_same_cycle():
    """00:00 不再是分界：00:30 与 03:59 属于同一个周期。"""
    assert _cycle_of(datetime(2026, 12, 5, 0, 30)) == _cycle_of(datetime(2026, 12, 5, 3, 59))


def t_cycle_boundary_late_night():
    assert _cycle_of(datetime(2026, 12, 5, 23, 59)) == '20261205'


def t_cycle_boundary_next_day():
    assert _cycle_of(datetime(2026, 12, 6, 4, 1)) == '20261206'


def t_cycle_cold_start_0200_reaches_0400():
    """02:00 启动 → 04:00 之后必须换周期（旧版整天沿用 02:00 那天）。"""
    before = _cycle_of(datetime(2026, 12, 5, 2, 0))
    after = _cycle_of(datetime(2026, 12, 5, 4, 30))
    assert before == '20261204' and after == '20261205', (before, after)


# ---------------------------------------------------------------------------
# 5. 扫描文件解析（临时状态目录）
# ---------------------------------------------------------------------------
def _with_state(files):
    """把 core.STATE 指向一个临时目录，写入给定文件，返回临时目录路径。"""
    tmp = tempfile.mkdtemp(prefix='kibo-selftest-')
    for name, text in files.items():
        with open(os.path.join(tmp, name), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    core.STATE = tmp
    return tmp


OLD_STATE = core.STATE


def _restore_state(tmp):
    core.STATE = OLD_STATE
    shutil.rmtree(tmp, ignore_errors=True)


def t_read_scan_eggs_meta():
    tmp = _with_state({
        'scan-eggs.txt': '#scan_id=1796452675-2899\n10000297,400.4,235.2,216.5\n',
    })
    try:
        sid, rows = core.read_scan_eggs_meta()
        assert sid == '1796452675-2899', sid
        assert len(rows) == 1 and rows[0][0] == 10000297, rows
    finally:
        _restore_state(tmp)


def t_read_scan_eggs_meta_legacy():
    tmp = _with_state({'scan-eggs.txt': '10000297,400.4,235.2,216.5\n'})
    try:
        sid, rows = core.read_scan_eggs_meta()
        assert sid is None, sid
        assert len(rows) == 1, rows
    finally:
        _restore_state(tmp)


def t_broken_eggs_json_reports_error():
    tmp = _with_state({'eggs.json': '{"broken": '})
    try:
        data, err = core.load_eggs_cached()
        assert data is None, 'data=%r（损坏不应返回字典）' % (data,)
        assert err, '必须带错误信息'
    finally:
        _restore_state(tmp)


def t_broken_known_reports_error():
    tmp = _with_state({'known.json': 'not json at all'})
    try:
        data = core.load_known()
        assert data == {}, data
        assert core.KNOWN_LOAD_ERROR, 'KNOWN_LOAD_ERROR 必须非空'
    finally:
        _restore_state(tmp)


def t_empty_eggs_json_is_empty_not_error():
    tmp = _with_state({'eggs.json': '{}\n'})
    try:
        data, err = core.load_eggs_cached()
        assert data == {} and not err, (data, err)
    finally:
        _restore_state(tmp)


def t_replace_scan_eggs_writes_cycle():
    tmp = _with_state({'eggs.json': '{}\n'})
    try:
        status, count, total, _bak, err = core.replace_scan_eggs(
            tmp, '1000000001', '100', [(123, 1.0, 2.0, 3.0)], cycle='20261205')
        assert status == 'replaced', (status, err)
        data, _e = core.load_eggs_cached()
        rec = data['1000000001|100|123']
        assert rec.get('cycle') == '20261205', rec
    finally:
        _restore_state(tmp)


# ---------------------------------------------------------------------------
# 6. 契约校验（真实脚本，跑 fixture）
# ---------------------------------------------------------------------------
def t_contract_version_consistent():
    """契约版本必须在 CONTRACT.md / check_state.py / webcore.py 三处一致。"""
    import re as _re
    paths = {
        'CONTRACT.md': os.path.join(ROOT, 'docs', 'CONTRACT.md'),
        'check_state.py': os.path.join(HERE, 'check_state.py'),
        'webcore.py': os.path.join(HERE, 'webcore.py'),
    }
    found = {}
    for name, path in paths.items():
        with open(path, encoding='utf-8') as f:
            text = f.read()
        m = _re.search(r'契约版本：([0-9.]+)', text) or _re.search(r'CONTRACT_VERSION = "([0-9.]+)"', text)
        assert m, '%s 里找不到契约版本号' % name
        found[name] = m.group(1)
    values = set(found.values())
    assert len(values) == 1, '契约版本不一致: %r' % (found,)
    assert found['CONTRACT.md'] == '1.5', found


def t_prune_gone_basic():
    """同图内清理：目标消失 + 靠近过 → 从记忆库删（2026-12-05 用户实测的回归）。"""
    known = {
        '1|100|4500019': {'x': 0, 'y': 0, 'z': 0, 'seen': '2026-12-05 12:00:00',
                          'minD': 5.96, 'touched': True},
        '1|100|200940': {'x': 0, 'y': 0, 'z': 0, 'seen': '2026-12-05 12:00:00',
                         'minD': 542.0},
    }
    gone = {}
    # 第一帧：只记起点，不删
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=100.0, gone_since=gone) is False
    assert len(known) == 2
    # 不满宽限期：不删
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=101.0, gone_since=gone) is False
    assert len(known) == 2
    # 超过宽限期：删掉靠近过的，保留没靠近过的
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=104.0, gone_since=gone) is True
    assert '1|100|4500019' not in known
    assert '1|100|200940' in known


def t_prune_gone_keeps_visible():
    """目标仍在 targets 里 → 绝不删（哪怕靠近过）。"""
    known = {'1|100|4500019': {'minD': 5.0, 'touched': True}}
    gone = {}
    assert core.prune_known_gone(known, '1', '100', {4500019}, now_ts=200.0, gone_since=gone) is False
    assert core.prune_known_gone(known, '1', '100', {4500019}, now_ts=210.0, gone_since=gone) is False
    assert '1|100|4500019' in known


def t_prune_gone_legacy_min_d():
    """旧库没有 touched 字段时，用 minD <= NEAR_RADIUS 兜底判定「靠近过」。"""
    known = {
        '1|100|4500118': {'minD': 11.43},     # 11 米也常见（交互距离比捕捉宽）
        '1|100|4500166': {'minD': 711.9},     # 没靠近
    }
    gone = {}
    core.prune_known_gone(known, '1', '100', set(), now_ts=300.0, gone_since=gone)
    core.prune_known_gone(known, '1', '100', set(), now_ts=304.0, gone_since=gone)
    assert '1|100|4500118' not in known, 'minD 11.4 应被判定为靠近过并删除'
    assert '1|100|4500166' in known, 'minD 711 不该被删'


def t_prune_gone_flapping_kept():
    """tips 抖动（出现→消失→出现）不该删。"""
    known = {'1|100|4500019': {'minD': 5.0, 'touched': True}}
    gone = {}
    core.prune_known_gone(known, '1', '100', set(), now_ts=400.0, gone_since=gone)
    # 又出现了：清零计时
    core.prune_known_gone(known, '1', '100', {4500019}, now_ts=401.0, gone_since=gone)
    # 再消失：重新计时，不该立刻删
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=402.0, gone_since=gone) is False
    assert '1|100|4500019' in known


# ---------------------------------------------------------------------------
# 3.6 路径解析 / 错误码（不写死任何安装位置）
# ---------------------------------------------------------------------------
def _snapshot_paths():
    return (core.STATE, core.INI_PATH, core.AZURUA_ROOT, core.STATE_SOURCE,
            core.PATH_ROOTS, core._STATE_OVERRIDE)


def _restore_paths(snap):
    (core.STATE, core.INI_PATH, core.AZURUA_ROOT, core.STATE_SOURCE,
     core.PATH_ROOTS, core._STATE_OVERRIDE) = snap


def _make_loader(root, with_leaf=True):
    """造一个最小的 AzurLua 安装目录（enabled.ini + mods + config）+ 可选数据目录。"""
    os.makedirs(os.path.join(root, 'mods', 'kibo.hudrange'), exist_ok=True)
    os.makedirs(os.path.join(root, 'config'), exist_ok=True)
    with open(os.path.join(root, 'enabled.ini'), 'w', encoding='utf-8') as f:
        f.write('[mods]\nkibo.hudrange=1\n')
    if with_leaf:
        leaf = os.path.join(root, 'state', 'kibo.hudrange')
        os.makedirs(leaf, exist_ok=True)
        with open(os.path.join(leaf, 'player.txt'), 'w', encoding='utf-8') as f:
            f.write('1,2,3\n')
    return root


def t_state_dir_normalize():
    base = tempfile.mkdtemp(prefix='kibo-norm-')
    try:
        root = _make_loader(os.path.join(base, 'AzurLuaWhatever'))
        leaf = os.path.join(root, 'state', 'kibo.hudrange')
        assert core.normalize_state_dir(root) == leaf, core.normalize_state_dir(root)
        assert core.normalize_state_dir(os.path.join(root, 'state')) == leaf
        assert core.normalize_state_dir(leaf) == leaf
        assert core.normalize_state_dir(os.path.join(base, 'not-a-loader')) == ''
        # 指向一个「本身就是状态目录」的目录（没有 state\kibo.hudrange 子层）
        flat = os.path.join(base, 'state')
        os.makedirs(flat, exist_ok=True)
        with open(os.path.join(flat, 'heartbeat.txt'), 'w', encoding='utf-8') as f:
            f.write('#ts=1\n')
        assert core.normalize_state_dir(flat) == flat, (
            '目录名恰好是 state 但没有 kibo.hudrange 子层时，应原样当作状态目录')
    finally:
        shutil.rmtree(base, ignore_errors=True)


def t_auto_detect_any_location():
    """任意目录名 / 任意层级 → 自动探测能认出来，并推出 ini 路径。"""
    base = tempfile.mkdtemp(prefix='kibo-detect-')
    snap = _snapshot_paths()
    old_cand, old_cfg = core._candidate_dirs, core.config_candidates
    old_env = os.environ.pop('KIBO_STATE', None)
    try:
        root = _make_loader(os.path.join(base, 'MyAzurLua'))
        core._candidate_dirs = lambda: [root]
        core.config_candidates = lambda: []
        core.resolve_paths()
        assert core.STATE == os.path.join(root, 'state', 'kibo.hudrange'), core.STATE
        assert core.STATE_SOURCE == 'auto', core.STATE_SOURCE
        assert core.INI_PATH == os.path.join(root, 'config', 'kibo.hudrange.ini'), core.INI_PATH
        assert core.state_health()[0] == 'ok'
    finally:
        core._candidate_dirs, core.config_candidates = old_cand, old_cfg
        if old_env is not None:
            os.environ['KIBO_STATE'] = old_env
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_config_stale_path_falls_back():
    """配置里写着不存在的盘符（外发包的旧默认值）→ 必须靠自动探测救回来。"""
    base = tempfile.mkdtemp(prefix='kibo-stale-')
    snap = _snapshot_paths()
    old_cand, old_cfg = core._candidate_dirs, core.config_candidates
    old_env = os.environ.pop('KIBO_STATE', None)
    try:
        root = _make_loader(os.path.join(base, 'AzurLuaMoved'))
        cfg = os.path.join(base, 'server-config.json')
        with open(cfg, 'w', encoding='utf-8') as f:
            json.dump({'state_dir': r'Z:\NoSuchLoader\state\kibo.hudrange'}, f)
        core._candidate_dirs = lambda: [root]
        core.config_candidates = lambda: [cfg]
        core.resolve_paths()
        assert 'AzurLuaMoved' in core.STATE, core.STATE
        assert core.STATE_SOURCE == 'auto', core.STATE_SOURCE
    finally:
        core._candidate_dirs, core.config_candidates = old_cand, old_cfg
        if old_env is not None:
            os.environ['KIBO_STATE'] = old_env
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_known_missing_is_not_error():
    """首次运行（文件/目录都不存在）→ 空库，不报错（1.0.2 的用户投诉点）。"""
    base = tempfile.mkdtemp(prefix='kibo-known-')
    snap = _snapshot_paths()
    try:
        core.STATE = os.path.join(base, 'state', 'kibo.hudrange')
        data = core.load_known()
        assert data == {}, data
        assert core.KNOWN_LOAD_ERROR == '', core.KNOWN_LOAD_ERROR
        assert core.save_known({}) is False, '目录不存在时不能假装写成功'
    finally:
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_ini_missing_fails_fast_with_code():
    """ini 不存在 → 立刻 E-309，不重试、不走 PowerShell、不吐 errno。"""
    base = tempfile.mkdtemp(prefix='kibo-ini-')
    snap = _snapshot_paths()
    try:
        core.INI_PATH = os.path.join(base, 'no-config', 'kibo.hudrange.ini')
        started = time.time()
        ok, err, code = core.set_ini_value('scan_once', 1, retries=8)
        elapsed = time.time() - started
        assert ok is False, '不该成功'
        assert code == 'E-309', code
        assert elapsed < 0.5, '缺少预检，耗时 %.2fs' % elapsed
        assert 'Errno' not in err, err
        assert 'PowerShell' not in err, err
        assert 'kibo.hudrange.ini' in err, err
    finally:
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_state_health_levels():
    snap = _snapshot_paths()
    try:
        core.STATE = ''
        assert core.state_health()[:2] == ('missing', 'E-101'), core.state_health()
        core.STATE = os.path.join(tempfile.gettempdir(), 'kibo-definitely-missing')
        assert core.state_health()[:2] == ('leaf-missing', 'E-105'), core.state_health()
        tmp = tempfile.mkdtemp(prefix='kibo-health-')
        try:
            core.STATE = tmp
            assert core.state_health()[0] == 'ok', core.state_health()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        _restore_paths(snap)


def t_server_matches_gui_resolution():
    """服务端与 GUI 各有一份实现，这里比对同一 fixture 上的结论必须一致。"""
    import pathlib
    import webcore
    base = tempfile.mkdtemp(prefix='kibo-both-')
    snap = _snapshot_paths()
    old_cand, old_cfg = core._candidate_dirs, core.config_candidates
    old_web_cand = webcore._candidate_dirs
    old_web_cfg = webcore._config_state_dir
    old_env = os.environ.pop('KIBO_STATE', None)
    try:
        root = _make_loader(os.path.join(base, 'AzurLuaShared'))
        core._candidate_dirs = lambda: [root]
        core.config_candidates = lambda: []
        webcore._candidate_dirs = lambda: [pathlib.Path(root)]
        webcore._config_state_dir = lambda: (None, "")
        core.resolve_paths()
        web_state, source = webcore._load_state_dir()
        assert web_state is not None, '服务端没解析到目录'
        assert os.path.normcase(str(web_state)) == os.path.normcase(core.STATE), (
            str(web_state), core.STATE)
        assert source == 'auto', source
    finally:
        core._candidate_dirs, core.config_candidates = old_cand, old_cfg
        webcore._candidate_dirs = old_web_cand
        webcore._config_state_dir = old_web_cfg
        if old_env is not None:
            os.environ['KIBO_STATE'] = old_env
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def _make_fake_root(status=None, log_text=None):
    """造一个假的 AzurLua 根：status.json + logs/azlua-<pid>.log。"""
    base = tempfile.mkdtemp(prefix='kibo-runtime-')
    root = os.path.join(base, 'AzurLuaFake')
    os.makedirs(os.path.join(root, 'state', 'kibo.hudrange'), exist_ok=True)
    os.makedirs(os.path.join(root, 'logs'), exist_ok=True)
    if status is not None:
        with open(os.path.join(root, 'status.json'), 'w', encoding='utf-8') as f:
            json.dump(status, f)
    if log_text:
        with open(os.path.join(root, 'logs', 'azlua-42.log'), 'w', encoding='utf-8') as f:
            f.write(log_text)
    return base, root


def t_runtime_failed_detected():
    base, root = _make_fake_root(
        {'schema': 1, 'pid': 42, 'runtime': 'failed'},
        '2026-12-06 05:05:42 [1] [runtime] FAILED azlua/bootstrap:128: '
        'Lua callback exceeded its 100 ms execution budget\n')
    snap = _snapshot_paths()
    try:
        core.AZURUA_ROOT = root
        state, detail = core.runtime_health()
        assert state == 'failed', (state, detail)
        assert 'FAILED' in detail, detail
    finally:
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_runtime_ok():
    base, root = _make_fake_root({'schema': 1, 'pid': 42, 'runtime': 'ready'})
    snap = _snapshot_paths()
    try:
        core.AZURUA_ROOT = root
        assert core.runtime_health() == ('ok', ''), core.runtime_health()
    finally:
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_runtime_unknown():
    base, root = _make_fake_root(None)
    snap = _snapshot_paths()
    try:
        core.AZURUA_ROOT = root
        assert core.runtime_health() == ('unknown', ''), core.runtime_health()
    finally:
        _restore_paths(snap)
        shutil.rmtree(base, ignore_errors=True)


def t_server_runtime_status():
    """服务端 /api/health 的 runtimeState 必须和 GUI 同源（同一份 status.json）。"""
    import pathlib
    import webcore
    base, root = _make_fake_root(
        {'schema': 1, 'pid': 42, 'runtime': 'failed'},
        '[runtime] FAILED azlua/bootstrap:128: Lua execution budget\n')
    old = webcore.STATE_DIR
    try:
        webcore.STATE_DIR = pathlib.Path(root) / 'state' / 'kibo.hudrange'
        info = webcore._runtime_status()
        assert info['state'] == 'failed', info
        assert 'FAILED' in info['detail'], info
    finally:
        webcore.STATE_DIR = old
        shutil.rmtree(base, ignore_errors=True)


def t_prune_evidence_gate():
    """蛋删除的证据门槛：心跳/世界状态/会话/周期/账号/地图任一不合格都不许删。"""
    now = 1796000000.0
    good_hb = {'ts': now - 1, 'state': 'world', 'session': 'S',
               'cycle': '20261206', 'acct': '1', 'map': '100'}
    a = {'session': 'S', 'cycle': '20261206'}
    b = {'session': 'S', 'cycle': '20261206'}
    allowed, why = core.prune_evidence(a, b, good_hb, '1', '100', now=now)
    assert allowed, why

    assert not core.prune_evidence(a, b, dict(good_hb, ts=now - 30),
                                   '1', '100', now=now)[0], '心跳超时不应允许'
    assert not core.prune_evidence(a, b, dict(good_hb, state='loading'),
                                   '1', '100', now=now)[0], 'loading 不应允许'
    assert not core.prune_evidence(a, {'session': 'T', 'cycle': '20261206'},
                                   good_hb, '1', '100', now=now)[0], 'session 不一致不应允许'
    assert not core.prune_evidence(a, b, good_hb, '2', '100', now=now)[0], '账号不一致不应允许'
    assert not core.prune_evidence(a, b, good_hb, '1', '200', now=now)[0], '地图不一致不应允许'
    assert not core.prune_evidence(a, b, None, '1', '100', now=now)[0], '旧版无心跳不应允许'


def t_read_eggs_ids_ok_flag():
    """空文件/无头行 = 读取失败（ok=False）；只有头行没有蛋 = 正常空集。"""
    tmp = _with_state({'eggs.txt': '#session=S\n#cycle=20261206\n'})
    try:
        ids, ok = core.read_eggs_txt_ids()
        assert ids == set() and ok is True, (ids, ok)
    finally:
        _restore_state(tmp)
    tmp = _with_state({'eggs.txt': ''})
    try:
        ids, ok = core.read_eggs_txt_ids()
        assert ids == set() and ok is False, (ids, ok)
    finally:
        _restore_state(tmp)


def t_known_cycle_bucket():
    assert core.known_cycle_bucket({'cycle': '20261206'}, '20261206') == 'today'
    assert core.known_cycle_bucket({'cycle': '20261205'}, '20261206') == 'stale'
    assert core.known_cycle_bucket({}, '20261206') == 'unknown'
    assert core.known_cycle_bucket({'cycle': '20261206'}, None) == 'unknown'


def t_cycle_from_clock_utc8():
    """周期换算必须固定 UTC+8（03:59 / 04:01 边界），与电脑时区无关。"""
    utc = timezone.utc
    before = datetime(2026, 12, 5, 19, 59, tzinfo=utc)   # UTC+8 12-06 03:59
    after = datetime(2026, 12, 5, 20, 1, tzinfo=utc)     # UTC+8 12-06 04:01
    assert core.cycle_from_clock_utc8(before) == '20261205', core.cycle_from_clock_utc8(before)
    assert core.cycle_from_clock_utc8(after) == '20261206', core.cycle_from_clock_utc8(after)


def t_legacy_fixture_rejected():
    """legacy fixture（缺 complete/truncated/aoi_applied）必须被判定为不可提交。"""
    path = os.path.join(ROOT, 'fixtures', 'state-legacy', 'scan-done.txt')
    assert os.path.isfile(path), '缺少 fixtures\\state-legacy\\scan-done.txt'
    done = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' in line:
                k, v = line.split('=', 1)
                done[k.strip()] = v.strip()
    ok, reasons = core.scan_done_verdict(done, done.get('scan_id'), done.get('scan_id'))
    assert not ok, '旧格式不应放行'
    assert any('缺失' in r for r in reasons), reasons


def t_contract_fixture():
    fixture = os.path.join(ROOT, 'fixtures', 'state')
    assert os.path.isdir(fixture), '缺少 fixtures\\state'
    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, 'check_state.py'), '--state', fixture, '--quiet'],
        capture_output=True, text=True, encoding='utf-8', errors='replace')
    assert proc.returncode == 0, 'check_state exit=%d\n%s' % (proc.returncode, proc.stdout[-800:])


# ---------------------------------------------------------------------------
# 7. 发布脱敏：账号 / 会话标识只能是样本值
# ---------------------------------------------------------------------------
SAMPLE_ACCT = ('1000000001', '1000000002', '1000000003')
_SAMPLE_ACCT_RE = re.compile(r'^1000000\d{3}$')
_SAMPLE_SESSION_RE = re.compile(r'^1[0-9]{9}-\d{4}$')


def _account_mentions(text):
    """只抓"确定是账号/session"的位置，避免把占位符和 unix 时间戳当账号。

    真实 playerId 是 10 位数字，跟 1.7e9 量级的时间戳撞形，所以不能对整个
    文本做 ``1\\d{9}`` 的裸匹配，必须带上下文；契约里的 ``#acct=<playerId>``
    这类占位符不是数字，直接跳过。
    """
    found = []
    for m in re.finditer(r'#acct=([^\s#]+)', text):
        val = m.group(1).strip()
        if val.isdigit():
            found.append(('#acct', val))
    for m in re.finditer(r'#session=([^\s#]+)', text):
        val = m.group(1).strip()
        if re.match(r'^\d{10}-\d{4}$', val):
            found.append(('#session', val))
    for m in re.finditer(r'"(\d{9,12})\|\d+\|', text):
        found.append(('known-key', m.group(1)))
    for m in re.finditer(r'(?:账号|playerId|account)[^\d\n]{0,4}(1\d{9})', text):
        found.append(('mention', m.group(1)))
    return found


def t_release_has_no_real_account_ids():
    """fixtures 与对外文档里不允许出现真实账号 / 会话 id。"""
    roots = [
        os.path.join(ROOT, 'fixtures'),
        os.path.join(ROOT, 'docs', 'kb'),
        os.path.join(ROOT, 'docs', 'CONTRACT.md'),
        os.path.join(ROOT, 'docs', 'mapdata', 'maps.json'),
        os.path.join(ROOT, '使用说明.md'),
        os.path.join(ROOT, 'SOURCE-README.md'),
    ]
    exts = ('.txt', '.json', '.md')
    bad = []
    for root in roots:
        if os.path.isfile(root):
            paths = [root]
        elif os.path.isdir(root):
            paths = []
            for base, _dirs, files in os.walk(root):
                paths.extend(os.path.join(base, n) for n in files if n.endswith(exts))
        else:
            continue
        for path in paths:
            try:
                text = open(path, encoding='utf-8', errors='ignore').read()
            except OSError:
                continue
            rel = os.path.relpath(path, ROOT)
            for kind, val in _account_mentions(text):
                if kind == '#session':
                    if not _SAMPLE_SESSION_RE.match(val):
                        bad.append('%s: #session=%s' % (rel, val))
                elif not (_SAMPLE_ACCT_RE.match(val) or val in SAMPLE_ACCT):
                    bad.append('%s: %s=%s' % (rel, kind, val))
    assert not bad, '发现未脱敏的账号/会话标识：\n  ' + '\n  '.join(bad[:10])


def main():
    print('kibo 离线自测')
    print('=' * 60)
    print('[1] 扫描完成判定')
    for name, fn in [
        ('合格扫描放行', t_verdict_good),
        ('ok=0 拒绝', t_verdict_ok0),
        ('截断拒绝', t_verdict_truncated),
        ('AOI 未验证拒绝', t_verdict_aoi_unverified),
        ('枚举未正常结束拒绝', t_verdict_incomplete_enum),
        ('旧版缺字段拒绝', t_verdict_legacy_missing_fields),
        ('scan_id 不一致拒绝', t_verdict_scan_id_mismatch),
        ('scan_id 单边缺失拒绝', t_verdict_scan_id_missing_one_side),
        ('scan_id 三处全缺拒绝', t_verdict_scan_id_all_missing),
    ]:
        check(name, fn)

    print('[2] 会话 / 周期判定')
    for name, fn in [
        ('live', t_session_live),
        ('stale', t_session_stale),
        ('cycle 不一致', t_session_cycle_mismatch),
        ('session 不一致', t_session_session_mismatch),
        ('无心跳降级', t_session_no_heartbeat_degrades),
        ('unknown', t_session_unknown),
        ('心跳超时阻断 dwell', t_session_stale_blocks_dwell),
        ('正文不变不惩罚 dwell（回归）', t_session_static_file_not_punished),
    ]:
        check(name, fn)

    print('[3] 蛋库周期分桶')
    check('today / stale / unknown', t_cycle_bucket)

    print('[3.5] 记忆库清理（同图内清理目标）')
    for name, fn in [
        ('靠近过 + 消失 → 删，没靠近的保留', t_prune_gone_basic),
        ('仍在 targets 里 → 不删', t_prune_gone_keeps_visible),
        ('旧库用 minD 兜底判定靠近过', t_prune_gone_legacy_min_d),
        ('tips 抖动不误删', t_prune_gone_flapping_kept),
    ]:
        check(name, fn)

    print('[3.6] 路径解析 / 错误码（任意安装位置）')
    for name, fn in [
        ('任意层级归一到 kibo.hudrange', t_state_dir_normalize),
        ('任意目录名自动探测 + 推出 ini', t_auto_detect_any_location),
        ('配置里的失效盘符被自动探测兜住', t_config_stale_path_falls_back),
        ('known.json 缺失是正常空库，不报错', t_known_missing_is_not_error),
        ('ini 缺失立刻 E-309，不重试不乱码', t_ini_missing_fails_fast_with_code),
        ('E-101 / E-105 / ok 三态', t_state_health_levels),
        ('服务端与 GUI 解析结论一致', t_server_matches_gui_resolution),
    ]:
        check(name, fn)

    print('[3.7] AzurLua 运行时状态（E-107）')
    for name, fn in [
        ('runtime=failed + 日志 FAILED 行', t_runtime_failed_detected),
        ('runtime=ready → ok', t_runtime_ok),
        ('没有 status.json → unknown', t_runtime_unknown),
        ('服务端 runtimeState 与 GUI 同源', t_server_runtime_status),
    ]:
        check(name, fn)

    print('[3.8] 周期口径 / 删除门槛（复审 P1-2、P1-3、P2-1）')
    for name, fn in [
        ('自动删除的证据门槛', t_prune_evidence_gate),
        ('eggs.txt 读失败与空结果区分', t_read_eggs_ids_ok_flag),
        ('known 周期分桶', t_known_cycle_bucket),
        ('周期换算固定 UTC+8', t_cycle_from_clock_utc8),
    ]:
        check(name, fn)

    print('[4] 04:00 周期边界')
    for name, fn in [
        ('03:59 属于前一天', t_cycle_boundary_0359),
        ('04:01 属于当天', t_cycle_boundary_0401),
        ('00:30 与 03:59 同周期', t_cycle_boundary_midnight_same_cycle),
        ('23:59 仍属当天周期', t_cycle_boundary_late_night),
        ('次日 04:01 换周期', t_cycle_boundary_next_day),
        ('02:00 冷启动能识别 04:00', t_cycle_cold_start_0200_reaches_0400),
    ]:
        check(name, fn)

    print('[5] 扫描文件解析 / 数据损坏')
    for name, fn in [
        ('scan-eggs 带 scan_id', t_read_scan_eggs_meta),
        ('scan-eggs 旧格式兼容', t_read_scan_eggs_meta_legacy),
        ('eggs.json 损坏报错', t_broken_eggs_json_reports_error),
        ('known.json 损坏报错', t_broken_known_reports_error),
        ('空库不等于损坏', t_empty_eggs_json_is_empty_not_error),
        ('建库写入 cycle', t_replace_scan_eggs_writes_cycle),
        ('legacy fixture 必须拒绝提交', t_legacy_fixture_rejected),
    ]:
        check(name, fn)

    print('[6] 契约校验')
    check('三处契约版本一致', t_contract_version_consistent)
    check('fixtures\\state 通过 check_state', t_contract_fixture)

    print('[7] 发布脱敏（账号 / 会话 id）')
    check('fixtures 与文档不含真实账号 id', t_release_has_no_real_account_ids)

    print('=' * 60)
    print('通过 %d / 失败 %d' % (PASS, FAIL))
    if FAIL:
        print('失败项：')
        for name, msg in FAILURES:
            print('  - %s: %s' % (name, msg))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
