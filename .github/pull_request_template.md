## 改了什么

<!-- 一句话：改了什么 + 为什么 -->

## 行为变化

<!-- 用户能感知到的变化；没有就写「无」 -->

- [ ] 影响 mod（Lua）
- [ ] 影响 GUI（Tkinter）
- [ ] 影响地图服务（HTTP）
- [ ] 影响状态文件契约（`docs/CONTRACT.md` / `check_state.py`）
- [ ] 仅文档 / 构建

## 验证

- [ ] `python tools/selftest.py` 全绿
- [ ] `python tools/check_state.py --state fixtures/state --quiet` 0 错误 0 警告
- [ ] 涉及删除/失效判定：附「什么情况下**不**删」的用例
- [ ] 涉及 mod：说明是否验证重载、停用还原、多 Mod 共存

## 边界自查

- [ ] 没有提交游戏资源（图片/模型/音频）
- [ ] 没有提交真实用户数据（fixtures 已脱敏）
- [ ] 没有提交构建产物（`dist/` / `*.exe` / `*.zip`）
- [ ] 没有新增写死的本机路径
