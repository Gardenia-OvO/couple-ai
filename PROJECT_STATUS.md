# CoupleAI 开发交接

2026-12-13 · 开发分支 `dev` · 最近核对的功能提交 `767f9ea`

**下一步建议：用当前 dev 构建 Android 调试包，先完成真机定位验收。** 记录对应源码提交、安装包 SHA-256 和每项实测结果。

## 已合入

- 日期提醒、GPS 诊断和 Windows 启动支持已进入 dev。保留大致定位和百度周边搜索半径限制。权限变化及退出登录时隔离定位缓存。
- 资料页的市区填入默认关闭。先核实目标后端支持 `POST /api/auth/me/location` 且返回 `area`，再启用 `VITE_AREA_LOOKUP=true` 构建。

## 待验证

- 分别测试仅授权大致位置、拒绝授权、撤销权限及退出后重新登录，确认不会复用失效位置。
- 核对指定半径搜索、资料城市回退和导航跳转。现有构建记录未确认当前 dev 的真机结果。
- 旧包 CoupleAI-GPS-Debug.apk 的源提交及校验值尚未核对，不能据此判断当前版本表现。

## 换机接续

先执行 `git status -sb`。当前已在 dev、工作区干净且确认 origin 指向本仓库时，可执行 `git pull --ff-only origin dev`。若分支已分叉，先核对双方提交。未推送的改动只存在于原设备。

[Windows 启动](docs/Windows本机启动.md) · [Android 构建和验收](docs/android-build-history.md) · [工作日志](工作日志/README.md)
