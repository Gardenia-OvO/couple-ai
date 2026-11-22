// 端到端冒烟：走真实的 HTTP + 真实的模型 + 前端同一个 SSE 解析器。
//
// 它做的事和手机上那个页面完全一样（只有 UI 没有），所以它红了，
// 页面上也一定是红的；它绿了，页面大概率也绿。
//
// 前提：后端和前端都已经在跑
//   .venv/bin/uvicorn app.main:app --host 0.0.0.0
//   cd mobile && pnpm dev
//
// 跑法：
//   node mobile/scripts/smoke.mjs            # 默认打 localhost:8000
//   API=http://192.168.31.11:8000 node mobile/scripts/smoke.mjs   # 打局域网地址（更接近手机）

import { createSSEParser } from "../src/sse.js";

const API = process.env.API || "http://127.0.0.1:8000";
const ORIGIN = process.env.ORIGIN || "http://localhost:5173"; // 假装自己是前端
const QUESTION = process.env.QUESTION || "今天几号？我们从 2026-10-15 在一起，到今天多少天了？";

const user = `smoke_${Date.now()}`;
const password = "smoke2026";

const json = { "Content-Type": "application/json" };

async function call(path, { method = "GET", body, token } = {}) {
  const response = await fetch(API + path, {
    method,
    headers: { ...json, Origin: ORIGIN, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${path} → HTTP ${response.status}: ${text}`);
  return { data: text ? JSON.parse(text) : null, headers: response.headers };
}

const log = (...args) => console.log(...args);

// ① 注册 + 登录
await call("/api/auth/register", { method: "POST", body: { username: user, password } });
const { data: session } = await call("/api/auth/login", { method: "POST", body: { username: user, password } });
log(`登录成功，token 长度 ${session.token.length}`);

// ② 空间
const { data: spaces } = await call("/api/spaces", { token: session.token });
const spaceId = spaces.length
  ? spaces[0].id
  : (await call("/api/spaces", { method: "POST", body: { spacename: "冒烟空间" }, token: session.token })).data.id;
log(`空间 ${spaceId}`);

// ③ 流式对话
log(`\n问：${QUESTION}\n`);
const started = performance.now();
const response = await fetch(`${API}/api/spaces/${spaceId}/chat/stream`, {
  method: "POST",
  headers: { ...json, Origin: ORIGIN, Authorization: `Bearer ${session.token}` },
  body: JSON.stringify({ content: QUESTION }),
});

log(`HTTP ${response.status} | content-type: ${response.headers.get("content-type")}`);
log(`CORS 放行：${response.headers.get("access-control-allow-origin") || "（没有！浏览器会拦）"}`);

const push = createSSEParser();
const reader = response.body.getReader();
const decoder = new TextDecoder();

let text = "";
let firstDeltaAt = null;
let toolCount = 0;
let pingCount = 0;
let done = false;

while (true) {
  const { done: finished, value } = await reader.read();
  if (finished) break;
  for (const event of push(decoder.decode(value, { stream: true }))) {
    if (event.type === "ping") { pingCount += 1; continue; }
    const { delta, tool, done: ok, error } = event.payload || {};
    if (error) throw new Error(`error 帧：${error}`);
    if (tool) { toolCount += 1; log(`  [tool] ${tool}`); }
    if (delta) {
      if (firstDeltaAt === null) firstDeltaAt = performance.now() - started;
      text += delta;
    }
    if (ok) done = true;
  }
}

const total = performance.now() - started;
log(`\n答：${text.slice(0, 80)}${text.length > 80 ? "…" : ""}`);
log(`\n统计：${text.length} 字 | tool ${toolCount} 次 | ping ${pingCount} 次 | done ${done}`);
log(`首片 ${(firstDeltaAt / 1000).toFixed(2)}s / 总耗时 ${(total / 1000).toFixed(2)}s`);
log(firstDeltaAt !== null && total - firstDeltaAt > 50
  ? "→ 首片明显早于结束：是边生成边给 ✅"
  : "→ 首片≈结束：这一段没观察到分流 ⚠");
if (!done) throw new Error("没收到 done 帧");
