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

## 代码地图

| 文件 | 为什么存在 |
| :--- | :--- |
| `src/sse.js` | 手写的 SSE 解析器。**不能用 `EventSource`**：它只支持 GET，而 `/chat/stream` 是 POST。难点是分片——网络给的字节块和帧边界无关，一帧可能被切成两半 |
| `src/markdown.js` | 模型用 Markdown 说话（`**加粗**`、列表），不渲染屏幕上就是一堆星号。marked 不带消毒，所以额外洗掉 `<script>`、事件属性、`javascript:` 链接 |
| `src/api.js` | 后端地址**从当前页面地址推**（`location.hostname:8000`），所以电脑上用 localhost、手机用局域网 IP，同一份代码不用改配置；另外封装了「会话列表 / 一页消息」两个查询 |
| `src/App.vue` | 一页两态：没登录显示登录框，登录后是**气泡列表 + 底部输入框**。流式的本质就一句 `当前气泡.content += text`；每轮结束后重新拉一次历史，以后端为准 |
| `vite.config.js` | `host: "0.0.0.0"` 让手机能连；`strictPort` 保证端口不会被悄悄换掉（换了手机上就白屏） |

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
| 会话列表 / 多空间切换 | 固定用「第一个空间 + 最近一个会话」 | 跟空间、记忆页一起做 |
| 记忆管理页 | 现在只能通过接口看/记/删记忆 | 第四、五个页面 |
| 倒着翻历史 | 一次只取最近 50 条，更早的看不到（后端支持 `offset`） | 有空再做 |
| refresh token | 后端 token 24 小时过期，过期就得重新登录 | 要在外网长期用之前 |
| HTTPS | 局域网 `http://` 下 Chrome 不给真正的 PWA 安装（Service Worker 被禁） | 要真安装包时用 Capacitor，WebView 里是 localhost，不受此限 |

token 目前存在 `localStorage`，这对「自己和对象用」够用；如果以后放开给陌生人用，
要换成 httpOnly cookie 或加 CSP。
