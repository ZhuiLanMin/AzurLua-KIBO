# kibo 工具链 1.0.3 — 源码审查包

本包是发行产物 `kibo-1.0.3.zip` 对应的**源码副本**，供第三方审查使用。
目录结构与工作区保持一致；运行路径依赖（如 `tools/map_server.py` 用 `__file__`
推算 `docs/`）在复制后仍然成立。

> **版本说明**：1.0.2（重新构建）。本包在第二次 1.0.2 封包的基础上，重打了 GUI / 地图服务
> （路径探测、错误码、误报、乱码）；Lua 逻辑未改，版本号保持 1.0.2，
> 具体构建以 `RELEASE-MANIFEST*.txt` 的 buildId 区分。
> 本包不含内部管理内容，边界见第六节。

---

## 一、产物 ↔ 源码对应

| 发行产物 | 源码 | 备注 |
| --- | --- | --- |
| `gui\kibo-tool.exe` | **`kibo-tool\kibo_ui.py`** | 当前卡片式 UI 入口（1.0.2 重新构建版） |
| `gui\kibo-tool.exe`（业务层） | `kibo-tool\kibo_tool.py` | 被 `kibo_ui.py` 导入；里面还留着旧入口代码，**不是**打包入口 |
| `kibo-server.exe` | `tools\map_server.py`（+ `tools\webcore.py`） | 地图服务；不含内部看板代码 |
| `mod\main.lua` | `kibo.hudrange-0.5.29\main.lua` | |
| `mod\config.ui.json` | `kibo.hudrange-0.5.29\config.ui.json` | |
| `mod\mod.ini` | `kibo.hudrange-0.5.29\mod.ini` | |
| `docs\map.html` | `docs\map.html` | |
| `docs\mapdata\maps.json` | `tools\mapdata.py` 生成（静态数据） | |
| `启动地图.cmd` | `tools\start-map.cmd` | |

辅助文件：

| 文件 | 作用 |
| --- | --- |
| `tools\build.ps1` | GUI 打包脚本；打包前用 `fixtures\state` 跑契约校验 |
| `tools\build-server.ps1` | Server 打包脚本；附独立构建清单与冒烟测试 |
| `tools\pack-source.ps1` | 打本源码包（从工作区现取 + 逐文件比对 + SHA256SUMS 自校验） |
| `tools\pack-release.ps1` | 组装发行包（校验 GUI/Server manifest 版本与 `-Version` 一致） |
| `tools\check_state.py` | `state/` 目录数据文件格式校验（契约 1.5） |
| `tools\mapdata.py` | 从游戏资源生成 `docs/mapdata/maps.json` |
| `tools\server-config.example.json` | 状态目录配置样例，打包/部署时复制成 `server-config.json` |
| `tools\selftest.py` | **离线自测**（42 项，不需要游戏）：扫描完成判定、会话/周期判定、04:00 边界公式、损坏三态、记忆库清理、路径解析/错误码（任意安装位置、E-101/E-105/E-309、服务端与 GUI 结论一致）、三处契约版本一致、契约校验。审查方直接 `python tools\selftest.py` |
| `fixtures\state\` | 脱敏的最小状态样本，构建校验与回归用 |
| `docs\CONTRACT.md` | `state/` 文件契约（当前 1.4），改动数据格式前应先读 |

> **本包不含内部管理内容**：项目看板数据（`board.json`）、缺陷库（`bugs.json`）、
> 知识库（`docs\kb\`）、看板生成与启动脚本均已在打包时剔除。

---

## 二、构建方式

### GUI（`gui\kibo-tool.exe`）

```powershell
cd <本包根目录>
powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Clean
# 输出 kibo-tool\dist\kibo-tool\kibo-tool.exe + RELEASE-MANIFEST.txt
```

**不要**默认加 `-SkipChecks`：构建前会用 `fixtures\state` 校验契约，
通过才继续。确实要跳过时，`RELEASE-MANIFEST.txt` 里会留 `checks = skipped`，
审查方一眼能看出来。

底层等价命令：

```powershell
py -m PyInstaller --noconfirm --clean --onedir --noconsole `
  --name kibo-tool --collect-all tkinter `
  --distpath kibo-tool\dist `
  --workpath kibo-tool\build-tools\work `
  --specpath kibo-tool\build-tools\spec `
  kibo-tool\kibo_ui.py
```

### 地图服务（`kibo-server.exe`）

```powershell
powershell -ExecutionPolicy Bypass -File tools\build-server.ps1
# 输出 dist\server\kibo-server.exe + RELEASE-MANIFEST-server.txt
# 自动冒烟：/api/health 200、/api/state?file=heartbeat.txt 200 且含 #ts=、越界路径被拒
```

控制台程序（PE subsystem = 3），不要加 `--noconsole`。

> 1.0.2 的教训：源码加了 heartbeat 白名单，但发行包里还是 1.0.1 的旧二进制，
> 地图因此一直判「数据过期」。Server 必须有独立构建清单，不能靠"记得重打"。
>
> 1.0.2（本轮）起冒烟测试把 `KIBO_STATE` 固定指向 `fixtures\state`，
> 不再依赖构建机上是否装了 AzurLua——否则「换台机器构建」就会假失败。

### Lua 模组

`kibo.hudrange-0.5.29\` 三个文件直接复制进 AzurLua 的 `mods\kibo.hudrange\`，无需编译。

---

## 三、依赖

- Python **3.14** + PyInstaller（实测 6.20.0）
- 第三方库：**无**
  - `map_server.py` / `webcore.py`：仅标准库
  - `kibo_ui.py` / `kibo_tool.py`：仅标准库 + `tkinter`
- `map.html`：纯静态 HTML/CSS/JS，无外部 CDN

---

## 四、发行产物校验和

构建脚本会自动写入 `RELEASE-MANIFEST.txt` / `RELEASE-MANIFEST-server.txt`
（version / buildId / builtAt / script / checks / 每个产物的 bytes + SHA256）。
本包内各源文件的 SHA256 见 `SHA256SUMS.txt`，由打包脚本生成并自校验。

---

## 五、审查建议起点

1. **`tools\webcore.py` + `tools\map_server.py`** — 唯一对外提供网络端口的组件。
   - 只监听 `127.0.0.1`
   - 本地请求防护：Host / Origin 校验；`/api/state` 走契约白名单；底图路径做目录边界检查
   - **只读接口**：`/api/health`、`/api/maps`、`/api/state`、`/api/eggs`、`/api/known`、`/api/mapimage`
   - 静态文件只从 `docs\` 下取，禁止隐藏文件与目录穿越
   - 不写任何文件，不发出站请求
   - **没有内部管理接口**：看板 / 缺陷库 / 知识库那一套代码在 `tools\board_server.py`，
     它继承 `map_server` 的处理器但只存在于工作区，不会打进 `kibo-server.exe`。

2. **`kibo-tool\kibo_ui.py` + `kibo_tool.py`** — 桌面 GUI。
   - 只读 `state/kibo.hudrange/` 下的 txt/json（含 `heartbeat.txt` 判活）
   - 只写 `known.json`、`eggs.json`、`kibo.hudrange.ini`，以及用户点「路径」时更新
     同目录的 `server-config.json`（只写 `state_dir` 一个键）
   - **不写死任何安装路径**：`kibo_tool.resolve_paths()` 只读环境变量 / 配置文件 / 文件系统探测，
     探测逻辑与 `webcore._load_state_dir()` 同一套规则（`tools\selftest.py` 会比对两边结论）
   - 无网络访问

3. **`kibo.hudrange-0.5.29\main.lua`** — 游戏内模组。
   - 通过 AzurLua 的 IL2CPP 反射读取 `m_MainScreenTipsTargets`、`m_AllWorldMapUnits` 等
   - 会临时修改 HUD/扫描/AOI 距离；`on_stop` 用记录的原值还原，
     且还原前会比对「是否仍是我们写入的值」，被其他 Mod 改过就跳过覆盖
   - 无网络访问

4. **`docs\map.html`** — 静态前端，只 `fetch` 本机 `127.0.0.1` 的 `/api/*`

---

## 六、本包未包含

- 游戏底图（`docs/mapdata/images/*.jpg`，版权归游戏方）
- `state/` 运行时数据（`known.json` / `eggs.json` / 各 `*.txt`）；
  `fixtures/` 里的样本已脱敏（账号固定为 `1000000001`，会话/时间戳固定）
- PyInstaller 产物（`gui\_internal`、`kibo-tool\dist`）
- 与本工具无关的同工作区其他项目
- **内部管理内容**：项目看板数据（`board.json`）、缺陷库（`bugs.json`）、
  知识库（`docs\kb\`）、看板生成脚本（`board.py`）、看板启动脚本（`start-board*.cmd`）

需要完整可运行的发行包请用 `kibo-1.0.2.zip`。
