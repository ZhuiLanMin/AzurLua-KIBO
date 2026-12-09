#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-1 的 Lua 层回归：param_restore 在「当前值读不到」时不得写回。

跑的是 `kibo.hudrange-0.5.29/main.lua` 的真实 on_start / on_tick / on_stop，
不是复制出来的逻辑。需要 `lupa`（`pip install lupa`）。

用法：
    python tools/lua-harness/run_param_restore.py

退出码：0 = 全过；1 = 有失败；77 = 跳过（未安装 lupa）。
跳过不算失败：审查环境通常没有 lupa，这一项属于加分项。
"""

from __future__ import annotations

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MAIN = os.path.join(ROOT, "kibo.hudrange-0.5.29", "main.lua")
SPEC = os.path.join(HERE, "param_restore_spec.lua")


def main() -> int:
    try:
        from lupa import LuaRuntime  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        print("跳过：未安装 lupa（%s）" % exc)
        print("如需复验 P1-1，请先 `pip install lupa` 后重新运行。")
        return 77

    if not os.path.isfile(MAIN):
        print("找不到被测文件：%s" % MAIN)
        return 1

    src = io.open(MAIN, encoding="utf-8").read()
    spec = io.open(SPEC, encoding="utf-8").read()
    L = LuaRuntime(unpack_returned_tuples=True)
    res = L.execute(spec)(src)

    def num(scene, key):
        return float(res[scene][key])

    def flag(scene, key):
        return bool(res[scene][key])

    print("P1-1 param_restore 回归（%s）" % os.path.basename(MAIN))
    print("=" * 60)

    A, B, C = res["A"], res["B"], res["C"]
    print("A 读取故障：apply 后 =%.2f  最终 =%.2f  额外写入 =%d"
          % (num("A", "applied"), num("A", "final"), int(A["writes"])))
    print("            记录「当前值未知」=%s  汇总记未知=%s"
          % (flag("A", "says_unknown"), flag("A", "says_summary_unknown")))
    print("B 第三方改动：apply 后 =%.2f  最终 =%.2f  额外写入 =%d  记冲突=%s"
          % (num("B", "applied"), num("B", "final"), int(B["writes"]),
             flag("B", "says_conflict")))
    print("C 正常还原：apply 后 =%.2f  最终 =%.2f  写过原值=%s  汇总成功=%s"
          % (num("C", "applied"), num("C", "final"), flag("C", "wrote_orig"),
             flag("C", "says_ok")))

    ok = True
    checks = [
        ("A apply 生效", abs(num("A", "applied") - 1.5) < 1e-6),
        ("A 读失败时不写回", int(A["writes"]) == 0),
        ("A 值保持不动", abs(num("A", "final") - 1.5) < 1e-6),
        ("A 日志记「当前值未知」", flag("A", "says_unknown")),
        ("A 汇总记未知", flag("A", "says_summary_unknown")),
        ("B 不改第三方值", abs(num("B", "final") - 1.2) < 1e-6),
        ("B 零写入", int(B["writes"]) == 0),
        ("B 记冲突", flag("B", "says_conflict")),
        ("C 还原为原值", abs(num("C", "final") - 1.0) < 1e-6),
        ("C 确实写过原值", flag("C", "wrote_orig")),
    ]
    print()
    for name, passed in checks:
        print("  %-24s %s" % (name, "ok" if passed else "FAIL"))
        ok = ok and passed

    if not ok:
        print("\n场景 A 日志：")
        logs = A["logs"]
        for i in range(1, len(logs) + 1):
            print("  " + str(logs[i]))

    print("=" * 60)
    print("结果:", "通过" if ok else "失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
