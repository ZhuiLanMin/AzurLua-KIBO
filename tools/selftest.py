#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kibo 离线自测（不启动游戏、不碰真实状态目录）。

覆盖不需要实机的那批用例：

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
            'restore_ok': '1', 'scan_id': 'S1', 'eggs': '2',
            'cycle': '20261208', 'cycle_ok': '1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert ok, reasons


def t_verdict_cycle_unknown():
    """扫描开始时周期未知 → 不许拿完成时的周期顶替（复审 P2-2）。"""
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1',
            'scan_id': 'S1', 'cycle': '?', 'cycle_ok': '0'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok, 'cycle_ok=0 不应放行'
    assert any('cycle_ok' in r for r in reasons), reasons


def t_verdict_cycle_ok_missing():
    """旧版 mod 不写 cycle_ok → 与缺 complete 同等待遇：拒绝。"""
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1',
            'scan_id': 'S1', 'cycle': '20261208'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok, '缺 cycle_ok 不应放行'
    assert any('cycle_ok' in r for r in reasons), reasons


def t_verdict_cycle_value_unknown():
    """cycle_ok=1 但 cycle 是 ? → 自相矛盾，仍然拒绝。"""
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1',
            'scan_id': 'S1', 'cycle': '?', 'cycle_ok': '1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1')
    assert not ok, 'cycle=? 不应放行'
    assert any('cycle' in r for r in reasons), reasons


def t_verdict_cycle_changed_midway():
    """扫描周期与当前周期不一致（跨了 04:00）→ 拒绝。"""
    done = {'ok': '1', 'complete': '1', 'truncated': '0', 'aoi_applied': '1',
            'scan_id': 'S1', 'cycle': '20261208', 'cycle_ok': '1'}
    ok, reasons = core.scan_done_verdict(done, 'S1', 'S1', current_cycle='20261209')
    assert not ok, '跨周期不应放行'
    assert any('20261208' in r and '20261209' in r for r in reasons), reasons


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
    """三处 scan_id 全缺也必须拒绝（旧实现 any() 会放行）。"""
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
        'scan-eggs.txt': '#scan_id=1700000000-2899\n990297,400.4,235.2,216.5\n',
    })
    try:
        sid, rows = core.read_scan_eggs_meta()
        assert sid == '1700000000-2899', sid
        assert len(rows) == 1 and rows[0][0] == 990297, rows
    finally:
        _restore_state(tmp)


def t_read_scan_eggs_meta_legacy():
    tmp = _with_state({'scan-eggs.txt': '990297,400.4,235.2,216.5\n'})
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
    assert found['CONTRACT.md'] == '2.6', found


def t_prune_gone_basic():
    """同图内清理：目标消失 + 靠近过 → 从记忆库删（2026-12-05 用户实测的回归）。"""
    known = {
        '1|100|990019': {'x': 0, 'y': 0, 'z': 0, 'seen': '2026-12-05 12:00:00',
                          'minD': 5.96, 'touched': True},
        '1|100|990020': {'x': 0, 'y': 0, 'z': 0, 'seen': '2026-12-05 12:00:00',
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
    assert '1|100|990019' not in known
    assert '1|100|990020' in known


def t_prune_gone_keeps_visible():
    """目标仍在 targets 里 → 绝不删（哪怕靠近过）。"""
    known = {'1|100|990019': {'minD': 5.0, 'touched': True}}
    gone = {}
    assert core.prune_known_gone(known, '1', '100', {990019}, now_ts=200.0, gone_since=gone) is False
    assert core.prune_known_gone(known, '1', '100', {990019}, now_ts=210.0, gone_since=gone) is False
    assert '1|100|990019' in known


def t_prune_gone_legacy_min_d():
    """旧库没有 touched 字段时，用 minD <= NEAR_RADIUS 兜底判定「靠近过」。"""
    known = {
        '1|100|990118': {'minD': 11.43},     # 11 米也常见（交互距离比捕捉宽）
        '1|100|990166': {'minD': 711.9},     # 没靠近
    }
    gone = {}
    core.prune_known_gone(known, '1', '100', set(), now_ts=300.0, gone_since=gone)
    core.prune_known_gone(known, '1', '100', set(), now_ts=304.0, gone_since=gone)
    assert '1|100|990118' not in known, 'minD 11.4 应被判定为靠近过并删除'
    assert '1|100|990166' in known, 'minD 711 不该被删'


def t_prune_gone_flapping_kept():
    """tips 抖动（出现→消失→出现）不该删。"""
    known = {'1|100|990019': {'minD': 5.0, 'touched': True}}
    gone = {}
    core.prune_known_gone(known, '1', '100', set(), now_ts=400.0, gone_since=gone)
    # 又出现了：清零计时
    core.prune_known_gone(known, '1', '100', {990019}, now_ts=401.0, gone_since=gone)
    # 再消失：重新计时，不该立刻删
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=402.0, gone_since=gone) is False
    assert '1|100|990019' in known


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


def t_egg_prune_needs_persistent_miss():
    """蛋删除必须「连续多轮缺席」，单轮漏采集不能当成已拾取。

    真实事故（2026-12-09）：蛋被 spawner 规则误过滤，快照里没有它，
    而玩家正站在 0.65 米、dwell 早已达标 → 一条还在的蛋被立刻删掉。
    """
    eggs = {
        '1|100|300031': {'x': 0.0, 'z': 0.0, 'minD': 0.5, 'dwell': 5.0, 'miss': 0},
    }
    # 第 1 轮缺席：miss 变 1，但仍不该删
    core.update_eggs_min_d(eggs, '1', '100', 0.0, 0.0, dt=1.0, cur_ids=set())
    assert eggs['1|100|300031']['miss'] == 1, eggs
    assert core.prune_eggs(eggs, '1', '100', set(), allow=True) is False, eggs
    # 第 2 轮仍缺席：还是不够
    core.update_eggs_min_d(eggs, '1', '100', 0.0, 0.0, dt=1.0, cur_ids=set())
    assert core.prune_eggs(eggs, '1', '100', set(), allow=True) is False, eggs
    # 第 3 轮缺席：够了 → 删
    core.update_eggs_min_d(eggs, '1', '100', 0.0, 0.0, dt=1.0, cur_ids=set())
    assert eggs['1|100|300031']['miss'] == 3, eggs
    assert core.prune_eggs(eggs, '1', '100', set(), allow=True) is True, eggs
    assert eggs == {}, eggs
    # 中途又看到它 → miss 清零，不会删
    eggs2 = {'1|100|300031': {'x': 0.0, 'z': 0.0, 'dwell': 5.0, 'miss': 0}}
    core.update_eggs_min_d(eggs2, '1', '100', 0.0, 0.0, dt=1.0, cur_ids=set())
    core.update_eggs_min_d(eggs2, '1', '100', 0.0, 0.0, dt=1.0, cur_ids=set())
    core.update_eggs_min_d(eggs2, '1', '100', 0.0, 0.0, dt=1.0, cur_ids={300031})
    assert eggs2['1|100|300031']['miss'] == 0, eggs2
    assert core.prune_eggs(eggs2, '1', '100', {300031}, allow=True) is False


def t_chest_snapshot_fail_closed():
    """审核方第六次复审 §5.3：实时文件不可用 ≠ 宝箱已开启（必须 fail-closed）。"""
    acct, mapid, sess = '1', '101', 's-1'
    now = 1000.0

    def hb(state='world', session=None, acct_=None, map_=None, ts=None):
        """一份「新鲜 + world + 上下文一致」的 heartbeat（默认合法）。"""
        return {
            'session': sess if session is None else session,
            'acct': acct if acct_ is None else acct_,
            'map': mapid if map_ is None else map_,
            'state': state,
            'ts': (now - 1.0) if ts is None else ts,
        }

    def meta(extra='', snapshot='#snapshot=valid\n', updated=True):
        head = '#session=%s\n#cycle=20261208\n#acct=%s\n#map=%s\n' % (sess, acct, mapid)
        if snapshot:
            head += snapshot
        if updated:
            head += '#updated=%.3f\n' % (now - 1.0)
        return head + extra

    # 1) 文件完全不存在 → 不可用
    tmp = _with_state({})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        assert snap['ok'] is False and '不存在' in snap['error'], snap
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is False, why
    finally:
        _restore_state(tmp)

    # 2) 存在但缺 #snapshot=valid → 不可用
    tmp = _with_state({'chests.txt': meta(snapshot='')})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is False and 'snapshot' in why, why
    finally:
        _restore_state(tmp)

    # 3) #updated 过期 → 不可用
    tmp = _with_state({'chests.txt':
        ('#session=%s\n#cycle=20261208\n#acct=%s\n#map=%s\n#snapshot=valid\n'
         '#updated=%.3f\n' % (sess, acct, mapid, now - 60.0))})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is False and '过期' in why, why
    finally:
        _restore_state(tmp)

    # 4) 账号/地图/会话不一致 → 不可用
    for wrong in ('#acct=2', '#map=100'):
        body = meta().replace('#acct=%s' % acct, wrong) if '#acct' in wrong else \
            meta().replace('#map=%s' % mapid, wrong)
        tmp = _with_state({'chests.txt': body})
        try:
            snap = core.read_chests_snapshot('chests.txt', now=now)
            ok, _why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
            assert ok is False, (wrong, snap)
        finally:
            _restore_state(tmp)
    tmp = _with_state({'chests.txt': meta()})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        ok, _why = core.chest_gone_evidence(snap, acct, mapid, hb(session='other'), 'valid', {}, now=now)
        assert ok is False, 'session mismatch should fail closed'
    finally:
        _restore_state(tmp)

    # 5) 坏行 → 不可用
    tmp = _with_state({'chests.txt': meta('not-a-row\n')})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        assert snap['bad_lines'] == 1, snap
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is False, why
    finally:
        _restore_state(tmp)

    # 6) 全局 snapshot 不是 valid → 不可用（即使文件本身没问题）
    tmp = _with_state({'chests.txt': meta()})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'partial', {}, now=now)
        assert ok is False and '采集状态' in why, why
    finally:
        _restore_state(tmp)

    # 7) 合法空快照（正文确实为空）→ 可用，缺席才算证据
    tmp = _with_state({'chests.txt': meta()})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        assert snap['rows'] == [], snap
        ok, why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is True, why
    finally:
        _restore_state(tmp)

    # 8) 合法非空快照 → 可用，且点位列在列表里
    tmp = _with_state({'chests.txt': meta('10000544,100.0,100.0\n')})
    try:
        snap = core.read_chests_snapshot('chests.txt', now=now)
        assert snap['rows'] == [(10000544, 100.0, 100.0)], snap
        ok, _why = core.chest_gone_evidence(snap, acct, mapid, hb(), 'valid', {}, now=now)
        assert ok is True

        # 9) heartbeat 缺失 → 不撤点（审核方第七次复审 §4 的核心场景）
        ok, why = core.chest_gone_evidence(snap, acct, mapid, {}, 'valid', {}, now=now)
        assert ok is False and 'heartbeat' in why, why
        # 10) heartbeat 超时 → 不撤点
        ok, why = core.chest_gone_evidence(
            snap, acct, mapid, hb(ts=now - 60.0), 'valid', {}, now=now)
        assert ok is False and '超时' in why, why
        # 11) state 不是 world（菜单/加载/退出）→ 不撤点
        for st in ('menu', 'loading', 'stopped', ''):
            ok, why = core.chest_gone_evidence(
                snap, acct, mapid, hb(state=st), 'valid', {}, now=now)
            assert ok is False and '不在世界' in why, (st, why)
        # 12) heartbeat 账号 / 地图与当前不一致 → 不撤点
        ok, _why = core.chest_gone_evidence(
            snap, acct, mapid, hb(acct_='2'), 'valid', {}, now=now)
        assert ok is False
        ok, _why = core.chest_gone_evidence(
            snap, acct, mapid, hb(map_='100'), 'valid', {}, now=now)
        assert ok is False
        # 13) heartbeat 缺 session → 不撤点
        ok, why = core.chest_gone_evidence(
            snap, acct, mapid, hb(session=''), 'valid', {}, now=now)
        assert ok is False and 'session' in why, why
        # 14) snapshot.txt 的 session 与 heartbeat 不一致 → 不撤点
        ok, why = core.chest_gone_evidence(
            snap, acct, mapid, hb(), 'valid', {'session': 'other'}, now=now)
        assert ok is False and 'snapshot' in why, why
    finally:
        _restore_state(tmp)


def t_near_gone_chests():
    """20 米内连续 3 轮看不到 → 判已消失（补 mod 只认「本会话见过」的盲区）。"""
    pts = [(10000001, 0.0, 0.0, 0),      # 脚下，实时里没有 → 应判消失
           (10000002, 100.0, 0.0, 0),    # 太远 → 不判
           (10000003, 10.0, 0.0, 0)]     # 近，但在实时列表里 → 不判
    live = {"10.0,0.0"}
    opened = set()
    miss = {}
    got = []
    for _ in range(3):
        got = core.near_gone_chests(pts, live, opened, 0.0, 0.0, miss)
    assert got == [(10000001, 0.0, 0.0)], got
    assert miss == {}, miss                 # 判定后计数清掉
    # 只两轮不判
    miss2 = {}
    assert core.near_gone_chests(pts, live, opened, 0.0, 0.0, miss2) == []
    assert core.near_gone_chests(pts, live, opened, 0.0, 0.0, miss2) == []
    # 已在开启表里的不再重复判
    assert core.near_gone_chests(pts, live, {"0.0,0.0"}, 0.0, 0.0, {}) == []
    # 玩家位置无效 → 不判
    assert core.near_gone_chests(pts, live, opened, None, None, {}) == []


def t_chests_opened_coordinate_key():
    """宝箱「已开启」：坐标身份（重登换 id 也不影响）。"""
    data = {}
    # 旧 id 开启 → 记坐标
    assert core.merge_chests_opened(data, '1', '100',
                                    [(10000531, 558.1, -64.6)], set()) is True
    assert list(data.keys()) == ['1|100|558.1,-64.6'], data
    # 重登换 id、坐标不变 → 不应新增第二条
    assert core.merge_chests_opened(data, '1', '100',
                                    [(10000462, 558.1, -64.6)], set()) is False
    assert len(data) == 1, data
    # 同坐标重新出现在 AOI = 刷新重生 → 撤销
    assert core.merge_chests_opened(data, '1', '100', [], {'558.1,-64.6'}) is True
    assert data == {}, data
    # 换账号/地图不共享
    core.merge_chests_opened({}, '2', '200', [(1, 1.0, 2.0)], set())
    assert core.chests_opened_coords('1', '100') == set()


def t_chests_opened_survives_cycle():
    """2.1：宝箱是玩家个人浮动刷新，开启状态**不随每日周期重置**。"""
    tmp = _with_state({})
    try:
        data = {}
        core.merge_chests_opened(data, '1', '100', [(10000531, 558.1, -64.6)], set())
        core.save_chests_opened(data)
        # 换到「下一天」——状态仍在（宝箱不一定刷回来了）
        assert core.chests_opened_coords('1', '100') == {'558.1,-64.6'}
        # 只有「后续扫描/实时又看到它」才撤销
        core.merge_chests_opened(data, '1', '100', [], {'558.1,-64.6'})
        core.save_chests_opened(data)
        assert core.chests_opened_coords('1', '100') == set()
    finally:
        _restore_state(tmp)


def t_chests_opened_cycle_key_migrated():
    """2.0 期间写入的 acct|map|cycle|x,z 要迁回不带周期的键。"""
    data = {
        '1|100|20261208|558.1,-64.6': 1,
        '1|100|20261207|504.0,105.7': 1,
        '1|100|900001': 1,               # 更早的按 id 键 → 由另一个函数清
    }
    assert core.migrate_cycle_keyed_opened(data) == 2, data
    assert sorted(data.keys()) == ['1|100|504.0,105.7', '1|100|558.1,-64.6', '1|100|900001'], data
    assert core.migrate_legacy_opened(data) == 1, data
    assert sorted(data.keys()) == ['1|100|504.0,105.7', '1|100|558.1,-64.6'], data


def t_chest_index_accumulates_across_restart():
    """全图点位索引按坐标累积、同坐标覆盖最新 id（复审 P2-3 / BUG-062）。"""
    tmp = _with_state({})
    try:
        data = {}
        assert core.merge_chest_index(data, '1', '100',
                                      [(10000462, 558.1, -64.6, 50062)], now=100) is True
        assert list(data.keys()) == ['1|100|558.1,-64.6'], data
        assert data['1|100|558.1,-64.6']['id'] == 10000462, data
        # 重登换 id、坐标一样 → 覆盖成新 id，不新增第二条
        assert core.merge_chest_index(data, '1', '100',
                                      [(10000531, 558.1, -64.6, 50062)], now=200) is True
        assert len(data) == 1, data
        rec = data['1|100|558.1,-64.6']
        assert rec['id'] == 10000531 and rec['seen'] == 200, rec
        # 远处新点位 → 追加（这就是「一次局部扫描不会冲掉历史点位」）
        assert core.merge_chest_index(data, '1', '100',
                                      [(10000536, -184.4, 659.7, 50060)], now=300) is True
        assert len(data) == 2, data
        # 完全相同的记录再合并 → 不重复写盘
        assert core.merge_chest_index(data, '1', '100',
                                      [(10000531, 558.1, -64.6, 50062)], now=400) is False
        # 落盘后能读回
        assert core.save_chest_index(data), 'save_chest_index 失败'
        pts = core.chest_index_points('1', '100')
        assert sorted(p[0] for p in pts) == [10000531, 10000536], pts
        # 换账号/地图不串库
        assert core.chest_index_points('2', '200') == [], core.chest_index_points('2', '200')
    finally:
        _restore_state(tmp)


def t_chest_index_corrupt_is_empty():
    """索引损坏不能拖垮启动，按空表处理。"""
    tmp = _with_state({'chest-index.json': '{not json'})
    try:
        assert core.load_chest_index() == {}, core.load_chest_index()
        assert core.chest_index_points('1', '100') == []
    finally:
        _restore_state(tmp)


def t_read_chests_coord_dedupe():
    """同坐标不同 id 只留一条；spawner 列可选解析（BUG-062 / 复审 P1-2）。"""
    tmp = _with_state({'chests.txt':
        '#session=1-1\n10000462,558.1,-64.6\n10000531,558.1,-64.6\n10000544,774.6,952.4\n'})
    try:
        rows = core.read_chests('chests.txt')
        assert [(r[1], r[2]) for r in rows] == [(558.1, -64.6), (774.6, 952.4)], rows
        full = core.read_chests('chests.txt', with_spawner=True)
        assert full[0] == (10000462, 558.1, -64.6, 0), full
    finally:
        _restore_state(tmp)
    tmp2 = _with_state({'scan-chests.txt': '#scan_id=1\n10000536,-184.4,659.7,50060\n'})
    try:
        assert core.read_chests('scan-chests.txt', with_spawner=True) == [
            (10000536, -184.4, 659.7, 50060)]
    finally:
        _restore_state(tmp2)


def t_read_kibos_meta_ok():
    """带 #session/#cycle 且没有坏行 → 视为可采信的完整快照。"""
    tmp = _with_state({'targets.txt':
        '#session=1796000000-1\n#cycle=20261208\n#acct=1\n#map=100\n'
        '990101,1.0,2.0,3.0\n'})
    try:
        a, m, rows, meta = core.read_kibos(with_meta=True)
        assert meta['ok'], meta
        assert meta['data_lines'] == 1 and meta['bad_lines'] == 0, meta
        assert a == '1' and m == '100', (a, m)
        assert len(rows) == 1, rows
    finally:
        _restore_state(tmp)


def t_read_kibos_meta_empty_file():
    """空文件不是「合法空列表」，不能当成目标全消失。"""
    tmp = _with_state({'targets.txt': ''})
    try:
        _, _, rows, meta = core.read_kibos(with_meta=True)
        assert not meta['ok'], meta
        assert '空文件' in meta['error'], meta
        assert rows == [], rows
    finally:
        _restore_state(tmp)


def t_read_kibos_meta_no_header():
    """有数据行但缺 #session/#cycle 头 → 不能确认是完整快照。"""
    tmp = _with_state({'targets.txt': '990101,1.0,2.0,3.0\n'})
    try:
        _, _, _, meta = core.read_kibos(with_meta=True)
        assert not meta['ok'], meta
        assert '缺少' in meta['error'], meta
    finally:
        _restore_state(tmp)


def t_read_kibos_meta_bad_line():
    """出现无法解析的行 → 说明文件被截断/写坏，整份快照不可信。"""
    tmp = _with_state({'targets.txt':
        '#session=1796000000-1\n#cycle=20261208\nnot,a,valid,line,x\n'})
    try:
        _, _, _, meta = core.read_kibos(with_meta=True)
        assert not meta['ok'], meta
        assert meta['bad_lines'] == 1, meta
    finally:
        _restore_state(tmp)


def t_prune_blocked_when_snapshot_untrusted():
    """allow_prune=False：不删条目，并清空 gone_since（恢复后不会立刻过期误删）。"""
    known = {'1|100|990019': {'x': 1.0, 'z': 2.0, 'minD': 5.0, 'touched': True}}
    gone = {'1|100|990019': 100.0}
    changed = core.prune_known_gone(known, '1', '100', set(), now_ts=200.0,
                                    gone_since=gone, allow_prune=False)
    assert changed is False, changed
    assert '1|100|990019' in known, known
    assert gone == {}, gone
    # 允许删除时，同样的输入必须真的删掉（确认门控没有把功能关死）
    gone2 = {'1|100|990019': 100.0}
    assert core.prune_known_gone(known, '1', '100', set(), now_ts=200.0,
                                 gone_since=gone2, allow_prune=True) is True
    assert '1|100|990019' not in known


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
    """eggs.txt 的四个必要条件：头行 / #snapshot=valid / #updated / 更新时间窗。"""
    now = 1_000_000.0
    # 只有 session/cycle、没有 snapshot 标记 → 不能用来删蛋
    tmp = _with_state({'eggs.txt': '#session=S\n#cycle=20261206\n#updated=999999.0\n'})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ids == set() and ok is False, (ids, ok)
    finally:
        _restore_state(tmp)
    # 带 snapshot=valid 的空集合 = 正常「这张图没有蛋」
    tmp = _with_state({'eggs.txt':
        '#session=S\n#cycle=20261206\n#snapshot=valid\n#updated=999999.0\n'})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ids == set() and ok is True, (ids, ok)
    finally:
        _restore_state(tmp)
    # 空文件
    tmp = _with_state({'eggs.txt': ''})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ids == set() and ok is False, (ids, ok)
    finally:
        _restore_state(tmp)
    # snapshot 值不是 valid → 不认
    tmp = _with_state({'eggs.txt':
        '#session=S\n#cycle=20261206\n#snapshot=stale\n#updated=999999.0\n'})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ids == set() and ok is False, (ids, ok)
    finally:
        _restore_state(tmp)
    # 没有 #updated：退回文件自身的 mtime 判断新鲜度（1.9）
    import time as _t
    real_now = _t.time()
    tmp = _with_state({'eggs.txt': '#session=S\n#cycle=20261206\n#snapshot=valid\n'})
    try:
        path = os.path.join(tmp, 'eggs.txt')
        ids, ok = core.read_eggs_txt_ids(now=real_now)
        assert ids == set() and ok is True, (ids, ok)   # 刚写 → 新鲜
        os.utime(path, (real_now - 3600, real_now - 3600))
        ids, ok = core.read_eggs_txt_ids(now=real_now)
        assert ids == set() and ok is False, (ids, ok)  # 一小时没动 → 不可用
    finally:
        _restore_state(tmp)
    # 文件停在很久以前（关掉蛋雷达后的旧文件）→ 不能当证据（复审 P1-B）
    tmp = _with_state({'eggs.txt':
        '#session=S\n#cycle=20261206\n#snapshot=valid\n#updated=960000.0\n'})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ids == set() and ok is False, (ids, ok)
    finally:
        _restore_state(tmp)
    # 同一份内容，时间新鲜 → 可用
    tmp = _with_state({'eggs.txt':
        '#session=S\n#cycle=20261206\n#snapshot=valid\n#updated=999995.0\n'
        '990101,1.0,2.0,3.0\n'})
    try:
        ids, ok = core.read_eggs_txt_ids(now=now)
        assert ok is True and ids == {990101}, (ids, ok)
    finally:
        _restore_state(tmp)


def t_prune_known_stale():
    """跨周期 / 无周期的奇波记录必须被清掉，否则永远挂在地图上。"""
    data = {
        '1|100|900001': {'x': 1, 'z': 2, 'seen': '2026-12-08 10:00:00', 'cycle': '20261208'},
        '1|100|900002': {'x': 1, 'z': 2, 'seen': '2026-12-07 10:00:00', 'cycle': '20261207'},
        '1|100|900003': {'x': 1, 'z': 2, 'seen': '2026-12-06 13:13:18', 'minD': 542.0},
        '1|100|900004': {'x': 1, 'z': 2, 'seen': '2026-12-08 09:00:00'},
        '2|100|900005': {'x': 1, 'z': 2, 'seen': '2026-12-01 10:00:00'},
    }
    n = core.prune_known_stale(data, '1', '100', '20261208')
    assert n == 2, n
    assert set(data) == {'1|100|900001', '1|100|900004', '2|100|900005'}, data
    # 周期未知时一条都不删（无法判断，宁可留着）
    assert core.prune_known_stale(data, '1', '100', None) == 0
    assert len(data) == 3, data


def t_read_meta_includes_identity():
    """read_meta 必须解析 #acct / #map —— 否则所有跨上下文校验永远不匹配。

    这条也是真事故：read_meta 当初只认 session/cycle/updated，
    于是 GUI 里「文件属于当前账号地图吗」的判断永远为假，
    宝箱列表全部降级成待确认、开启记录也不合并（不崩，但功能静默失效）。
    """
    tmp = _with_state({'probe.txt':
        '#session=1-1\n#cycle=20261208\n#acct=1000000001\n#map=100\n'
        '#scan_id=1-1\n#snapshot=valid\n#updated=1.0\nhello\n'})
    try:
        meta = core.read_meta('probe.txt')
        assert meta.get('acct') == '1000000001', meta
        assert meta.get('map') == '100', meta
        assert meta.get('scan_id') == '1-1', meta
        assert meta.get('snapshot') == 'valid', meta
        assert meta.get('session') == '1-1', meta
    finally:
        _restore_state(tmp)


def t_ui_core_api_complete():
    """kibo_ui 里用到的 core.* 必须都存在于 kibo_tool。

    这条是被真事故逼出来的：重写宝箱代码时删掉了 `backup_chests_opened`，
    Python 编译照样通过（属性是运行时才查），GUI 一启动就报
    `module 'kibo_tool' has no attribute ...`，整个界面变成「读取异常」。
    """
    ui_path = os.path.join(ROOT, 'kibo-tool', 'kibo_ui.py')
    text = open(ui_path, encoding='utf-8').read()
    used = set(re.findall(r'\bcore\.([A-Za-z_][A-Za-z0-9_]*)', text))
    missing = sorted(n for n in used if not hasattr(core, n))
    assert not missing, 'kibo_tool 缺少 kibo_ui 用到的接口：%s' % missing


def t_read_eggs_live():
    """实时 eggs.txt 解析：四列 id,x,y,z；不可信时 usable=False。

    2026-12-09 用户反馈「地图有红点、GUI 列表里没有」：
    GUI 原来只显示扫描建库的库，实时快照只用来判断「捡走了没」。
    """
    now = 1000.0
    head = ('#session=s\n#cycle=20261209\n#acct=1\n#map=101\n'
            '#snapshot=valid\n#updated=%.3f\n' % (now - 1.0))
    body = head + '300036,673.2,268.8,1328.4\n'
    tmp = _with_state({'eggs.txt': body})
    try:
        rows, ok, why = core.read_eggs_live(now=now)
        assert ok is True, why
        assert rows == [(300036, 673.2, 268.8, 1328.4)], rows
    finally:
        _restore_state(tmp)

    # 缺 #snapshot=valid → 不可信
    tmp = _with_state({'eggs.txt': body.replace('#snapshot=valid\n', '')})
    try:
        _rows, ok, why = core.read_eggs_live(now=now)
        assert ok is False and 'snapshot' in why, why
    finally:
        _restore_state(tmp)

    # #updated 过期 → 不可信
    tmp = _with_state({'eggs.txt':
        body.replace('%.3f' % (now - 1.0), '%.3f' % (now - 60.0))})
    try:
        _rows, ok, why = core.read_eggs_live(now=now)
        assert ok is False and '过期' in why, why
    finally:
        _restore_state(tmp)

    # 三列旧格式（无 y）也要能读，y 记 0
    tmp = _with_state({'eggs.txt': head + '300036,673.2,1328.4\n'})
    try:
        rows, ok, _why = core.read_eggs_live(now=now)
        assert ok is True
        assert rows == [(300036, 673.2, 0.0, 1328.4)], rows
    finally:
        _restore_state(tmp)


def t_cycle_start_ts():
    """周期起点换算（该日 04:00 UTC+8）——点位「本周期是否见过」靠它判断。"""
    ts = core.cycle_start_ts('20261208')
    assert ts is not None, ts
    # 2026-12-08 04:00 +08:00 == 2026-12-07 20:00 UTC
    assert int(ts) == 1796673600, ts
    assert core.cycle_start_ts('') is None
    assert core.cycle_start_ts('2026-12-08') is None


def t_prune_egg_stale():
    """蛋库的跨周期作废（与奇波同一条规则）。"""
    data = {
        '1|100|200001': {'x': 1, 'z': 2, 'seen': '2026-12-08 10:00:00', 'cycle': '20261208'},
        '1|100|200002': {'x': 1, 'z': 2, 'seen': '2026-12-07 10:00:00', 'cycle': '20261207'},
        '1|100|200003': {'x': 1, 'z': 2, 'seen': '2026-12-05 08:00:00', 'minD': 600.0},
        '2|100|200004': {'x': 1, 'z': 2, 'seen': '2026-12-01 10:00:00'},
    }
    n = core.prune_egg_stale(data, '1', '100', '20261208')
    assert n == 2, n
    assert set(data) == {'1|100|200001', '2|100|200004'}, data
    assert core.prune_egg_stale(data, '1', '100', None) == 0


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


# ---------------------------------------------------------------------------
# 8. Lua 源码结构断言（不需要 Lua 运行时的回归底线）
# ---------------------------------------------------------------------------
LUA_MAIN = os.path.join(ROOT, 'kibo.hudrange-0.5.29', 'main.lua')


def _lua_src():
    with open(LUA_MAIN, encoding='utf-8') as f:
        return f.read()


def _lua_body(src, name):
    """粗切一个 `local function <name>(` 的函数体（到下一个顶层声明为止）。"""
    head = 'local function %s(' % name
    if head not in src:
        raise AssertionError('main.lua 里找不到 ' + head)
    start = src.index(head)
    rest = src[start + len(head):]
    end = len(rest)
    for marker in ('\nlocal function ', '\nfunction mod.'):
        p = rest.find(marker)
        if p != -1:
            end = min(end, p)
    return rest[:end]


def t_lua_param_restore_unknown_blocks_write():
    """P1-1：param_restore 的两个「当前值未知」分支都必须 return，且早于写回。"""
    body = _lua_body(_lua_src(), 'param_restore')
    assert body.count("return 'unknown'") == 2, body.count("return 'unknown'")
    write_at = body.index('pcall(write_fn,orig)')
    for m in re.finditer(r"return 'unknown'", body):
        assert m.start() < write_at, '未知分支必须出现在写回调用之前'


def t_lua_param_restore_has_four_outcomes():
    """P1-1：恢复结局四态齐全（成功 / 失败 / 冲突 / 未知）。"""
    body = _lua_body(_lua_src(), 'param_restore')
    assert "return 'conflict'" in body, '缺 conflict 终态'
    assert "return 'unknown'" in body, '缺 unknown 终态'
    assert 'return true' in body and 'return false' in body


def t_lua_chest_predicate_shared():
    """P1-2：实时雷达与扫描建库共用 chest_match，蓝图常量 300205。"""
    src = _lua_src()
    assert 'bp~=300205' in src, '蓝图判据不是 300205'
    collect = _lua_body(src, 'scan_collect')
    raw = _lua_body(src, 'scan_units_raw')
    assert 'chest_match(g,u,obj,true)' in collect, 'scan_collect 未走统一判据'
    assert 'chest_match(g,u,obj,false)' in raw, 'scan_units_raw 未走统一判据'


def t_lua_cycle_ok_written():
    """P2-2：scan-done 必须写 cycle_ok，且周期未知时置 0。"""
    src = _lua_src()
    assert 'cycle_ok=%s' in src, 'scan-done 没有 cycle_ok 字段'
    assert 'snap.cyc_ok=(CYCLE_ID~=nil)' in src, '扫描开始时未记录周期是否已知'


def t_lua_boundary_probe_not_complete():
    """P2-1：UNIT_MAX 边界探测抛异常时不得报完整。"""
    body = _lua_body(_lua_src(), 'scan_collect')
    assert '探测下一条抛异常' in body, '缺少边界探测异常分支'
    idx = body.index('探测下一条抛异常')
    seg = body[max(0, idx - 320):idx]
    assert 'ok=false' in seg and 'complete=false' in seg, seg


def t_lua_radar_prune_guarded_by_success():
    """P2-4：蛋记忆的缺失清理必须在收集成功的分支内。"""
    body = _lua_body(_lua_src(), 'update_radar')
    assert '复审 P2-4' in body, '缺少收集成功门控的注释/分支'
    guard = body.index('复审 P2-4')
    clear = body.index('egg_mem[k]=nil')
    assert guard < clear, '清理出现在门控之前'


def t_lua_locals_under_limit():
    """主 chunk 的 local 上限是 200，而且**逗号分隔的每个名字都算一个**。

    这一条踩过一次真坑：`local a,b,c` 只数成 1 行，结果 202 个变量通过了本地检查，
    包发出去后游戏直接 `too many local variables (limit is 200)` 加载失败。
    """
    total = 0
    for line in _lua_src().splitlines():
        m = re.match(r"^local\s+(.+)$", line)
        if not m:
            continue
        body = m.group(1).strip()
        if body.startswith("function"):
            total += 1
            continue
        cut = body.find(" --")
        if cut > 0:
            body = body[:cut]
        if "=" in body:
            body = body.split("=", 1)[0]
        names = [n.strip() for n in body.split(",") if n.strip()]
        total += len([n for n in names if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", n)])
    assert total < 200, '主 chunk local 变量 %d 个（上限 200，含逗号分隔的每个名字）' % total


# ---------------------------------------------------------------------------
# 9. 证据样本（判据来源的复核样本）
# ---------------------------------------------------------------------------
def t_read_snapshot_states():
    """snapshot.txt 四态：valid / invalid / 过期 / 缺失（1.8 契约）。"""
    now = 1_000_000.0
    tmp = _with_state({'snapshot.txt':
        '#session=1-1\n#cycle=20261208\n#updated=999995.000\nstate=valid\nreason=\n'})
    try:
        st, _reason, age = core.read_snapshot(now=now)
        assert st == 'valid' and age is not None and abs(age - 5.0) < 0.01, (st, age)
    finally:
        _restore_state(tmp)

    tmp = _with_state({'snapshot.txt':
        '#session=1-1\n#cycle=20261208\n#updated=999999.000\n'
        'state=invalid\nreason=WorldMapMgr 不可用\n'})
    try:
        st, reason, _age = core.read_snapshot(now=now)
        assert st == 'invalid' and 'WorldMapMgr' in reason, (st, reason)
    finally:
        _restore_state(tmp)

    # 太久没更新 = 不能信（fail-closed）
    tmp = _with_state({'snapshot.txt':
        '#session=1-1\n#cycle=20261208\n#updated=999980.000\nstate=valid\nreason=\n'})
    try:
        st, reason, _age = core.read_snapshot(now=now)
        assert st == 'invalid' and '未更新' in reason, (st, reason)
    finally:
        _restore_state(tmp)

    # 文件不存在
    tmp = _with_state({})
    try:
        st, _reason, age = core.read_snapshot(now=now)
        assert st == 'missing' and age is None, (st, age)
    finally:
        _restore_state(tmp)

    # partial（枚举被 20000 上限截断）：能读出来，但调用方不得当 valid 用
    tmp = _with_state({'snapshot.txt':
        '#session=1-1\n#cycle=20261208\n#updated=999999.000\n'
        'state=partial\nreason=枚举达到上限 20000，结果不完整\n'})
    try:
        st, reason, _age = core.read_snapshot(now=now)
        assert st == 'partial' and '20000' in reason, (st, reason)
    finally:
        _restore_state(tmp)


def t_ui_gates_prune_on_snapshot():
    """GUI 的删除门控必须同时看 read_ok 与 snapshot 状态。"""
    p = os.path.join(ROOT, 'kibo-tool', 'kibo_ui.py')
    text = open(p, encoding='utf-8').read()
    assert 'read_snapshot(' in text, 'kibo_ui 没有读 snapshot.txt'
    assert 'snap_state != "valid"' in text, '删除门控没有检查采集状态'
    body = text[text.index('def _sync_eggs'):]
    assert body.index('read_snapshot(') < body.index('prune_eggs('), \
        'snapshot 检查必须早于 prune_eggs'


def t_evidence_obj33_sample():
    """P1-2 的证据样本必须可解析，且统计与正文一致（蓝图全 300205 + 两种 spawner）。"""
    path = os.path.join(ROOT, 'fixtures', 'evidence', 'obj33-20261208.txt')
    assert os.path.isfile(path), '缺少 P1-2 证据样本：%s' % path
    rows = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            parts = [x.strip() for x in s.split(',')]
            assert len(parts) == 9, '样本列数不是 9：%r' % s
            rows.append(parts)
    assert len(rows) == 15, '样本应有 15 个 obj33，实际 %d' % len(rows)
    assert all(r[1] == '33' for r in rows), '样本里混进了非 obj33'
    assert all(r[2] == '300205' for r in rows), '样本蓝图不全是 300205'
    spawners = sorted({r[3] for r in rows})
    assert spawners == ['50060', '50062'], 'spawner 取值应含 50060 与 50062，实际 %s' % spawners


def t_lua_harness_present():
    """P1-1 的 Lua 回归脚手架必须随包，便于自行复验。"""
    for name in ('param_restore_spec.lua', 'run_param_restore.py'):
        p = os.path.join(ROOT, 'tools', 'lua-harness', name)
        assert os.path.isfile(p), '缺少 tools/lua-harness/%s' % name


def t_lua_units_invalid_not_empty():
    """P1-B：拿不到单位表必须是 invalid，不能返回「成功空表」。"""
    body = _lua_body(_lua_src(), 'scan_units_raw')
    for token in ('WorldMapMgr 不可用', 'm_AllWorldMapUnits 不可用',
                  'get_Values 不可用', 'GetEnumerator 不可用'):
        assert token in body, '缺少无效分支：%s' % token
    assert 'snap.valid=false' in body, '无效时没有把 snap.valid 置 false'


def t_lua_snapshot_guards_writes():
    """P1-B：无效快照不得写 eggs/chests，也不得调用 track；蛋数据不受显示开关影响。"""
    body = _lua_body(_lua_src(), 'update_radar')
    assert 'snap_ok' in body, 'update_radar 没有快照有效性判断'
    track_at = body.index('chestScan.track(')
    guard_at = body.rindex('if ok2 and snap_ok then', 0, track_at)
    assert guard_at < track_at, 'track 没有放在有效快照门控里'
    eggs_at = body.index('write_eggs(')
    g_at = body.rindex('if snap_ok then', 0, eggs_at)
    assert g_at < eggs_at, 'write_eggs 不在「快照有效」门控内'
    radar_at = body.index('if not egg_radar_on then')
    assert eggs_at < radar_at, \
        'write_eggs 仍被蛋雷达开关挡住（关掉后旧 eggs.txt 会变成伪缺席证据）'


def t_lua_egg_radar_decoupled():
    """P1-A：紫箱采集必须在 egg_radar 分支之前，不能塞在蛋雷达分支里。"""
    body = _lua_body(_lua_src(), 'update_radar')
    scan_at = body.index('pcall(scan_eggs')
    branch_at = body.index('if not egg_radar_on then')
    assert scan_at < branch_at, '采集被包在「蛋雷达关闭」分支之后（会写出空 chests）'
    assert 'write_chests(ctx,g,chests_now)' in body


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
        ('周期未知拒绝', t_verdict_cycle_unknown),
        ('缺 cycle_ok 拒绝', t_verdict_cycle_ok_missing),
        ('cycle=? 但 cycle_ok=1 拒绝', t_verdict_cycle_value_unknown),
        ('跨 04:00 周期不一致拒绝', t_verdict_cycle_changed_midway),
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

    print('[3.8] 周期口径 / 删除门槛')
    for name, fn in [
        ('自动删除的证据门槛', t_prune_evidence_gate),
        ('eggs.txt 读失败与空结果区分', t_read_eggs_ids_ok_flag),
        ('宝箱已开启按坐标去重', t_chests_opened_coordinate_key),
        ('宝箱实时快照 fail-closed', t_chest_snapshot_fail_closed),
        ('宝箱 20 米内消失判定', t_near_gone_chests),
        ('蛋删除要求连续多轮缺席', t_egg_prune_needs_persistent_miss),
        ('宝箱开启状态不随周期重置', t_chests_opened_survives_cycle),
        ('按周期键的旧记录被迁移', t_chests_opened_cycle_key_migrated),
        ('宝箱点位索引跨重启累积', t_chest_index_accumulates_across_restart),
        ('宝箱点位索引损坏按空表', t_chest_index_corrupt_is_empty),
        ('宝箱清单按坐标去重', t_read_chests_coord_dedupe),
        ('targets 完整快照才可信', t_read_kibos_meta_ok),
        ('targets 空文件不算快照', t_read_kibos_meta_empty_file),
        ('targets 缺头部不算快照', t_read_kibos_meta_no_header),
        ('targets 有坏行不算快照', t_read_kibos_meta_bad_line),
        ('快照不可信时暂停奇波删除', t_prune_blocked_when_snapshot_untrusted),
        ('known 周期分桶', t_known_cycle_bucket),
        ('跨周期奇波记录被清理', t_prune_known_stale),
        ('跨周期蛋记录被清理', t_prune_egg_stale),
        ('周期起点换算', t_cycle_start_ts),
        ('实时蛋列表可解析', t_read_eggs_live),
        ('GUI 用到的 core 接口齐全', t_ui_core_api_complete),
        ('read_meta 解析账号/地图', t_read_meta_includes_identity),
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

    print('[8] Lua 源码结构断言（无 Lua 运行时也能跑）')
    for name, fn in [
        ('参数恢复：未知值不写回', t_lua_param_restore_unknown_blocks_write),
        ('参数恢复：四种结局齐全', t_lua_param_restore_has_four_outcomes),
        ('紫箱判据两条路径共用', t_lua_chest_predicate_shared),
        ('scan-done 写 cycle_ok', t_lua_cycle_ok_written),
        ('20000 边界探测异常不算完整', t_lua_boundary_probe_not_complete),
        ('雷达异常不清蛋记忆', t_lua_radar_prune_guarded_by_success),
        ('主 chunk local 未超上限', t_lua_locals_under_limit),
        ('单位表缺失不算成功空表', t_lua_units_invalid_not_empty),
        ('无效快照不写盘不撤点', t_lua_snapshot_guards_writes),
        ('紫箱采集与蛋雷达解耦', t_lua_egg_radar_decoupled),
    ]:
        check(name, fn)

    print('[9] 证据样本与审查应答')
    for name, fn in [
        ('obj33 证据样本可解析', t_evidence_obj33_sample),
        ('Lua 回归脚手架在包内', t_lua_harness_present),
        ('snapshot.txt 四态判定', t_read_snapshot_states),
        ('GUI 删除门控看采集状态', t_ui_gates_prune_on_snapshot),
    ]:
        check(name, fn)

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
