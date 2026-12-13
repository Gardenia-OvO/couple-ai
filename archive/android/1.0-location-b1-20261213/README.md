# Couple AI Android 1.0 · 附近搜索测试版

2026-12-13 · versionCode 1 · ai.couple.app · Android Debug 签名

安装 CoupleAI-Android-location.apk，登录前检查服务器地址。安装包预设局域网 HTTP 后端，仅限可信测试网络和测试账号。提问“附近有什么吃的”时允许定位，手机会把坐标发送到所选后端用于地点检索。无法定位时可在个人资料填写城市或区域。

已通过 16 项定位单元测试及 APK 签名验证，手机实测待完成。与同包名的 1.0 共用版本号，覆盖安装需签名一致。

- APK SHA-256 `926255c97ff4d78a0e7d371d2842dc5f4268d600d3d07ce2e52ee247547dace6`
- 源码基线 `d4df5518ddec58185d47577c3774efcaa332cacc`，Capacitor 同步后按 npm 目录构建。
- [下载安装包](https://github.com/Gardenia-OvO/couple-ai/releases/download/android-1.0-location-b1-20261213/CoupleAI-Android-location.apk)
- [历史归档 1.1-gps 构建 2](https://github.com/Gardenia-OvO/couple-ai/tree/archive/android/1.1-gps-b2/archive/android/1.1-gps-b2) 使用独立应用 ID com.coupleai.gpsdebug，两个应用可并存。
