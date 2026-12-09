# AzurLua-KIBO

[![CI](https://github.com/ZhuiLanMin/AzurLua-KIBO/actions/workflows/ci.yml/badge.svg)](https://github.com/ZhuiLanMin/AzurLua-KIBO/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

《Azur Promilia（蓝色星原：旅谣）》的**每日奇波 / 蛋清理 + 紫色宝箱点位**辅助工具链：游戏内 Lua mod + 桌面 GUI + 本机地图服务。

> 定位很小：帮你把**当天该清理的特殊奇波与蛋、紫色宝箱**找出来日常清理；
> 不管理长期探索进度，不修改游戏资源，不上传任何数据。
> 项目创建本意仅为减少重复操作，使用工具风险自负，您应充分了解并自愿承担使用本工具可能带来的所有后果，包括但不限于账号被警告或封禁。
> 因使用本软件产生的一切问题及后果，均与本项目及贡献者无关。请勿将本软件用于代练、售卖等任何商业或营利性目的。
---

## 组件

| 组件 | 目录 | 作用 |
| --- | --- | --- |
| **mod** | `kibo.hudrange-0.5.29/` | 通过 AzurLua 加载器注入游戏的 Lua 脚本：采集奇波提示、蛋与紫色宝箱，写状态文件，临时放大 AOI 做全图建库 |
| **GUI** | `kibo-tool/` | `kibo_ui.py`（入口）+ `kibo_tool.py`（业务层）：待清理列表、距离/方位、扫描建库、记忆库维护 |
| **Server** | `tools/map_server.py` + `tools/webcore.py` | 只读本机 HTTP 服务（`127.0.0.1:8770`），给地图页提供数据 |
| **Map** | `docs/map.html` + `docs/mapdata/maps.json` | 浏览器里的全图视图：把世界坐标投影到游戏底图上 |
| **Checker** | `tools/check_state.py` | 状态文件契约校验器（CI 与打包前都跑） |
| **Tests** | `tools/selftest.py` | 91 项离线自测：扫描判定、心跳/会话、周期边界、删除门槛、宝箱 fail-closed、实时蛋列表、路径解析、错误码 |

数据流（全部在本机文件系统）：

```
游戏 ──IL2CPP 反射──> mod ──写──> <AzurLua>/state/kibo.hudrange/*.txt|json
                                        │
                        ┌───────────────┼────────────────┐
                        ▼               ▼                ▼
                   GUI(读/维护)    Server(只读API)     check_state(只读)
                        │               │
                        └──写 known/eggs/ini          ▼
                                                  map.html
```

状态文件格式见 [`docs/CONTRACT.md`](docs/CONTRACT.md)（契约 2.6），用户向说明见 [`使用说明.md`](使用说明.md)。

---

## 功能

- 奇波 / 蛋的实时列表：距离、方位、来源（实时 or 本周期记忆 / 扫描建库）
- **紫色宝箱追踪**：列表 + 地图点位 + 雷达行；开启后从清单和地图撤点。
  宝箱按玩家个人**浮动刷新**（不绑每日 04:00），只有后续扫描/实时再次发现才回到清单；
  扫描建库顺带累积全图点位，跨重启保留
- 「扫描建库」：临时放大 AOI，全图枚举蛋并写入当前周期库
- 每日 04:00（UTC+8）世界刷新后，旧周期数据自动作废，不伪装成今天的目标
- 清理判定：进入判定半径并停留后，从提示表消失 → 从清单移除；**快照不可信时只显示不删**
- 自动探测 AzurLua 安装位置（任意盘符 / 目录名），找不到时可手动指定
- 错误码贯穿界面（`E-101` / `E-105` / `E-107` / `E-301` / `E-309` / `E-601` …），按码可查
- 加载器把 Lua 运行时判 FAILED 时，GUI/地图明确显示「运行时已终止」，而不是只报数据过期
- 本地地图：`启动地图.cmd` → `http://127.0.0.1:8770/map.html`

---

## 快速开始

### 1. 安装 mod

需要先装好 **AzurLua** 加载器并让游戏能正常加载 Lua mod。

把 `kibo.hudrange-0.5.29/` 整个复制到 AzurLua 的 mods 目录，目录名保持 `kibo.hudrange`：

```
<AzurLua 安装目录>\mods\kibo.hudrange\
    main.lua
    mod.ini
    config.ui.json
```

在 AzurLua 管理器里勾选启用，重启游戏（或重载 mod）。

### 2. 运行 GUI

- 如果拿到的是构建好的包：双击 `gui\kibo-tool.exe`
- 如果只有源码：见下面的「从源码构建」

GUI 会自动找 AzurLua 的 `state` 目录；找不到时顶部会出现 `[E-101]`，点一下选目录即可。

### 3. 地图（可选）

**用构建好的包**：双击 `启动地图.cmd`（它与 `kibo-server.exe` 同级），浏览器打开
`http://127.0.0.1:8770/map.html`。

> ⚠️ 仓库里**没有**那个成品 `启动地图.cmd` —— 它只随 **Release 的运行包**发布。
> 从仓库克隆的话，双击仓库根目录的 `启动地图.cmd`（源码版，需要本机 Python），
> 或者直接用下面的命令。

**只跑源码**：

```powershell
python tools/map_server.py --no-browser      # 默认 127.0.0.1:8770
# 然后浏览器打开 http://127.0.0.1:8770/map.html
```

> 仓库**不包含游戏底图**（版权归游戏方）。`docs/mapdata/maps.json` 里的 `image` 是相对路径
> `images/<area>.jpg`，需要你自己生成：

```powershell
python tools/mapdata.py --source "<你的游戏地图资源目录>" --out docs/mapdata/maps.json
```

- `--source` 默认指向 `D:\GAME\LanYuan\ok-ap\data\apps\ok-ap\working\assets\map`，请按自己的安装位置传参；
- 它只读 `map.json` / `reference.jpg`，把投影参数与传送点写进 `maps.json`，**不复制**游戏图片；
- 生成出来的 `image` 是**绝对路径**，此时需要把环境变量 `KIBO_MAP_ASSET_ROOT` 指向同一个
  `assets\map` 目录，地图服务才会放行底图请求（默认只允许 `docs\mapdata` 下的相对路径）。

> 地图底图与投影参数借用自 **ok-ap** 项目（AGPL-3.0，已获作者同意使用）。本项目**没有复制它的
> 源代码**，地图前端、地图服务与投影脚本都是独立实现；授权边界与再分发要求见 [`NOTICE.md`](NOTICE.md)。

---

## 从源码构建

环境：Windows 10/11、Python 3.12+（实测 3.14）、PowerShell 5.1、无第三方运行时依赖
（GUI 只用 `tkinter`，其余只用标准库）。

```powershell
# GUI（onedir）
powershell -ExecutionPolicy Bypass -File tools/build.ps1 -Version 1.0.2

# 地图服务（onefile，控制台程序）
powershell -ExecutionPolicy Bypass -File tools/build-server.ps1 -Version 1.0.2
```

产物：

- `kibo-tool/dist/kibo-tool/kibo-tool.exe`
- `dist/server/kibo-server.exe`

打包前会自动跑 `check_state.py`（GUI）与 HTTP 冒烟测试（Server：`/api/health`、
`/api/state?file=heartbeat.txt`、越界路径拒绝、`/api/board` 必须 404）。

---

## 测试

```powershell
python tools/selftest.py                                     # 91 项离线自测，不需要游戏
python tools/check_state.py --state fixtures/state --quiet    # 契约校验（0 错 0 警）
python -m py_compile kibo-tool/kibo_ui.py kibo-tool/kibo_tool.py tools/webcore.py tools/map_server.py
```

`fixtures/state/` 是**脱敏**样本（账号固定 `1000000001`，会话/时间戳固定）；
`fixtures/state-legacy/` 是旧协议样本，专用于「旧格式必须拒绝提交」的回归用例。

---

## 目录结构

```
kibo.hudrange-0.5.29/   Lua mod（main.lua / mod.ini / config.ui.json）
kibo-tool/              GUI（kibo_ui.py 入口 + kibo_tool.py 业务层 + config.json 示例）
tools/                  Server / 契约校验 / 自测 / 构建脚本 / 地图数据脚本
docs/                   数据契约、地图前端、maps.json
fixtures/               脱敏状态样本（正式 + legacy）
使用说明.md              面向用户的使用与排错文档（含错误码表）
```

---

## 边界与隐私

- 宝箱「已知点位」和「当前可开」是两回事：历史点位只留在 `chest-index.json`，
  本次没看到就不进列表 / 不画地图，避免让你白跑。

- **不含游戏资源**：底图、模型、音频等一律不进仓库；`maps.json` 只记录投影参数与相对路径。
- **素材来源写明**：地图底图与投影参数借用自 ok-ap（AGPL-3.0，作者已同意），代码未复制，
  授权边界见 [`NOTICE.md`](NOTICE.md)。
- **不含用户数据**：`fixtures/` 全部脱敏；仓库里没有真实账号、会话、坐标记录。
- **不含内部项目管理内容**：任务看板、缺陷库、知识库、发布流水线脚本属于维护者本地工具，不在本仓库。
- **不联网**：GUI 与 mod 都不发起网络请求；地图服务只监听 `127.0.0.1`，只读本机状态文件。
- **无遥测**：不收集、不上报任何使用数据。

---

## 免责声明

本项目是**第三方、非官方**的工具，与游戏开发商/发行商无关，不包含也不分发任何游戏资源。

- 修改游戏内存/反射调用可能违反游戏服务条款，**使用风险自负**；
- 不同游戏版本、不同加载器版本的兼容性不保证；
- 请遵守所在地区法律与游戏用户协议；不要用于商业用途或破坏性用途。

---

## 贡献 / 安全

- 参与开发：见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 报告安全问题：见 [`SECURITY.md`](SECURITY.md)（请走 GitHub 私密安全公告，不要开公开 issue）
- 版本变更：见 [`CHANGELOG.md`](CHANGELOG.md)

## License

[MIT](LICENSE) © 2026 AzurLua-KIBO contributors

---

<details>
<summary>English summary</summary>

AzurLua-KIBO is a small, local-only toolkit for *Azur Promilia*: a Lua mod that exposes daily
"special kibo / egg" hints, a Tkinter GUI that maintains a per-cycle cleanup list, and a
read-only localhost map server. No game assets, user data, telemetry, or network access are
included. Requires the AzurLua mod loader on Windows. Source-only; build with the PowerShell
scripts under `tools/`. Licensed MIT. Use at your own risk and follow the game's terms of service.

</details>
