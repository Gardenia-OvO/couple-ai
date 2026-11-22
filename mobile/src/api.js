// 跟后端说话的所有代码。
//
// 默认走**同源**（空字符串）：页面在 5173，接口请求也打到 5173 的 /api，
// 由 Vite 的 proxy 转给 8000。这样：
//   · 浏览器不跨源，CORS 用不上（后端还留着，给直连场景）
//   · 想把服务暴露出去（隧道 / 反向代理）只需要暴露 5173 一个端口
//   · 手机、电脑共用一份代码，里面没有任何写死的主机名
//
// 打包成 App（Capacitor）时页面不走 Vite，用 VITE_API_BASE 指到后端：
//   VITE_API_BASE=https://api.example.com pnpm build

import { createSSEParser } from "./sse.js";

const STORAGE_KEY = "apiBase";

/** 后端地址优先级：手填的（存本地） > 打包时的环境变量 > 同源 */
export function getApiBase() {
  return localStorage.getItem(STORAGE_KEY) || import.meta.env.VITE_API_BASE || "";
}

export function setApiBase(value) {
  const trimmed = String(value || "").trim().replace(/\/+$/, "");
  if (trimmed) localStorage.setItem(STORAGE_KEY, trimmed);
  else localStorage.removeItem(STORAGE_KEY);
}

function token() {
  return localStorage.getItem("token") || "";
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (auth && token()) headers.Authorization = `Bearer ${token()}`;

  const response = await fetch(getApiBase() + path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    // 把状态码和业务错误码挂到 Error 上：**不要靠匹配报错文字来判断**
    // （后端的 detail 是中文提示，而 error 是英文码，两种都可能出现）
    const failure = new Error(data?.detail || data?.error || `HTTP ${response.status}`);
    failure.status = response.status;
    failure.code = data?.error;
    throw failure;
  }
  return data;
}

export const api = {
  /** 注册；用户名已存在（409）视为成功——同一个账号第二次进来不该报错 */
  async register(username, password) {
    try {
      await request("/api/auth/register", {
        method: "POST",
        body: { username, password },
        auth: false,
      });
    } catch (failure) {
      // 按状态码判断，不按文案：这一行以前写的是 message.includes("AlreadyExist")，
      // 而后端返回的 message 是中文 detail，于是「第二次登录」直接被当成错误吞掉。
      if (failure.status !== 409) throw failure;
    }
  },

  async login(username, password) {
    const data = await request("/api/auth/login", {
      method: "POST",
      body: { username, password },
      auth: false,
    });
    localStorage.setItem("token", data.token);
    return data.token;
  },

  mySpaces() {
    return request("/api/spaces");
  },

  createSpace(spacename) {
    return request("/api/spaces", { method: "POST", body: { spacename } });
  },

  /** 凭邀请码加入。已经在这个空间里时后端返回 200，不报错（幂等） */
  joinSpace(inviteCode) {
    return request("/api/spaces/join", {
      method: "POST",
      body: { invite_code: inviteCode },
    });
  },

  /** 这个空间里的会话，按最近更新排（第一个就是「接着聊」的那个） */
  conversations(spaceId) {
    return request(`/api/spaces/${spaceId}/conversations`);
  },

  /** 一页消息。后端最多给 100 条，按 id 升序（老 → 新） */
  messages(conversationId, limit = 50) {
    return request(`/api/conversations/${conversationId}/messages?limit=${limit}`);
  },
};

/**
 * 发一条消息，边收边回调。
 *
 * 回调对应后端发的五种帧：
 *   onDelta  → {"delta": "..."}   正文，往里拼
 *   onTool   → {"tool": "today"}  要去查东西了，可以显示状态
 *   onPing   → : ping             心跳，证明连接没死
 *   onDone   → {"done": true}     整轮成功且已落库
 *   onError  → {"error": "..."}   中途失败，已拼的半句要丢掉
 */
export async function streamChat(spaceId, content, handlers) {
  const response = await fetch(`${getApiBase()}/api/spaces/${spaceId}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token()}`,
    },
    body: JSON.stringify({ content }),
  });

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}：${await response.text()}`);
  }
  if (!response.body) {
    // Safari 16.4 之前没有 ReadableStream，只能一次给完，流式会退化成「等」
    throw new Error("这个浏览器不支持流式读取（需要 Chrome 105+ / Safari 16.4+）");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const push = createSSEParser();

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      for (const event of push(decoder.decode(value, { stream: true }))) {
        if (event.type === "ping") {
          handlers.onPing?.();
          continue;
        }
        if (event.type === "broken") {
          console.warn("收到一帧解析不了的内容：", event.raw);
          continue;
        }

        const { delta, tool, done: finished, error } = event.payload;
        if (error) throw new Error(error);
        if (tool) handlers.onTool?.(tool);
        if (delta) handlers.onDelta?.(delta);
        if (finished) {
          handlers.onDone?.();
          return;
        }
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}
