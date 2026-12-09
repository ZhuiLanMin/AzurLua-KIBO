# -*- coding: utf-8 -*-
"""kibo-server.exe 的冒烟测试（用 Python 做，避免 PowerShell 的管道捕获问题）。

为什么单独一个脚本：DSH 沙箱禁止「捕获另一个程序的输出」（piped stdio EPERM），
`build-server.ps1` 里 `& curl.exe ...` 这种写法会直接挂住，
表现为构建卡在 `[2/3] 冒烟测试`。这里用 Python 的 urllib 在自己进程内发请求，
子进程的 stdout 走 DEVNULL，不涉及任何管道。

用法：
    python tools/smoke_server.py <exe 路径> <端口>

退出码 0 = 全部通过；非 0 = 失败（stdout 里有失败项）。
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request


def _get(url, timeout=5.0):
    """→ (status, body bytes)；连接失败抛异常。"""
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read()


def main():
    if len(sys.argv) < 3:
        print('FAIL: 用法 smoke_server.py <exe> <port>')
        return 2
    exe = sys.argv[1]
    port = int(sys.argv[2])
    base = 'http://127.0.0.1:%d' % port
    fails = []

    env = dict(os.environ)
    # PyInstaller onefile 需要「长路径」的 TEMP；短名（含 ~1）会报
    # "Could not create temporary directory"，这里统一指向系统盘根下的 Temp。
    tmp_root = os.path.join(os.environ.get('SystemDrive', 'C:') + os.sep, 'Temp')
    try:
        os.makedirs(tmp_root, exist_ok=True)
        env['TEMP'] = tmp_root
        env['TMP'] = tmp_root
    except Exception:
        pass

    proc = subprocess.Popen(
        [exe, '--port', str(port), '--no-browser'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        ready = False
        for _ in range(40):
            time.sleep(0.25)
            try:
                status, _body = _get(base + '/api/health', timeout=3)
                if status == 200:
                    ready = True
                    break
            except Exception:
                pass
        if not ready:
            print('FAIL: server 在 10 秒内没有起来')
            return 1
        print('  health        : 200')

        try:
            status, body = _get(base + '/api/state?file=heartbeat.txt')
        except urllib.error.HTTPError as exc:
            status, body = exc.code, b''
        if status != 200:
            fails.append('/api/state?file=heartbeat.txt 返回 %s' % status)
        elif b'#ts=' not in body:
            fails.append('heartbeat.txt 内容里没有 #ts=')
        else:
            print('  heartbeat     : 200, 含 #ts=')

        try:
            status, _b = _get(base + '/api/state?file=..%2F..%2Fenabled.ini')
        except urllib.error.HTTPError as exc:
            status = exc.code
        except Exception:
            status = -1
        if status == 200:
            fails.append('越界路径没有被拒绝')
        else:
            print('  越界路径      : 已拒绝 (%s)' % status)

        for path in ('/api/board', '/api/board/'):
            try:
                status, _b = _get(base + path)
            except urllib.error.HTTPError as exc:
                status = exc.code
            except Exception:
                status = -1
            if status != 404:
                fails.append('内部路由 %s 返回 %s（对外包必须是 404）' % (path, status))
        if not any('内部路由' in f for f in fails):
            print('  内部路由      : /api/board 与 /api/board/ 均 404')

        try:
            status, _b = _get(base + '/api/maps')
            if status != 200:
                fails.append('/api/maps 返回 %s' % status)
            else:
                print('  maps          : 200')
        except Exception as exc:
            fails.append('/api/maps 请求失败：%s' % exc)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    if fails:
        for f in fails:
            print('FAIL: ' + f)
        return 1
    print('OK: 冒烟全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
