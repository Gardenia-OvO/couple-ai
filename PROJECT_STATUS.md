# CoupleAI 开发交接

2026-12-14 · 开发分支 `dev`。Mac 负责开发，Windows 负责 Android 打包签名和后端运行。

**下一步** 在 Windows 更新源码并使用原签名执行 `scripts/build-android.ps1`，验证覆盖安装、资料页预填与保存、聊天市区查询。12 月 13 日用户已确认 Android 真机附近搜索通过，未绑定具体 APK。

## 城市与区县定位

- 仅提交源码。保留包名 `ai.couple.app` 和版本 1.3.0（4）。后端 439 项通过，6 项 MySQL 跳过，移动端 108 项通过。新版待 Windows 打包和真机验证。
- 已接通 `POST /api/auth/me/location` 和聊天工具 `current_area`。用公开地标坐标和临时账号实测百度逆地理编码返回正确市区，预览未改动资料。
- 资料页默认开启。使用旧后端时可设 `VITE_AREA_LOOKUP=false` 构建。服务端需配置有逆地理编码权限的 `BAIDU_MAP_AK`。

## 已合入

- 日期提醒、GPS 诊断和 Windows 启动支持已进入 dev。保留大致定位和百度周边搜索半径限制。权限变化及退出登录时隔离定位缓存。

## 待验证

- 分别测试仅授权大致位置、拒绝授权、撤销权限及退出后重新登录，确认不会复用失效位置。
- 回归时核对指定半径搜索、资料城市回退和导航跳转。
- 旧包 CoupleAI-GPS-Debug.apk 的源提交及校验值尚未核对，不能据此判断当前版本表现。

## 换机接续

先执行 `git status -sb`。当前已在 dev、工作区干净且确认 origin 指向本仓库时，可执行 `git pull --ff-only origin dev`。若分支已分叉，先核对双方提交。未推送的改动只存在于原设备。

[Windows 启动](docs/Windows本机启动.md) · [Android 构建和验收](docs/android-build-history.md) · [工作日志](工作日志/README.md)
