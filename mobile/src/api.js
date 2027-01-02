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

function refreshToken() {
  return localStorage.getItem("refreshToken") || "";
}

/** 把一对凭证写进本地。登录和刷新共用，免得两处各写一份、慢慢长歪。 */
function saveSession(data) {
  if (data?.token) localStorage.setItem("token", data.token);
  if (data?.refresh_token) localStorage.setItem("refreshToken", data.refresh_token);
}

/** 本地清干净。服务端那条 refresh token 由 logout() 负责作废。 */
let sessionVersion = 0;
export function clearSession() {
  sessionVersion++;
  localStorage.removeItem("token");
  localStorage.removeItem("refreshToken");
}

function checkSession(version) {
  if (version !== sessionVersion) {
    const failure = Error("登录状态已变化");
    if (!token()) failure.status = 401;
    throw failure;
  }
}

// 仅空间失效触发清理。删别人的记忆等普通权限错误仍留在当前页。
export const accessEvents = new EventTarget();
function checkSpaceAccess(code, spaceId) {
  if (code === "NotSpaceMember" || code === "SpaceNotFound") {
    accessEvents.dispatchEvent(new CustomEvent("space-lost", { detail: spaceId }));
  }
}

/**
 * 用 refresh token 换一对新的。
 *
 * 后端是**轮换**的：换完旧的立刻作废，响应里给一条新的。所以这里必须
 * 用响应覆盖本地存储——漏了这一步，下一次刷新会拿着一条已经死掉的串。
 *
 * 空间校验与聊天可同时遇到 401。同一会话只轮换一次，网络中断保留本地凭证。
 */
let refreshing;
function refreshSession() {
  const version = sessionVersion;
  if (refreshing?.version === version) return refreshing.task;
  const task = rotateSession().finally(() => {
    if (refreshing?.task === task) refreshing = null;
  });
  refreshing = { version, task };
  return task;
}

async function rotateSession() {
  const raw = refreshToken();
  if (!raw) return false;

  try {
    const response = await fetch(`${getApiBase()}/api/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: raw }),
    });
    if (raw !== refreshToken()) return false;
    if (response.status === 401) {
      clearSession();
      accessEvents.dispatchEvent(new Event("session-lost"));
      return false;
    }
    if (!response.ok) return false;
    const data = await response.json();
    if (raw !== refreshToken()) return false;
    saveSession(data);
    return true;
  } catch {
    // 网络问题不清 token：可能只是暂时没网，清掉反而要多登一次
    return false;
  }
}

/**
 * 发请求，401 时自动续一次。
 *
 * `retried` 保证只续一次：刷新本身也可能 401，再续就会变成死循环。
 * 刷新走的是独立的 fetch，不经过 request()——否则它自己 401 时又要续，
 * 而它没有「更上一层」的东西可以续了。
 */
async function request(path, { method = "GET", body, auth = true, retried = false, signal, etag, cache } = {}) {
  const version = sessionVersion;
  const headers = { "Content-Type": "application/json" };
  if (etag) headers["If-Match"] = etag;
  if (auth && token()) headers.Authorization = `Bearer ${token()}`;

  const response = await fetch(getApiBase() + path, {
    method,
    headers,
    signal,
    cache,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (auth) checkSession(version);
  if (response.status === 401 && auth && !retried && (await refreshSession()) && version === sessionVersion) {
    return request(path, { method, body, auth, retried: true, signal, etag, cache });
  }

  const text = await response.text();
  if (auth) checkSession(version);
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    if (path.startsWith("/api/v2/") && response.status === 404 && !data?.error) {
      throw new Error("当前服务不支持私人记忆，请升级服务后再试。");
    }
    checkSpaceAccess(data?.error, Number(path.match(/^\/api\/(?:v2\/)?spaces\/(\d+)/)?.[1]) || null);
    // 把状态码和业务错误码挂到 Error 上：**不要靠匹配报错文字来判断**
    // （后端的 detail 是中文提示，而 error 是英文码，两种都可能出现）
    const failure = new Error(data?.detail || data?.error || `HTTP ${response.status}`);
    failure.status = response.status;
    failure.code = data?.error;
    throw failure;
  }
  return data;
}

function scheduleRequest(path, body, signal) {
  return request("/api/schedules/" + path, { method: "POST", body, signal, cache: "no-store" });
}

export const api = {
  activities: (id, signal) => request(`/api/spaces/${id}/activities`, { signal, cache: "no-store" }),
  saveActivity: (id, card, body) => request(`/api/spaces/${id}/activities` + (card ? "/" + card : ""), {
    method: "POST", body, cache: "no-store",
  }),
  scheduleList: (query, signal) => scheduleRequest("occurrences", query, signal),
  scheduleDraft: change => scheduleRequest("drafts", change),
  scheduleAssistant: (text, zone, dining = false) => scheduleRequest("assistant", { text, zone, dining }),
  confirmSchedule: ({ draft_id, change }) => scheduleRequest("confirm", { draft_id, change, confirmed: true }),
  checkDining: (slot, signal) => scheduleRequest("dining-check", slot, signal),
  confirmActivity(spaceId, body) {
    return request(`/api/spaces/${spaceId}/reminders`, { method: "POST", body });
  },
  async reportActivity(spaceId, id, status) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      return await request(`/api/spaces/${spaceId}/reminders/${id}`, {
        method: "PATCH", body: { status }, signal: controller.signal,
      });
    } finally {
      clearTimeout(timeout);
    }
  },
  /** 注册。用户名已存在时后端回 409「该用户名已被使用」，密码不合规时回 400。
   *
   * `phone` 可选：正式环境里账号和手机号绑定；当前测试阶段允许不填。
   */
  async register(username, password, phone = "") {
    const body = { username, password };
    if (String(phone || "").trim()) body.phone = String(phone).trim();
    await request("/api/auth/register", {
      method: "POST",
      body,
      auth: false,
    });
  },

  async login(username, password) {
    const data = await request("/api/auth/login", {
      method: "POST",
      body: { username, password },
      auth: false,
    });
    // 一对凭证都要存：access 2 小时，refresh 30 天且可撤销。
    // 只存 access 就退回「过期必须重登」，等于这笔债没还。
    sessionVersion++;
    saveSession(data);
    return data.token;
  },

  /**
   * 退出登录：作废服务端那条 refresh token。
   *
   * 尽力而为——没网也要能退出，所以失败不抛；本地凭证一定清掉。
   * 不清的话，重新打开 App 会拿着一条已经作废的 refresh token 去续，
   * 每个请求多一次 401 再回登录页，看起来像「闪一下」。
   */
  async logout() {
    const raw = refreshToken();
    clearSession();
    if (!raw) return;
    try {
      await fetch(`${getApiBase()}/api/auth/logout`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: raw }),
      });
    } catch {
      // 没网就算了：本地已经没凭证了，那条 refresh 到期自然失效
    }
  },

  /**
   * 「我是谁」。前端靠它把消息分成「我说的」和「Ta 说的」。
   *
   * 为什么不在登录时顺便存下来：access token 2 小时就换一次，但用户可能
   * 换账号、换空间；每次进页面问一次后端，永远不会和 token 里的身份对不上。
   */
  previewArea({latitude,longitude}) {return request("/api/auth/me/location",{method:"POST",body:{latitude,longitude}});},
  me() {
    return request("/api/auth/me");
  },

  /**
   * 改个人资料。只传要改的字段：后端按「提交了哪些」更新，
   * 没传的保持原样（PATCH 语义）。
   */
  updateProfile(changes) {
    return request("/api/auth/me", { method: "PATCH", body: changes });
  },

  /**
   * 改密码。成功后后端会作废所有旧 refresh token，并给当前设备发一对新的——
   * 所以这里必须把响应用 saveSession 覆盖本地，否则下次刷新会拿着死串。
   */
  async changePassword(oldPassword, newPassword) {
    const data = await request("/api/auth/password", {
      method: "POST",
      body: { old_password: oldPassword, new_password: newPassword },
    });
    saveSession(data);
    return data;
  },

  /** 空间资料（情侣双方共享） */
  spaceProfile(spaceId) {
    return request(`/api/spaces/${spaceId}`);
  },

  updateSpace(spaceId, changes) {
    return request(`/api/spaces/${spaceId}`, { method: "PATCH", body: changes });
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

  /**
   * 退出当前空间后，旧空间与旧邀请码同时失效。
   * 「退出后才能加入别的空间」是后端 409 把关的，这里只是按钮。
   */
  leaveSpace(spaceId) {
    return request(`/api/spaces/${spaceId}/leave`, { method: "POST" });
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
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset), latest: "true" });
    return request(`/api/conversations/${conversationId}/messages?${query}`);
  },

  // ── 长期记忆：看、记、删 ──────────────────────────────────
  //
  // space_id 限定关系，服务端再按当前账号过滤。

  memories(spaceId, signal) {
    return request(`/api/v2/spaces/${spaceId}/memories`, { signal, cache: "no-store" });
  },

  addMemory(spaceId, content, category = "其他", subject = "self", visibility = "private") {
    return request(`/api/v2/spaces/${spaceId}/memories`, {
      method: "POST",
      body: { content, category, subject, visibility },
    });
  },

  updateMemory(memoryId, changes, etag) {
    return request(`/api/v2/memories/${memoryId}`, { method: "PATCH", etag, body: changes });
  },

  proposals(spaceId) {
    return request(`/api/v2/spaces/${spaceId}/memory-proposals`);
  },

  acceptProposal(proposalId) {
    return request(`/api/v2/memory-proposals/${proposalId}/accept`, { method: "POST", body: {} });
  },

  dismissProposal(proposalId) {
    return request(`/api/v2/memory-proposals/${proposalId}/dismiss`, { method: "POST", body: {} });
  },

  /**
   * 删一条。**只有记录者能删**——后端对「同空间但不是你记的」也回 403，
   * 前端这边的按钮只是提前把这条规则显示出来，不是权限本身。
   */
  deleteMemory(memoryId, etag) {
    return request(`/api/v2/memories/${memoryId}`, { method: "DELETE", etag });
  },
};

/**
 * 发一条消息，边收边回调。
 *
 * 回调对应后端发的五种帧：
 *   onDelta  → {"delta": "..."}   正文，往里拼
 *   onTool   → {"tool": "today"}  要去查东西了，可以显示状态
 *   onProposal → {"proposal": {...}}  待确认的记忆，还没写入
 *   onPing   → : ping             心跳，证明连接没死
 *   onDone   → {"done": true}     整轮成功且已落库
 *   onError  → {"error": "..."}   中途失败，已拼的半句要丢掉
 *
 * `conversationId` 传了就是「写进这个会话」，不传是「写进最近那个」。
 * 前端有会话列表之后必须传：否则用户切到旧会话、发出的新消息会被后端
 * 「最近活跃」的规则带进另一个会话。
 *
 * `place` 是这一轮的手机定位 `{latitude, longitude}`。没有（用户拒绝、
 * 超时、浏览器不给）就别传：后端会改用资料里的城市/区域。坐标不落库。
 */
export async function streamChat(spaceId, content, handlers, conversationId = null, place = null) {
  const body = { content };
  if (conversationId != null) body.conversation_id = conversationId;
  // 只收有限数字。`Number(null)` 会变成 0，不能先转再判断。
  if (place && Number.isFinite(place.latitude) && Number.isFinite(place.longitude)) {
    body.latitude = place.latitude;
    body.longitude = place.longitude;
  }
  const version = sessionVersion;
  const payload = JSON.stringify(body);

  const send = () =>
    fetch(`${getApiBase()}/api/spaces/${spaceId}/chat/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token()}`,
      },
      body: payload,
    });

  let response = await send();

  // access token 过期（2 小时）：续一次再发。这一步必须在**开流之前**做，
  // 因为一旦 200 发出去、开始吐帧，就没法再改状态码去走刷新流程了。
  if (response.status === 401 && version === sessionVersion && (await refreshSession()) && version === sessionVersion) {
    response = await send();
  }

  checkSession(version);
  if (!response.ok) {
    // 后端在开流之前拒绝的（404 会话不存在 / 403 不是成员）是普通 JSON，
    // 这里要把它解出来给界面看，而不是显示一整段 {"error":...}
    const text = await response.text();
    checkSession(version);
    let detail = text;
    try {
      const data = JSON.parse(text);
      checkSpaceAccess(data?.error, spaceId);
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
      checkSession(version);
      if (done) break;

      for (const event of push(decoder.decode(value, { stream: true }))) {
        checkSession(version);
        if (event.type === "ping") {
          handlers.onPing?.();
          continue;
        }
        if (event.type === "broken") {
          console.warn("收到无法解析的流式消息");
          continue;
        }

        const { delta, tool, places, proposal, done: finished, error } = event.payload;
        if (error) {
          // 标出来：这是**服务端说这一轮失败了**（库里没写），和「网线断了」
          // 不是一回事。前者该把气泡撤掉，后者该保留并去后台找补。
          const failure = new Error(error);
          failure.serverSide = true;
          throw failure;
        }
        if (tool) handlers.onTool?.(tool);
        if (Array.isArray(places)) handlers.onPlaces?.(places);
        if (proposal) handlers.onProposal?.(proposal);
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
