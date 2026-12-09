# iOS 打包与安装

> 目标：把自己的 iPhone 装上这个 App、日常能用。不上架商店。
> 结论先放这儿：**工程、编译、模拟器、签名身份都已就绪；只差一台 iPhone 插上来。**

---

## 一、现在有什么

| 项 | 状态 |
| :--- | :--- |
| `mobile/ios` 工程 | ✅ 已生成（Capacitor 8，**SPM**，不需要 CocoaPods） |
| Bundle ID / 显示名 | `com.hzaychik.coupleai` / Couple AI |
| 明文 HTTP | ✅ `Info.plist` 里 `NSAllowsArbitraryLoads`（等价 Android 的 `usesCleartextTraffic`） |
| 本地网络权限 | ✅ `NSLocalNetworkUsageDescription` 已写 |
| 相册 / 相机权限 | ✅ 头像要用（`<input type="file">` 走 WKWebView） |
| 定位权限 | ✅ `NSLocationWhenInUseUsageDescription`。只在问附近去哪时要；拒绝后用资料里的城市 |
| 屏幕方向 | ✅ iPhone 锁竖屏（聊天布局横过来高度不够） |
| 中文语言声明 | ✅ `CFBundleLocalizations = zh-Hans`；字体栈也点名了中文字体（见 5.5） |
| Web 容器 schema | ✅ `iosScheme: http`（和 Android 同理，避免混合内容） |
| 编译 | ✅ 2026-11-23，Xcode 26.3（17C529）+ iOS SDK 26.2，`BUILD SUCCEEDED` |
| 模拟器运行 | ✅ iPhone 17，登录页/聊天页中文正常 |
| 签名身份 | ✅ `Apple Development: h_zaychik@163.com (WFCNP5M56G)`，Team `CXV435QY7Z`（免费账号，含个人 Team） |
| 真机安装 | ❌ **没装过**：签名链只差「账号团队里没有设备」这一环 |

工程结构（提交进仓库的部分）：

```text
mobile/ios/
├── App/App.xcodeproj/          # 用 Xcode 打开这个（带共享 scheme）
├── App/App/Info.plist          # 上面那些权限与方向
├── App/App/AppDelegate.swift   # Capacitor 的壳，不用改
├── App/App/Assets.xcassets/    # 图标与启动图
├── App/CapApp-SPM/Package.swift  # 依赖 capacitor-swift-pm 8.6.2（CLI 生成，别手改）
└── App/App/public/             # 网页产物，`cap sync` 生成，**不入库**
```

---

## 二、装 Xcode（本机已装好，换机器才需要）

> **Xcode 26 起，iOS SDK 不再随 Xcode 打包**，要在 Xcode → Settings → Components 里
> 单独装「iOS 26.x」平台（下载约 8–10GB）。没装的话，连真机编译都会报
> `iOS 26.2 is not installed`——不是只有模拟器受影响。
>
> 这一步下载走 Apple 的 `gdmf.apple.com`（MobileAsset 服务）。如果代理把它拦了，
> 症状是 `Failed fetching catalog for assetType (com.apple.MobileAsset.iOSSimulatorRuntime)`，
> 处理办法：在代理里把 `*.apple.com` 放直连/换个节点，或换网络重试。

```bash
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
sudo xcodebuild -license accept
xcodebuild -version          # 本机：Xcode 26.3 / Build version 17C529
xcodebuild -showsdks | grep -i ios   # 应有 iphoneos26.2 / iphonesimulator26.2
xcrun simctl list devices available | head   # 能列出模拟器就说明装对了
```

磁盘先确认还有 15GB 以上（Xcode 本体 + 平台包）。装之前 `df -h /` 看一眼。

---

## 三、把网页产物同步进工程

每次改完前端都要做这一步，否则 App 里还是上一版页面：

```bash
cd mobile
pnpm build && npx cap sync ios
```

**后端地址不用在打包时写死**：App 登录页底部有一行「服务器」，点开就能改成 `http://<电脑局域网 IP>:8000`。换 WiFi 后改这里即可，不用重新打包。

要固定写死也行（比如做演示机）：

```bash
VITE_API_BASE=http://192.168.31.11:8000 pnpm build && npx cap sync ios
```

> 注意：本机当前局域网地址不是固定的，打包前用 `ipconfig getifaddr en0` 看一眼。

---

## 四、装到自己的 iPhone（免费 Apple ID，7 天有效）

前置只剩一件：**把 iPhone 连到 Mac，让 Xcode 把它登记进免费 Team。**

1. 打开 `mobile/ios/App/App.xcodeproj`
2. 左侧选 **App** target → **Signing & Capabilities**
   - Team 已填 `CXV435QY7Z`、Bundle ID 已改成 `com.hzaychik.coupleai`，不用再改
   - 手机首次连上后，Xcode 会自动生成描述文件（`~/Library/MobileDevice/Provisioning Profiles`）
3. iPhone 用数据线连 Mac，在 Xcode 顶部设备下拉里选中它
4. 点 ▶️。首次安装后手机会弹「不受信任的开发者」：
   **设置 → 通用 → VPN与设备管理 → 信任**
5. 第一次打开 App 会弹「本地网络」权限，**必须允许**。拒绝之后表现是「一直转圈」，而且不会再弹第二次（要去 设置 → 隐私 → 本地网络 里手动开）
6. 登录页底部填后端地址（`http://<Mac 的局域网 IP>:8000`），后端必须带 `--host 0.0.0.0`

免费账号的限制：签名 **7 天**过期，过期后 App 打不开，重新在 Xcode 里 Run 一次即可；同时最多 3 个自签 App。

---

## 四点五、命令行构建（可选，CI 用）

工程里带了一份**共享 scheme**（`ios/App/App.xcodeproj/xcshareddata/xcschemes/App.xcscheme`）
和 `Package.resolved`（钉住 capacitor-swift-pm 8.6.2），所以 `xcodebuild -scheme App` 能直接用：

```bash
cd mobile
pnpm build && npx cap sync ios
xcodebuild -project ios/App/App.xcodeproj -scheme App \
  -configuration Debug -destination 'generic/platform=iOS' \
  -derivedDataPath /tmp/ios-build CODE_SIGNING_ALLOWED=NO build
```

`-derivedDataPath` 不能省：默认的 `~/Library/Developer/Xcode/DerivedData` 在受限环境里
（比如沙箱中的自动化）可能写不进去。

真机（要签名）就把 `-derivedDataPath` 换成工程外的临时目录、去掉
`CODE_SIGNING_ALLOWED=NO`，并加 `-allowProvisioningUpdates`：

```bash
xcodebuild -project ios/App/App.xcodeproj -scheme App \
  -configuration Debug -destination 'generic/platform=iOS' \
  -derivedDataPath /tmp/ios-device -allowProvisioningUpdates build
```

> 这条命令本机**没跑过**（没有设备就没有描述文件）。手机连上后优先用 Xcode 点 ▶️，
> 命令行这条只在需要脚本化时用。

如果 SPM 拉 `capacitor-swift-pm` 时 GitHub 不通，两条绕法（本机验证过）：

```bash
# 1) git 走镜像（只对 git 克隆有效）
cat > /tmp/gitconfig <<'EOF'
[url "https://ghproxy.net/https://github.com/"]
	insteadOf = https://github.com/
EOF
GIT_CONFIG_GLOBAL=/tmp/gitconfig xcodebuild ...

# 2) 二进制 xcframework 不走 git，要手动下好塞进 SwiftPM 缓存：
#    ~/Library/Caches/org.swift.swiftpm/artifacts/<Package.swift 里的 checksum>
```

---

## 五、出一个 `.ipa`（留档 / 给另一台 iPhone 装）

`build-ios/CoupleAI-unsigned.ipa` 是 2026-11-23 用 `CODE_SIGNING_ALLOWED=NO` 编出来的
**未签名包**（里面没有 `_CodeSignature`），只能留档，**装不上任何手机**。

要能装的 `.ipa`，Xcode 里：**Product → Archive → Distribute App → Development → Export**。

命令行等价（在 `mobile/` 下）：

```bash
xcodebuild -project ios/App/App.xcodeproj -scheme App -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath build/App.xcarchive archive

xcodebuild -exportArchive \
  -archivePath build/App.xcarchive \
  -exportOptionsPlist build/ExportOptions.plist \
  -exportPath build/ipa
```

`build/ExportOptions.plist` 至少要写：

```xml
<dict>
  <key>method</key><string>development</string>
  <key>teamID</key><string>CXV435QY7Z</string>
</dict>
```

`.ipa` 不是「双击就能装」的：要么用 Xcode 的 Devices 窗口拖进去，要么用 Apple Configurator 2，而且**签名证书对应的设备 UDID 必须在描述文件里**。给自己用没必要出 `.ipa`，直接 Run 更省事。

---

## 五点五、本机实测记录（2026-11-23）

这台机器上真跑通了「装 Xcode → 编译 → 模拟器运行 → 起签名身份」，过程和结论记在这里，换机器时能省几小时：

| 事项 | 结论 |
| :--- | :--- |
| 工具链 | Xcode 26.3（17C529），`xcode-select` 已指向 `/Applications/Xcode.app/Contents/Developer` |
| SDK | iOS 26.2（`iphoneos26.2` / `iphonesimulator26.2`）；模拟器运行时 26.3，设备列表有 iPhone 17 系列 |
| 编译 | `xcodebuild -scheme App -destination 'platform=iOS Simulator,name=iPhone 17' CODE_SIGNING_ALLOWED=NO` → BUILD SUCCEEDED |
| 跑起来 | `xcrun simctl boot "iPhone 17"` → `simctl install booted <App.app>` → `simctl launch booted com.hzaychik.coupleai` |
| 中文显示 | 曾是整页 `[?]`。根因是字体栈以 `-apple-system` / `system-ui` 打头，WKWebView 选中无中文字形的系统字体且**不回退**。已改成点名 `"PingFang SC"` 等 + `sans-serif` 兜底，并补 `CFBundleLocalizations` |
| 屏幕截图 | `xcrun simctl io booted screenshot shot.png`（可直接看图验收） |
| 平台包 | Xcode 26 不带 iOS SDK，必须 `xcodebuild -downloadPlatform iOS`。失败时报 `Failed fetching catalog…`，通常是 `gdmf.apple.com` 不可达 |
| 依赖拉取 | GitHub 不通时：git 走 `ghproxy.net` 镜像；两个 `.xcframework.zip` 手动下载后按 **checksum** 放进 `~/Library/Caches/org.swift.swiftpm/artifacts/` |
| Bundle ID | `ai.couple.app`（Capacitor 模板默认值）已被注册，Apple 拒绝建 App ID；换成 `com.hzaychik.coupleai` 后注册成功 |
| 签名身份 | Xcode 登录免费 Apple ID 后自动签发 `Apple Development` 证书（Team `CXV435QY7Z`，`isFreeProvisioningTeam = 1`），有效期一年 |
| 真机 | 没插过手机；`xcrun devicectl list devices` 为空，也没有描述文件。签名的最后一环就是这个 |

## 六、首次构建最可能踩的坑

| 现象 | 原因 | 处理 |
| :--- | :--- | :--- |
| `Signing for "App" requires a development team` | 没选 Team | Signing & Capabilities 里选（本机已填好） |
| `The app identifier "ai.couple.app" cannot be registered` | 被别人占了 | 改 Bundle Identifier（本机已改成 `com.hzaychik.coupleai`） |
| App 打开一片白 | `public/` 里没有网页产物 | `pnpm build && npx cap sync ios` |
| 登录一直转圈、请求全失败 | ① 没允许「本地网络」② 后端没 `--host 0.0.0.0` ③ 手机和电脑不在同一 WiFi | 逐条查；② 最常忘 |
| 请求被拦、控制台有 Mixed Content | `iosScheme` 不是 http | 已设 `http`；改过就重新 `cap sync` |
| 7 天后突然打不开 | 免费签名过期 | Xcode 重新 Run |
| Archive 报 `No account for team` | Xcode 没登录 Apple ID | Settings → Accounts |
| SPM 解析失败（第一次打开卡在 Resolving） | 要联网拉 `capacitor-swift-pm` | 挂代理或换网络；包已经钉死 8.6.2 |
| Xcode 登录报「发生未知错误」 | `AKAuthenticationError -7003` / `-7027`：AuthKit 连不上账号服务或拿不到 IDS 证书，**不是密码问题** | 先看日志：`log show --last 5m --predicate 'process == "akd"'`。常见诱因是代理/TUN 还在、APNS 反复断连（2FA 走不通）。关掉 Clash 的「系统代理」和「TUN 模式」**再**退出应用，换稳定网络；`identity.apple.com`、`gsa.apple.com` 必须能解析 |

---

## 七、不想装 Xcode 的两条替代路

| 路 | 代价 |
| :--- | :--- |
| **PWA**：Safari 打开局域网地址 → 分享 → 添加到主屏幕 | 零成本，但没有 Service Worker（http 下不允许），只是个快捷方式；和真正装 App 不是一回事 |
| **云 Mac**：GitHub Actions 的 `macos-14` runner 自带 Xcode | 能真出 `.ipa`，但要把证书和描述文件做成 secrets，配置量比装一个 Xcode 大 |

---

## 八、插上手机之后要做的（清单）

1. 连手机 → Xcode 选设备 → ▶️（自动生成描述文件）
2. 手机上信任开发者 + 允许本地网络
3. 登录页填后端地址，起后端时带 `--host 0.0.0.0`
4. 按 Android 那次的走查表过一遍：登录 → 空间 → 聊天（流式）→ 记忆 → 个人资料 → 空间资料
5. 记下「真机上和模拟器/安卓不一致的地方」，写进工作日志和路线图 6d
