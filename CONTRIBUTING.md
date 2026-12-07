# 贡献指南

感谢你愿意一起把 AzurLua-KIBO 做得更可靠。这个项目很小，但**数据安全**的优先级最高：
宁可少删一条，也不能误删用户当天还没清理的目标。

## 先读这三份

1. [`README.md`](README.md) —— 组件、构建、边界
2. [`docs/CONTRACT.md`](docs/CONTRACT.md) —— 状态文件契约（改数据格式前必读）
3. [`使用说明.md`](使用说明.md) —— 用户视角的行为与错误码

## 环境

- Windows 10/11
- Python 3.12+（开发机实测 3.14）
- PowerShell 5.1（构建脚本使用）
- Lua 5.4（只有改 mod 时需要，运行在 AzurLua 沙箱里）

无第三方 Python 依赖；GUI 只用标准库 + `tkinter`。

## 本地检查（提交前必须全绿）

```powershell
python tools/selftest.py
python tools/check_state.py --state fixtures/state --quiet
python -m py_compile kibo-tool/kibo_ui.py kibo-tool/kibo_tool.py tools/webcore.py tools/map_server.py
```

CI 在 `windows-latest` 上跑同一套命令。

## 改动的红线

- **不要提交游戏资源**：底图、模型、音频、解包产物一律不进仓库。
- **不要提交真实用户数据**：`fixtures/` 必须是脱敏样本（账号固定 `1000000001`、时间戳固定）。
  新增 fixture 前先想一遍：这份数据会不会暴露别人的账号、坐标或会话。
- **不要提交内部项目管理内容**：任务看板、缺陷库、知识库、发布流水线脚本不属于本仓库。
- **不要提交构建产物**：`dist/`、`*.exe`、`*.zip` 都由发布流程生成。
- **不要写死本机路径**：新增路径逻辑优先走环境变量 / 配置文件 / 自动探测
  （参考 `kibo_tool.resolve_paths()` 与 `webcore._load_state_dir()`）。
- **契约变更必须同步**：改状态文件格式 → 同一个 PR 内更新 `docs/CONTRACT.md` 与
  `tools/check_state.py` 的 `CONTRACT_VERSION`；`selftest` 会校验三处一致。

## 提交与 PR

- 分支：`main` 保护，改动走 PR；
- 提交信息用一句话说清「改了什么 + 为什么」；
- PR 描述里写：动机、行为变化、验证方式（跑了哪些测试、是否实机验证）；
- 涉及删除/失效判定的改动，请附上「什么情况下**不**删」的用例；
- 涉及 mod 的改动，请说明是否验证过重载、停用还原、多 Mod 共存。

## 行为准则

- 讨论对事不对人；不发布他人的账号、坐标、日志等隐私信息；
- 不讨论绕过游戏付费/反作弊的具体手法；
- 维护者可以拒绝不符合项目定位（每日奇波/蛋清理）的功能。
