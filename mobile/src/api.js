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
  // `import.meta.env` 是 Vite 注入的，用 node --test 直接跑这个文件时并不存在，
  // 所以要可选链——少了它，单测连「发请求」那一步都走不到。
  return localStorage.getItem(STORAGE_KEY) || import.meta.env?.VITE_API_BASE || "";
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
  /** 注册。用户名已存在时后端回 409「该用户名已被使用」，密码不合规时回 400 */
  async register(username, password) {
    await request("/api/auth/register", {
      method: "POST",
      body: { username, password },
      auth: false,
    });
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

  /**
   * 「我是谁」。前端靠它把消息分成「我说的」和「Ta 说的」。
   *
   * 为什么不在登录时顺便存下来：token 24 小时后才过期，但用户可能换账号、
   * 换空间；每次进页面问一次后端，永远不会和 token 里的身份对不上。
   */
  me() {
    return request("/api/auth/me");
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

  /** 花名册：把消息里的 user_id 翻成 username 用的 */
  members(spaceId) {
    return request(`/api/spaces/${spaceId}/members`);
  },

  /** 这个空间里的会话，按最近更新排（第一个就是「接着聊」的那个） */
  conversations(spaceId) {
    return request(`/api/spaces/${spaceId}/conversations`);
  },

  /** 新开一个会话。标题留空，第一句话会补上 */
  createConversation(spaceId, title = "") {
    return request(`/api/spaces/${spaceId}/conversations`, {
      method: "POST",
      body: { title },
    });
  },

  /**
   * 一页消息。后端最多给 100 条，按 id 升序（老 → 新）。
   *
   * `offset` 是「从第几条开始」，配合 `has_more` 就能往上翻历史：
   * 已经显示了 50 条，再要 offset=50 的一页，就是更早的那 50 条。
   */
  messages(conversationId, limit = 50, offset = 0) {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return request(`/api/conversations/${conversationId}/messages?${query}`);
  },

  // ── 长期记忆：看、记、删 ──────────────────────────────────
  //
  // 记忆是**空间级**的：小红记下的忌口，小明问晚饭时也该用上。
  // 所以路径里是 space_id，不是 user_id。

  memories(spaceId) {
    return request(`/api/spaces/${spaceId}/memories`);
  },

  addMemory(spaceId, content, category = "其他") {
    return request(`/api/spaces/${spaceId}/memories`, {
      method: "POST",
      body: { content, category },
    });
  },

  /**
   * 删一条。**只有记录者能删**——后端对「同空间但不是你记的」也回 403，
   * 前端这边的按钮只是提前把这条规则显示出来，不是权限本身。
   */
  deleteMemory(memoryId) {
    return request(`/api/memories/${memoryId}`, { method: "DELETE" });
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
 *
 * `conversationId` 传了就是「写进这个会话」，不传是「写进最近那个」。
 * 前端有会话列表之后必须传：否则用户切到旧会话、发出的新消息会被后端
 * 「最近活跃」的规则带进另一个会话。
 */
export async function streamChat(spaceId, content, handlers, conversationId = null) {
  const body = { content };
  if (conversationId != null) body.conversation_id = conversationId;

  const response = await fetch(`${getApiBase()}/api/spaces/${spaceId}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token()}`,
    },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    // 后端在开流之前拒绝的（404 会话不存在 / 403 不是成员）是普通 JSON，
    // 这里要把它解出来给界面看，而不是显示一整段 {"error":...}
    const text = await response.text();
    let detail = text;
    try {
      const data = JSON.parse(text);
      detail = data?.detail || data?.error || text;
    } catch {
      // 不是 JSON 就原样给出去
    }
    const failure = new Error(detail || `HTTP ${response.status}`);
    failure.status = response.status;
    throw failure;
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
