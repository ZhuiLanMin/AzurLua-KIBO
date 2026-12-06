#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mapdata.py —— 从 ok-ap 的地图资产提取「投影参数 + 传送点」，输出 docs/mapdata/maps.json。

数据来源（只读，**不复制** reference.jpg，只在 image 里记绝对路径，AGPL 合规）:
    D:\\GAME\\LanYuan\\ok-ap\\data\\apps\\ok-ap\\working\\assets\\map\\<area_id>\\
        map.json + reference.jpg

用法:
    python tools/mapdata.py                     # 提取 -> 写 docs/mapdata/maps.json
    python tools/mapdata.py --source D:\\other\\map
    python tools/mapdata.py --selfcheck          # 提取 + 写盘 + 投影自检（误差 >= 16px 退出码 1）
    python tools/mapdata.py --selfcheck --dry-run   # 只自检，不写盘

投影公式（与 ok-ap / 游戏侧一致，已验证）:
    scale = width / scene_width
    dx, dz = world_x - offset_x, world_z - offset_z
    c, s  = cos(radians(rotation)), sin(radians(rotation))
    px = width/2  + scale * ( c*dx + s*dz)
    py = height/2 - scale * ( c*dz - s*dx)

    反向:
    rx, rz = (px - width/2)/scale, (height/2 - py)/scale
    world_x = offset_x + c*rx - s*rz
    world_z = offset_z + s*rx + c*rz

注意 rotation 有 0 / 90 / 180（家园图是 90），**不要写死**；
px/py 属于 width×height 逻辑坐标系，显示到 reference.jpg 要乘
reference_size[0]/width（100000 是 1536/8192 = 0.1875，200000 是 1536/2048 = 0.75）。

Python 3.14，只用标准库。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

# ---------------------------------------------------------------- 常量

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = Path(r"D:\GAME\LanYuan\ok-ap\data\apps\ok-ap\working\assets\map")
DEFAULT_OUT = ROOT_DIR / "docs" / "mapdata" / "maps.json"

#: waypoint 投影误差上限（像素）。超过说明公式或坐标系搞错了。
TOLERANCE_PX = 16.0

#: ok-ap 的 map.json 里这些字段必须有
REQUIRED_KEYS = ("area_id", "scene_id", "name", "width", "height",
                 "reference_size", "scene_size", "map_offset", "map_rotation")


# ---------------------------------------------------------------- 投影

def project(meta: dict, world_x: float, world_z: float) -> tuple[float, float]:
    """世界坐标 -> width×height 逻辑像素坐标。"""
    width = float(meta["width"])
    height = float(meta["height"])
    scene_w, scene_h = float(meta["scene_size"][0]), float(meta["scene_size"][1])
    off_x, off_z = float(meta["offset"][0]), float(meta["offset"][1])
    rotation = float(meta["rotation"])

    scale_x = width / scene_w if scene_w else 1.0
    scale_y = height / scene_h if scene_h else 1.0
    dx, dz = world_x - off_x, world_z - off_z
    rad = math.radians(rotation)
    c, s = math.cos(rad), math.sin(rad)
    px = width / 2.0 + scale_x * (c * dx + s * dz)
    py = height / 2.0 - scale_y * (c * dz - s * dx)
    return px, py


def unproject(meta: dict, px: float, py: float) -> tuple[float, float]:
    """width×height 逻辑像素坐标 -> 世界坐标（供自检做往返校验）。"""
    width = float(meta["width"])
    height = float(meta["height"])
    scene_w, scene_h = float(meta["scene_size"][0]), float(meta["scene_size"][1])
    off_x, off_z = float(meta["offset"][0]), float(meta["offset"][1])
    rotation = float(meta["rotation"])

    scale_x = width / scene_w if scene_w else 1.0
    scale_y = height / scene_h if scene_h else 1.0
    rx = (px - width / 2.0) / scale_x
    rz = (height / 2.0 - py) / scale_y
    rad = math.radians(rotation)
    c, s = math.cos(rad), math.sin(rad)
    return off_x + c * rx - s * rz, off_z + s * rx + c * rz


# ---------------------------------------------------------------- 提取

def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _pair(value, default=(0.0, 0.0)) -> list[float]:
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return [_num(value[0], default[0]), _num(value[1], default[1])]
    return [default[0], default[1]]


def _vector(value, default=(0.0, 0.0, 0.0)) -> list[float]:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return [_num(value[0], default[0]), _num(value[1], default[1]),
                _num(value[2], default[2])]
    return list(default)


def normalize(raw: dict, area_dir: Path) -> dict:
    """把 ok-ap 的 map.json 归一成我们的格式（不含原始像素以外的多余字段）。"""
    missing = [k for k in REQUIRED_KEYS if k not in raw]
    if missing:
        raise ValueError(f"map.json 缺少字段: {', '.join(missing)}")

    width = int(_num(raw.get("width"), 0))
    height = int(_num(raw.get("height"), 0))
    if width <= 0 or height <= 0:
        raise ValueError(f"width/height 非法: {width}x{height}")

    scene_size = _pair(raw.get("scene_size"), (0.0, 0.0))
    if scene_size[0] <= 0 or scene_size[1] <= 0:
        raise ValueError(f"scene_size 非法: {scene_size}")

    ref = _pair(raw.get("reference_size"), (1536.0, 1536.0))
    if ref[0] <= 0 or ref[1] <= 0:
        ref = [1536.0, 1536.0]

    image = area_dir / "reference.jpg"
    image_str = str(image.resolve()) if image.is_file() else ""

    waypoints = []
    for item in raw.get("teleports") or []:
        if not isinstance(item, dict):
            continue
        world = _vector(item.get("world_pos"))
        pixel = _pair(item.get("pixel"), (float("nan"), float("nan")))
        if pixel[0] != pixel[0] or pixel[1] != pixel[1]:
            # 原始 pixel 缺失时用公式补一个，便于自检发现坏数据
            pixel = list(project(
                {"width": width, "height": height, "scene_size": scene_size,
                 "offset": _pair(raw.get("map_offset")), "rotation": _num(raw.get("map_rotation"))},
                world[0], world[2]))
        waypoints.append({
            "id": int(_num(item.get("id"), 0)),
            "name": str(item.get("name") or ""),
            "category": str(item.get("category") or ""),
            "mark_type_name": str(item.get("mark_type_name") or ""),
            "worldmap_id": int(_num(item.get("worldmap_id"), 0)),
            "world": [round(world[0], 4), round(world[1], 4), round(world[2], 4)],
            "pixel": [round(pixel[0], 2), round(pixel[1], 2)],
        })

    return {
        "area_id": int(_num(raw.get("area_id"), 0)),
        "scene_id": int(_num(raw.get("scene_id"), 0)),
        "name": str(raw.get("name") or f"area-{raw.get('area_id')}"),
        "width": width,
        "height": height,
        "reference_size": [int(ref[0]), int(ref[1])],
        "scene_size": [round(scene_size[0], 4), round(scene_size[1], 4)],
        "offset": [round(_pair(raw.get("map_offset"))[0], 4),
                   round(_pair(raw.get("map_offset"))[1], 4)],
        "rotation": round(_num(raw.get("map_rotation")), 4),
        "image": image_str,
        "waypoints": waypoints,
    }


def extract(source: Path) -> dict:
    """扫描 source 下的 <area_id>/map.json，返回 maps.json 的完整 payload。"""
    if not source.is_dir():
        raise FileNotFoundError(f"来源目录不存在: {source}")

    maps: list[dict] = []
    problems: list[str] = []
    for area_dir in sorted(p for p in source.iterdir() if p.is_dir()):
        raw_file = area_dir / "map.json"
        if not raw_file.is_file():
            continue
        try:
            raw = json.loads(raw_file.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"{area_dir.name}: 读取 map.json 失败 ({exc})")
            continue
        if not isinstance(raw, dict):
            problems.append(f"{area_dir.name}: map.json 顶层不是对象")
            continue
        try:
            maps.append(normalize(raw, area_dir))
        except ValueError as exc:
            problems.append(f"{area_dir.name}: {exc}")
            continue
        if not maps[-1]["image"]:
            problems.append(f"{area_dir.name}: 缺少 reference.jpg（底图接口会 404）")

    maps.sort(key=lambda m: m["area_id"])
    return {
        "version": 1,
        "generated": date.today().isoformat(),
        "source": str(source.resolve()),
        "maps": maps,
        "_problems": problems,
    }


# ---------------------------------------------------------------- 自检

def selfcheck(payload: dict, tolerance: float = TOLERANCE_PX) -> tuple[bool, float]:
    """对每个 waypoint 用公式从 world 算 pixel，与原始 pixel 比较；打印每图最大误差。"""
    print("=" * 78)
    print("[自检] 投影公式回算 waypoint.pixel（误差应为 0 附近；上限 %.1f px）" % tolerance)
    print("=" * 78)
    worst_all = 0.0
    total = 0
    failed = False
    for meta in payload["maps"]:
        worst = 0.0
        worst_wp = None
        for wp in meta["waypoints"]:
            wx, _wy, wz = wp["world"]
            px, py = project(meta, wx, wz)
            err = math.hypot(px - wp["pixel"][0], py - wp["pixel"][1])
            if err > worst:
                worst, worst_wp = err, wp
        total += len(meta["waypoints"])
        worst_all = max(worst_all, worst)
        flag = "OK" if worst < tolerance else "超标"
        print(f"  {meta['area_id']:>7}  {meta['name']:<8} "
              f"rot={meta['rotation']:>5.1f}°  传送点 {len(meta['waypoints']):>2} 个  "
              f"最大误差 {worst:>9.4f} px  [{flag}]")
        if worst >= tolerance:
            failed = True
            if worst_wp:
                print(f"          最差点: {worst_wp['name']} world={worst_wp['world']} "
                      f"pixel={worst_wp['pixel']}")
    print("-" * 78)
    print(f"  合计 {len(payload['maps'])} 张图 / {total} 个传送点；"
          f"全局最大误差 {worst_all:.4f} px")
    if failed:
        print(f"  [失败] 存在超过 {tolerance:.1f} px 的图，投影公式或坐标系有问题。")
    else:
        print(f"  [通过] 全部低于 {tolerance:.1f} px。")

    # 反向投影往返校验（顺带验证 docs/map.html 的鼠标坐标读数）
    rt_worst = 0.0
    for meta in payload["maps"]:
        for wp in meta["waypoints"]:
            wx, _wy, wz = wp["world"]
            px, py = project(meta, wx, wz)
            bx, bz = unproject(meta, px, py)
            rt_worst = max(rt_worst, math.hypot(bx - wx, bz - wz))
    print(f"  反向投影往返最大误差 {rt_worst:.6f} 世界单位"
          f"（{rt_worst * (payload['maps'][0]['width'] / payload['maps'][0]['scene_size'][0]) if payload['maps'] else 0:.6f} px @ 首图）")
    return (not failed), worst_all


# ---------------------------------------------------------------- 写盘

def write_payload(payload: dict, out: Path) -> None:
    body = {k: v for k, v in payload.items() if not k.startswith("_")}
    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(out)


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="提取 ok-ap 地图投影参数与传送点 -> docs/mapdata/maps.json（标准库）")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE),
                        help=f"ok-ap 的 assets/map 目录（默认 {DEFAULT_SOURCE}）")
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help="输出文件（默认 docs/mapdata/maps.json）")
    parser.add_argument("--selfcheck", action="store_true",
                        help="跑投影自检：waypoint 的 world -> pixel 与原始 pixel 比较，打印最大误差")
    parser.add_argument("--dry-run", action="store_true", help="只提取/自检，不写盘")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE_PX,
                        help=f"自检误差上限（像素，默认 {TOLERANCE_PX}）")
    args = parser.parse_args(argv)

    source = Path(args.source)
    out = Path(args.out)
    try:
        payload = extract(source)
    except FileNotFoundError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    if not payload["maps"]:
        print(f"[错误] {source} 下没有找到任何 <area_id>/map.json", file=sys.stderr)
        return 1

    print(f"[提取] 来源: {source}")
    print(f"[提取] 共 {len(payload['maps'])} 张图:")
    for meta in payload["maps"]:
        print(f"  - area={meta['area_id']} scene={meta['scene_id']} "
              f"{meta['name']} {meta['width']}x{meta['height']} "
              f"rot={meta['rotation']}° 传送点={len(meta['waypoints'])} "
              f"image={'有' if meta['image'] else '缺失'}")
    for problem in payload.get("_problems", []):
        print(f"[警告] {problem}", file=sys.stderr)

    if not args.dry_run:
        try:
            write_payload(payload, out)
        except OSError as exc:
            print(f"[错误] 写入 {out} 失败: {exc}", file=sys.stderr)
            return 1
        print(f"[写出] {out}  ({out.stat().st_size} 字节)")
    else:
        print("[写出] 已跳过（--dry-run）")

    if args.selfcheck:
        ok, worst = selfcheck(payload, args.tolerance)
        if not ok:
            return 1
        print(f"[自检] 通过，最大误差 {worst:.4f} px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
