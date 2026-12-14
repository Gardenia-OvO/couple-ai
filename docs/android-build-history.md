# Android 调试版记录

调试包不提交至公开仓库。这里记录可以核对的构建版本、对应代码和 SHA-256。安装包通过 GitHub Releases 另行交付。

| 日期 | 文件 | 代码 | SHA-256 | 验证 |
| --- | --- | --- | --- | --- |
| 2026-12-12 | `CoupleAI-67bae60-Android测试版.apk` | `67bae60` | `d3d99f12e8844f68fbc8919173a0634e7757c0af88305285925f6a4153696604` | 调试签名与启动入口已核对，未做真机启动验证 |
| 2026-12-13 | `CoupleAI-4875119-Android调试版.apk` | `4875119` | `05ab88cb792512cdb44461f5f1d14af6557590b8d033085a2341396bdbef9fe5` | Java 21 / Android SDK 36 构建；APK v2 签名、启动入口及打包后定位代码已核对，尚未做真机定位验证 |
| 2026-12-14 | [CoupleAI-Android-1.3.0-area.apk](https://github.com/Gardenia-OvO/couple-ai/releases/tag/v1.3.0) | `v1.3.0` | `2f518bdf8e6c3fa6d8dc3e746e0da2b07184af6794c5f857e62c17b979baa905` | 构建号 4，APK v2 签名、启动入口、定位权限和市区查询资源已核对。尚未真机验证 |

`CoupleAI-GPS-Debug.apk` 是单独交付过的定位调试包；其源提交和校验值目前未核对，不将它标为上表任一版本。

## 留档规则

- 每次交付 APK，文件名带上源提交短 SHA，同时记录日期、完整 SHA-256 和验证范围。
- 调试签名不代表正式发版。不要将密钥、临时后端配置或未验证文件放进公开仓库。
- 真机验收至少覆盖：只授予大致位置、拒绝定位、撤销定位权限、按明确半径查周边、按资料城市回退，以及地图候选打开导航。

## 开发版定位联调

登录页的定位测试仅在设备上运行。聊天查询附近地点沿用低功耗定位，允许仅授权大致位置。
2026-12-13 用户确认 Android 真机周边搜索成功，未核对具体 APK。保留上表各构建当时的验证范围。

2026-12-14 市区查询分支默认显示「定位并填入市区」。后端需要支持 `POST /api/auth/me/location` 和百度逆地理编码，旧后端可用 `VITE_AREA_LOOKUP=false` 关闭入口。预览不自动保存。此功能尚未随新包进行真机验证。

在 mobile 下构建网页并执行 `pnpm exec cap sync android` 后，进入 android 执行 `./gradlew assembleDebug -PareaPreview` 生成独立包 `ai.couple.app.area`。本次 Mac 签名不同于 v1.2.0，独立包无需卸载旧版。默认构建仍用 `ai.couple.app`。
