// 跟后端说话的所有代码。
//
// 后端地址**从当前页面地址推出来**：页面在 5173，后端在 8000，主机名相同。
// 这样同一份代码既能在电脑上用（localhost），也能在手机上用（192.168.31.11），
// 不需要改配置、也不会出现「手机上写死了 localhost」这种坑。

import { createSSEParser } from "./sse.js";

const BACKEND_PORT = 8000;

export const API_BASE = `${location.protocol}//${location.hostname}:${BACKEND_PORT}`;

function token() {
  return localStorage.getItem("token") || "";
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (auth && token()) headers.Authorization = `Bearer ${token()}`;

  const response = await fetch(API_BASE + path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    throw new Error(data?.detail || data?.error || `HTTP ${response.status}`);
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
    } catch (error) {
      if (!String(error.message).includes("AlreadyExist")) throw error;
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
  const response = await fetch(`${API_BASE}/api/spaces/${spaceId}/chat/stream`, {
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
