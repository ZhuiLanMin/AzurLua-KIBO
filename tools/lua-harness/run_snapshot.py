#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复审第 3 轮两个 P1 的 Lua 层回归（快照有效性 / 蛋雷达开关解耦）。

跑的是 `kibo.hudrange-0.5.29/main.lua` 的真实 on_start / on_tick，
不是复制出来的逻辑。需要 `lupa`（`pip install lupa`）。

用法：
    python tools/lua-harness/run_snapshot.py

退出码：0 = 全过；1 = 有失败；77 = 跳过（未安装 lupa）。
"""

from __future__ import annotations

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MAIN = os.path.join(ROOT, "kibo.hudrange-0.5.29", "main.lua")
SPEC = os.path.join(HERE, "snapshot_spec.lua")


def main() -> int:
    try:
        from lupa import LuaRuntime  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        print("跳过：未安装 lupa（%s）" % exc)
        print("如需复验这两个 P1，请先 `pip install lupa` 后重新运行。")
        return 77

    if not os.path.isfile(MAIN):
        print("找不到被测文件：%s" % MAIN)
        return 1

    src = io.open(MAIN, encoding="utf-8").read()
    spec = io.open(SPEC, encoding="utf-8").read()
    L = LuaRuntime(unpack_returned_tuples=True)
    res = L.execute(spec)(src)

    A, B, C = res["A"], res["B"], res["C"]

    def flag(scene, key):
        return bool(res[scene][key])

    def text(scene, key):
        v = res[scene][key]
        return "" if v is None else str(v)

    print("快照有效性 / 雷达开关回归")
    print("=" * 64)
    print("A 单位表不可用（WorldMapMgr 缺失）")
    print("   先看到过箱子 =%s ；被误记为已开启 =%s"
          % (flag("A", "saw_chest_first"), flag("A", "opened")))
    print("B 关闭蛋雷达（箱子仍在视野）")
    print("   被误记为已开启 =%s ；chests.txt 仍保留箱子 =%s"
          % (flag("B", "opened"), flag("B", "chests_kept")))
    print("C 对照：箱子真的消失")
    print("   记为已开启 =%s（必须为真，否则说明假环境没搭好）" % flag("C", "opened"))
    print("D get_Values 反射抛异常")
    print("   异常前是 valid =%s ；异常后 state =%s ；误记已开启 =%s"
          % (flag("D", "was_valid"), text("D", "now_state"), flag("D", "opened")))
    print("E 枚举撞 20000 上限被截断")
    print("   state =%s ；eggs.txt 是否仍写 =%s"
          % (text("E", "now_state"), "是" if res["E"]["egg_written"] else "否"))
    print("F 关闭蛋雷达但蛋在视野")
    print("   eggs.txt 有写入 =%s ；含蛋 id =%s ；带 #snapshot=valid =%s"
          % (flag("F", "eggs_written"), flag("F", "eggs_has_id"),
             flag("F", "eggs_valid_mark")))
    print("G spawner=巢 但有外壳（真蛋）")
    print("   eggs.txt 含该蛋 =%s（必须为真）" % flag("G", "eggs_has_id"))
    print("H spawner=巢 且无外壳（空窝）")
    print("   eggs.txt 含该蛋 =%s（必须为假）" % flag("H", "eggs_has_id"))

    checks = [
        ("A 前置：确实先看到过箱子", flag("A", "saw_chest_first")),
        ("A manager 缺失不误判开启", not flag("A", "opened")),
        ("B 关蛋雷达不误判开启", not flag("B", "opened")),
        ("B 关蛋雷达仍写宝箱快照", flag("B", "chests_kept")),
        ("C 真消失仍能判定开启", flag("C", "opened")),
        ("D 异常前确实是 valid", flag("D", "was_valid")),
        ("D 反射异常后不再 valid", text("D", "now_state") != "valid"),
        ("D 反射异常不误判开启", not flag("D", "opened")),
        ("E 截断标 partial 而非 valid", text("E", "now_state") == "partial"),
        ("E 截断时不写 eggs.txt", res["E"]["egg_written"] is None),
        ("F 关蛋雷达仍写 eggs.txt", flag("F", "eggs_written")),
        ("F eggs.txt 含当前蛋", flag("F", "eggs_has_id")),
        ("F eggs.txt 带 #snapshot=valid", flag("F", "eggs_valid_mark")),
        ("G 巢 spawner 但有外壳仍算真蛋", flag("G", "eggs_has_id")),
        ("H 巢 spawner 且无外壳算空窝", not flag("H", "eggs_has_id")),
    ]
    print()
    ok = True
    for name, passed in checks:
        print("  %-30s %s" % (name, "ok" if passed else "FAIL"))
        ok = ok and passed

    if not ok:
        for scene in ("A", "B", "C", "D", "E", "F"):
            print("\n场景 %s 日志：" % scene)
            logs = res[scene]["log"]
            for i in range(1, len(logs) + 1):
                print("  " + str(logs[i]))

    print("=" * 64)
    print("结果:", "通过" if ok else "失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
