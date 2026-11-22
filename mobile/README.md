# mobile —— 移动端前端（第一版）

目标只有一个：**在手机上问一句，看着回答一个字一个字长出来。**

技术上是 Vue 3 + Vite 的普通单页应用。以后要真正的安装包，用 Capacitor 套壳即可
（同一份代码，不重写）；现在先跑浏览器，因为浏览器里 `fetch` 读流是现成的。

## 怎么跑

两个终端，缺一不可。

**终端 1：后端**

```bash
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --reload
```

`--host 0.0.0.0` 不能省：默认只监听 `127.0.0.1`，手机连上来会「连接被拒绝」。

**终端 2：前端**

```bash
cd mobile
pnpm install     # 第一次
pnpm dev
```

启动后 Vite 会打印两个地址：

```text
➜  Local:   http://localhost:5173/
➜  Network: http://192.168.x.x:5173/     ← 手机用这个
```

**手机**：和电脑连同一个 WiFi，浏览器打开 Network 那个地址。

## 两个人一起用

“两个人看到同一段对话”靠的是**同一个空间**，不是同一个账号：

1. 你先登录，点「创建空间」，页头会出现 8 位邀请码（点一下复制）
2. 把邀请码发给对方
3. 对方登录后不会自动建空间，看到的是「创建 / 加入」两栏 —— 填邀请码加入
4. 之后你们在**同一个空间、同一个会话**里，消息互通

网络上有两种情况：

| 情况 | 做法 |
| :--- | :--- |
| 在同一个 WiFi（家里） | 直接开 `http://<电脑局域网 IP>:5173` |
| 不在同一个网络 | 需要一条隧道（如 `cloudflared tunnel --url http://localhost:5173`），把 5173 暴露成 https 地址；因为接口走同源代理，**只暴露这一个端口就够** |

## 代码地图

| 文件 | 为什么存在 |
| :--- | :--- |
| `src/sse.js` | 手写的 SSE 解析器。**不能用 `EventSource`**：它只支持 GET，而 `/chat/stream` 是 POST。难点是分片——网络给的字节块和帧边界无关，一帧可能被切成两半 |
| `src/markdown.js` | 模型用 Markdown 说话（`**加粗**`、列表），不渲染屏幕上就是一堆星号。marked 不带消毒，所以额外洗掉 `<script>`、事件属性、`javascript:` 链接 |
| `src/api.js` | 走**同源**请求（`/api/...`），由下面的 Vite 代理转给后端；打包时用 `VITE_API_BASE` 改指向 |
| `src/App.vue` | 一页两态：没登录显示登录框，登录后是**气泡列表 + 底部输入框**。流式的本质就一句 `当前气泡.content += text`；每轮结束后重新拉一次历史，以后端为准 |
| `vite.config.js` | `host: "0.0.0.0"` 让手机能连；`strictPort` 保证端口不会被悄悄换掉；`proxy` 把 `/api` 转给 8000 —— **前端和接口同源**，这样暴露 5173 一个端口就够了（隧道、反代都省事） |

## 验证（不用打开浏览器）

```bash
node --test test/*.test.mjs       # 15 条：SSE 分片 / 心跳 / 坏帧 + Markdown 渲染与消毒
node scripts/smoke.mjs            # 端到端：真登录 + 真模型 + 真流式
API=http://192.168.31.11:8000 node scripts/smoke.mjs   # 换成局域网地址
```

`smoke.mjs` 走的是和页面完全相同的代码路径（同一个解析器、同样的请求头），
它绿了页面基本也绿了；它红了界面上也一定是红的。

## 现在还没做的

| 缺 | 影响 | 什么时候补 |
| :--- | :--- | :--- |
| **消息不记录发送者** | `messages` 表只有 role，没有 user_id —— 两个人共享空间时，对方说的话也显示成「我发的」 | 这是数据模型改动，下一步做 |
| 会话列表 / 多空间切换 | 固定用「第一个空间 + 最近一个会话」 | 跟空间、记忆页一起做 |
| 记忆管理页 | 现在只能通过接口看/记/删记忆 | 第四、五个页面 |
| 倒着翻历史 | 一次只取最近 50 条，更早的看不到（后端支持 `offset`） | 有空再做 |
| refresh token | 后端 token 24 小时过期，过期就得重新登录 | 要在外网长期用之前 |
| HTTPS | 局域网 `http://` 下 Chrome 不给真正的 PWA 安装（Service Worker 被禁） | 要真安装包时用 Capacitor，WebView 里是 localhost，不受此限 |

token 目前存在 `localStorage`，这对「自己和对象用」够用；如果以后放开给陌生人用，
要换成 httpOnly cookie 或加 CSP。

## 打包成 Android 安装包（APK）

前提（一次性）：JDK 21 + Android SDK。

```bash
# 1. 打包网页产物，并把后端地址写进去（打包后没有 Vite 代理，必须给绝对地址）
VITE_API_BASE=http://<电脑局域网 IP>:8000 pnpm build

# 2. 同步到 Android 工程
npx cap sync android

# 3. 出 debug 包（debug 包自带签名，可以直接装）
cd android && ./gradlew assembleDebug
# → android/app/build/outputs/apk/debug/app-debug.apk
```

装到手机上：把这个 `app-debug.apk` 传过去，点开允许「未知来源」安装即可。

**几个容易踩的坑**：

| 坑 | 现象 | 处理 |
| :--- | :--- | :--- |
| 页面在 `https://localhost`，接口是 `http://` | 请求被「混合内容」拦掉，App 里一片空白 | `capacitor.config.json` 里把 `server.androidScheme` 设成 `http`（本项目已设） |
| Android 9+ 默认禁明文 http | 接口连不上 | `AndroidManifest.xml` 里 `android:usesCleartextTraffic="true"`（本项目已加） |
| CORS 只放行了 `http://` | App 里请求全被拦，后端日志干净 | 后端正则已扩到 `https://localhost` 和 `capacitor://localhost` |
| 换了 WiFi，局域网 IP 变了 | 装好的包突然连不上 | App 登录页有「服务器：…（点一下改）」，改完刷新，不用重新打包 |

> 这几条不是「理论上可能」——每一条都会表现成「装上了但打不开/一直转圈」，而日志里什么都看不到。

## 在 PyCharm 里一键跑（不用每次传手机）

模拟器是**独立进程**，PyCharm 只是「替你按按钮」。项目里已经配好三个运行配置
（右上角绿色三角左边的下拉框）：

| 运行配置 | 做什么 |
| :--- | :--- |
| 一键跑起来（后端+模拟器+装包） | 后端没跑就起、模拟器没开就开、然后打包安装并启动 App |
| 启动安卓模拟器 | 只开模拟器（首次 1–2 分钟，之后有快照） |
| 打包并装到模拟器 | 只做「打包 → 覆盖安装 → 启动」（改完代码点这个，20–40 秒） |

配置存在 `.idea/runConfigurations/*.xml`，用的是 PyCharm 的 **Shell Script** 类型
（需要 Professional 版）。Community 版没有这个类型，用下面任意一种替代：

- 底部 Terminal：`./dev.sh`
- Preferences → Tools → External Tools 新建一条，Program 填 `/bin/bash`，
  Arguments 填 `$ProjectFileDir$/dev.sh`

几个容易踩的点：

- 模拟器窗口是独立的应用窗口，**最小化 PyCharm 不会带走它**；关掉 PyCharm 它也不会停。
- 想停模拟器：关它的窗口，或 `adb emu kill`。
- PyCharm 不像 Android Studio 那样有 Device Manager，**没法把模拟器嵌进 IDE 面板里**。
- 脚本里的 `adb` / `gradle` / `java` 全用绝对路径，所以不依赖 PyCharm 的 PATH 配置。

## 真机 + 电脑键盘（推荐日常用这个）

模拟器有虚拟化的坑（M1 上 Vulkan 渲染会崩），日常迭代更推荐**真机 + scrcpy 投屏**：
手机上跑真系统，电脑上看到手机画面、用电脑的键盘鼠标操作。

### 一次性准备

1. 手机：设置 → 关于手机 → 连点「版本号」7 次 → 打开开发者选项
2. 手机：开发者选项 → 打开「USB 调试」
3. 数据线连电脑，手机上弹「允许 USB 调试吗」→ 允许
4. 电脑装 scrcpy：`brew install scrcpy`（已装）

### 每次迭代

```bash
# 一个终端：投屏（手机画面出现在电脑窗口）
./mobile/scripts/mirror-phone.sh

# 改完代码：打包 → 覆盖安装 → 启动（会挑真机，并自动用它 DHCP 到的后端地址）
TARGET=phone ./mobile/scripts/dev-android.sh
```

两个脚本的分工：

| 脚本 | 作用 |
| :--- | :--- |
| `mirror-phone.sh` | 把手机屏幕投到电脑；键盘鼠标直接操作手机 |
| `dev-android.sh` | 打包 + `adb install -r` + 启动；`TARGET=phone/emulator/auto` 选设备 |

**真机上后端地址是电脑的局域网 IP**（脚本自动取 `ipconfig getifaddr en0`），所以手机要和电脑在同一个 WiFi。
App 登录页底部那行「服务器」也可以手改——换 WiFi 后 IP 变了，改那里即可，不用重新打包。

### 中文字怎么输入

- 英文/数字：直接敲电脑键盘
- 中文：**在电脑上复制 → 点投屏窗口 → `Ctrl+V`**（scrcpy 会把剪贴板内容粘贴进手机输入框）
- 手机自己的输入法也能用，用鼠标点投屏窗口里的软键盘即可
