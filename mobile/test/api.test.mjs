// api.js 的请求形状测试：不连后端，把 fetch 换掉，只看「发了什么」。
//
// 为什么值得测：这些路径和请求体是前后端之间唯一的契约。写错了不会在
// 编译时报，只会在真机上表现成「记忆页一直空着」或者「消息写进了别的会话」。

import assert from "node:assert/strict";
import test, { beforeEach } from "node:test";

// localStorage 在 Node 里不存在。api.js 只在函数里读它，所以在这个文件
// 顶层塞一个够用的假货即可。
const store = new Map();
globalThis.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: (key) => store.delete(key),
};

const { api, streamChat } = await import("../src/api.js");

let calls;

function reply(body, status = 200) {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

beforeEach(() => {
  calls = [];
  store.clear();
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method || "GET", body: init.body, headers: init.headers, cache: init.cache });
    return reply({ ok: true });
  };
});

const last = () => calls.at(-1);

test("me：GET /api/auth/me，带 token", async () => {
  store.set("token", "t0ken");

  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method, headers: init.headers });
    return reply({ id: 1, username: "ming" });
  };

  assert.deepEqual(await api.me(), { id: 1, username: "ming" });
  assert.equal(last().url, "/api/auth/me");
  assert.equal(last().headers.Authorization, "Bearer t0ken");
});

test("memories：路径里是空间 id，不是用户 id", async () => {
  await api.memories(7);
  assert.equal(last().url, "/api/v2/spaces/7/memories");
  assert.equal(last().cache, "no-store");
});

test("addMemory：正文和类别都进请求体", async () => {
  await api.addMemory(7, "我不吃香菜", "饮食");

  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/v2/spaces/7/memories");
  assert.deepEqual(JSON.parse(last().body), { content: "我不吃香菜", category: "饮食", subject: "self", visibility: "private" });
});

test("addMemory：不传类别时用默认的「其他」", async () => {
  await api.addMemory(7, "纪念日是 3 月 2 日");
  assert.deepEqual(JSON.parse(last().body), { content: "纪念日是 3 月 2 日", category: "其他", subject: "self", visibility: "private" });
});

test("deleteMemory：DELETE /api/memories/{id}", async () => {
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method });
    return new Response(null, { status: 204 });
  };

  assert.equal(await api.deleteMemory(12), null, "204 没有响应体，不能当 JSON 解析");
  assert.equal(last().method, "DELETE");
  assert.equal(last().url, "/api/v2/memories/12");
});

test("acceptProposal：确认走 POST，不会当成已经记下", async () => {
  await api.acceptProposal(4);
  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/v2/memory-proposals/4/accept");
});

test("createConversation：POST 到空间的会话列表", async () => {
  await api.createConversation(7, "旅行计划");

  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/spaces/7/conversations");
  assert.deepEqual(JSON.parse(last().body), { title: "旅行计划" });
});

test("messages：limit 和 offset 都在 query 里", async () => {
  await api.messages(3, 20, 40);
  assert.equal(last().url, "/api/conversations/3/messages?limit=20&offset=40&latest=true");
});

test("members：花名册路径", async () => {
  await api.members(7);
  assert.equal(last().url, "/api/spaces/7/members");
});

test("错误：状态码和业务错误码都挂到 Error 上", async () => {
  globalThis.fetch = async () => reply({ error: "NotMemoryOwner", detail: "不是你记的" }, 403);

  await assert.rejects(
    () => api.deleteMemory(12),
    (error) => {
      assert.equal(error.status, 403);
      assert.equal(error.code, "NotMemoryOwner");
      assert.equal(error.message, "不是你记的", "提示语优先用中文 detail");
      return true;
    },
  );
});

test("streamChat：点名会话时请求体带 conversation_id", async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"delta":"你好"}\n\n'));
      controller.enqueue(new TextEncoder().encode('data: {"done":true}\n\n'));
      controller.close();
    },
  });
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), body: init.body });
    return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
  };

  const pieces = [];
  let done = false;
  await streamChat(7, "早", { onDelta: (text) => pieces.push(text), onDone: () => (done = true) }, 42);

  assert.deepEqual(JSON.parse(last().body), { content: "早", conversation_id: 42 });
  assert.deepEqual(pieces, ["你好"]);
  assert.equal(done, true);
});

test("streamChat：有定位时带上经纬度，没有或不是数字时不带", async () => {
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), body: init.body });
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('data: {"done":true}\n\n'));
        controller.close();
      },
    });
    return new Response(body, { status: 200 });
  };

  await streamChat(7, "附近吃什么", {}, 3, { latitude: 30.274085, longitude: 120.15507 });
  assert.deepEqual(JSON.parse(calls[0].body), {
    content: "附近吃什么",
    conversation_id: 3,
    latitude: 30.274085,
    longitude: 120.15507,
  });

  await streamChat(7, "附近吃什么", {}, 3, null);
  assert.equal("latitude" in JSON.parse(calls[1].body), false);

  await streamChat(7, "附近吃什么", {}, 3, { latitude: null, longitude: 120 });
  assert.equal("latitude" in JSON.parse(calls[2].body), false, "null 不能被收成 0");
});

test("streamChat：不点名会话时不带这个字段（后端按「最近」处理）", async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"done":true}\n\n'));
      controller.close();
    },
  });
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), body: init.body });
    return new Response(body, { status: 200 });
  };

  await streamChat(7, "早", {});

  assert.equal("conversation_id" in JSON.parse(last().body), false);
});

test("streamChat：开流前的 404 要解成可读的报错", async () => {
  globalThis.fetch = async () =>
    reply({ error: "ConversationNotFound", detail: "会话 42 不存在" }, 404);

  await assert.rejects(
    () => streamChat(7, "早", {}, 42),
    (error) => {
      assert.equal(error.status, 404);
      assert.equal(error.message, "会话 42 不存在");
      return true;
    },
  );
});

// ── 长期登录：access 过期自动续一次 ──────────────────────────

test("login：一对凭证都存下来", async () => {
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), body: init.body });
    return reply({ token: "access-1", refresh_token: "refresh-1", expires_in: 7200 });
  };

  await api.login("ming", "couple2026");

  assert.equal(localStorage.getItem("token"), "access-1");
  assert.equal(localStorage.getItem("refreshToken"), "refresh-1");
});

test("401 时自动续一次，并用新 token 重试原请求", async () => {
  store.set("token", "old");
  store.set("refreshToken", "r1");
  let firstTry = true;

  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), headers: init?.headers });
    if (String(url).endsWith("/api/spaces") && firstTry) {
      firstTry = false;
      return reply({ error: "Unauthorized" }, 401);
    }
    if (String(url).endsWith("/api/auth/refresh")) {
      return reply({ token: "new-access", refresh_token: "r2" });
    }
    return reply([{ id: 1, spacename: "家" }]);
  };

  const spaces = await api.mySpaces();

  assert.deepEqual(spaces, [{ id: 1, spacename: "家" }]);
  assert.deepEqual(
    calls.map((one) => one.url),
    ["/api/spaces", "/api/auth/refresh", "/api/spaces"],
    "顺序：原请求 → 刷新 → 重试一次",
  );
  assert.equal(calls[2].headers.Authorization, "Bearer new-access", "重试用的是新 token");
  assert.equal(localStorage.getItem("token"), "new-access");
  assert.equal(localStorage.getItem("refreshToken"), "r2", "轮换后的 refresh 要覆盖旧的");
});

test("refresh 也失败时清掉本地凭证并抛 401", async () => {
  store.set("token", "old");
  store.set("refreshToken", "dead");

  globalThis.fetch = async (url) => {
    calls.push({ url: String(url) });
    if (String(url).endsWith("/api/auth/refresh")) {
      return reply({ error: "InvalidRefreshToken" }, 401);
    }
    return reply({}, 401);
  };

  await assert.rejects(
    () => api.mySpaces(),
    (error) => {
      assert.equal(error.status, 401);
      return true;
    },
  );

  assert.equal(localStorage.getItem("token"), null);
  assert.equal(localStorage.getItem("refreshToken"), null);
  assert.equal(calls.length, 2, "只试一次刷新，不能循环");
});

test("没有 refresh token 时不去刷新，直接报 401", async () => {
  store.set("token", "old");

  globalThis.fetch = async (url) => {
    calls.push({ url: String(url) });
    return reply({}, 401);
  };

  await assert.rejects(() => api.mySpaces(), (error) => error.status === 401);

  assert.equal(calls.length, 1);
});

test("logout：作废服务端那条，再清本地", async () => {
  store.set("token", "a");
  store.set("refreshToken", "r1");

  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method, body: init.body });
    return new Response(null, { status: 204 });
  };

  await api.logout();

  assert.equal(last().url, "/api/auth/logout");
  assert.deepEqual(JSON.parse(last().body), { refresh_token: "r1" });
  assert.equal(localStorage.getItem("token"), null);
  assert.equal(localStorage.getItem("refreshToken"), null);
});

test("streamChat：401 时先续期再重开流", async () => {
  store.set("token", "old");
  store.set("refreshToken", "r1");
  let attempts = 0;

  globalThis.fetch = async (url) => {
    calls.push({ url: String(url) });
    if (String(url).endsWith("/chat/stream")) {
      attempts += 1;
      if (attempts === 1) return reply({}, 401);
      const body = new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('data: {"delta":"续上了"}\n\n'));
          controller.enqueue(new TextEncoder().encode('data: {"done":true}\n\n'));
          controller.close();
        },
      });
      return new Response(body, { status: 200 });
    }
    return reply({ token: "new", refresh_token: "r2" });
  };

  const pieces = [];
  await streamChat(7, "早", { onDelta: (text) => pieces.push(text) });

  assert.deepEqual(pieces, ["续上了"]);
  assert.deepEqual(
    calls.map((one) => one.url),
    ["/api/spaces/7/chat/stream", "/api/auth/refresh", "/api/spaces/7/chat/stream"],
  );
});

test("streamChat：服务端 error 帧要标成 serverSide（前端据此撤掉气泡）", async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"error":"生成中断"}\n\n'));
      controller.close();
    },
  });
  globalThis.fetch = async () => new Response(body, { status: 200 });

  await assert.rejects(
    () => streamChat(7, "早", {}),
    (error) => {
      assert.equal(error.serverSide, true);
      assert.equal(error.message, "生成中断");
      return true;
    },
  );
});

// ── 资料 / 空间资料 / 默认新会话的接口契约 ─────────────────

test("register：填了手机号才带上 phone", async () => {
  await api.register("ming", "couple2026", "13800138000");
  assert.deepEqual(JSON.parse(last().body), {
    username: "ming",
    password: "couple2026",
    phone: "13800138000",
  });

  await api.register("hong", "couple2026");
  assert.equal("phone" in JSON.parse(last().body), false, "测试期不填手机号时不该发空串");
});

test("updateProfile：PATCH /api/auth/me，只带要改的字段", async () => {
  await api.updateProfile({ display_name: "明明", hobbies: "摄影" });

  assert.equal(last().method, "PATCH");
  assert.equal(last().url, "/api/auth/me");
  assert.deepEqual(JSON.parse(last().body), { display_name: "明明", hobbies: "摄影" });
});

test("spaceProfile / updateSpace：空间资料的读写路径", async () => {
  await api.spaceProfile(7);
  assert.equal(last().url, "/api/spaces/7");
  assert.equal(last().method, "GET");

  await api.updateSpace(7, { anniversary: "2024-03-02" });
  assert.equal(last().url, "/api/spaces/7");
  assert.equal(last().method, "PATCH");
  assert.deepEqual(JSON.parse(last().body), { anniversary: "2024-03-02" });
});

test("changePassword：新的一对凭证要覆盖本地（旧 refresh 已被后端作废）", async () => {
  store.set("token", "old-access");
  store.set("refreshToken", "old-refresh");

  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method, body: init.body });
    return reply({ token: "new-access", refresh_token: "new-refresh" });
  };

  await api.changePassword("couple2026", "Newpass2026");

  assert.equal(last().url, "/api/auth/password");
  assert.equal(last().method, "POST");
  assert.deepEqual(JSON.parse(last().body), {
    old_password: "couple2026",
    new_password: "Newpass2026",
  });
  assert.equal(localStorage.getItem("token"), "new-access");
  assert.equal(localStorage.getItem("refreshToken"), "new-refresh");
});

test("changePassword：旧密码错时把业务错误码带出来，界面才能提示「当前密码不对」", async () => {
  globalThis.fetch = async () =>
    reply({ error: "InvalidCurrentPassword", detail: "当前密码不对" }, 400);

  await assert.rejects(
    () => api.changePassword("wrong", "Newpass2026"),
    (error) => error.code === "InvalidCurrentPassword" && error.status === 400,
  );
});

test("leaveSpace：退出当前空间走独立的 POST 路径", async () => {
  await api.leaveSpace(7);

  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/spaces/7/leave");
});

test("地点事件与助手正文分别交付", async () => {
  const frames = 'data: {"places":[{"name":"样例茶馆"}]}\n\ndata: {"delta":"你好"}\n\ndata: {"done":true}\n\n';
  globalThis.fetch = async () => new Response(frames, { headers: { "content-type": "text/event-stream" } });
  const received = [];
  await streamChat(7, "附近茶馆", {
    onPlaces: items => received.push(items[0].name),
    onDelta: text => received.push(text),
  });
  assert.deepEqual(received, ["样例茶馆", "你好"]);
});

test("预览市区只发送经纬度，不提交资料", async () => {
  store.set("token", "test-token");
  await api.previewArea({ latitude: 30, longitude: 120, area: "旧资料", accuracy: 10 });
  assert.equal(calls.length, 1);
  assert.equal(last().url, "/api/auth/me/location");
  assert.equal(last().method, "POST");
  assert.equal(last().headers.Authorization, "Bearer test-token");
  assert.deepEqual(JSON.parse(last().body), { latitude: 30, longitude: 120 });
});

test("切换账号后，旧会话的 401 不可用新凭证重发带定位的消息", async () => {
  store.set("token", "old");
  store.set("refreshToken", "old-refresh");
  const urls = [];
  globalThis.fetch = async url => {
    urls.push(url);
    if (url.endsWith("/login")) return reply({ token:"new", refresh_token:"fresh" });
    await api.login("another", "test");
    return reply({}, 401);
  };
  await assert.rejects(streamChat(7, "附近公园", {}, null, { latitude:30, longitude:120 }));
  assert.deepEqual(urls, ["/api/spaces/7/chat/stream", "/api/auth/login"]);
  assert.equal(store.get("token"), "new");
});

test("读取正文期间切换账号，旧记忆响应不能交给新会话", async () => {
  store.set("token", "old");
  globalThis.fetch = async url => url.endsWith("/login")
    ? reply({ token: "new", refresh_token: "fresh" })
    : { ok: true, status: 200, async text() {
      await api.login("another", "test");
      return JSON.stringify([{ content: "旧记录" }]);
    }};
  await assert.rejects(api.memories(7), /登录状态已变化/);
  assert.equal(store.get("token"), "new");
});

test("开流后退出，剩余正文和提议不再交付", async () => {
  store.set("token", "old");
  globalThis.fetch = async () => new Response(
    'data: {"delta":"第一段"}\n\ndata: {"delta":"旧记录"}\n\ndata: {"proposal":{"id":4}}\n\n',
  );
  const received = [];
  await assert.rejects(streamChat(7, "问题", {
    onDelta(text) { received.push(text); api.logout(); },
    onProposal(item) { received.push(item); },
  }), /登录状态已变化/);
  assert.deepEqual(received, ["第一段"]);
});

test("空间校验与聊天同时遇到 401，只轮换一次凭证", async () => {
  store.set("token", "old");
  store.set("refreshToken", "r1");
  let rotations = 0;
  globalThis.fetch = async (url, init) => {
    if (url.endsWith("/refresh")) {
      rotations++;
      return reply({ token: "renewed", refresh_token: "r2" });
    }
    if (init.headers.Authorization !== "Bearer renewed") return reply({}, 401);
    return url.endsWith("/stream") ? new Response('data: {"done":true}\n\n') : reply([{ id: 7 }]);
  };
  const [spaces] = await Promise.all([api.mySpaces(), streamChat(7, "问题", {})]);
  assert.deepEqual(spaces, [{ id: 7 }]);
  assert.equal(rotations, 1);
});

test("编辑和删除都带上页面读取的记忆版本，遇到冲突不重试", async () => {
  const tag = '"instance-3"';
  await api.updateMemory(12, { content: "新内容" }, tag);
  assert.equal(last().headers["If-Match"], tag);
  assert.equal(last().method, "PATCH");
  await api.deleteMemory(12, tag);
  assert.equal(last().headers["If-Match"], tag);
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts++;
    return reply({ error: "MemoryConflict" }, 412);
  };
  await assert.rejects(api.deleteMemory(12, tag), { code: "MemoryConflict" });
  assert.equal(attempts, 1);
});

test("旧服务不支持可见范围时，私人写入不能回退到共享接口", async () => {
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method });
    return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
  };
  await assert.rejects(api.addMemory(7, "模拟偏好"), /不支持私人记忆/);
  assert.deepEqual(calls.map(c => c.url), ["/api/v2/spaces/7/memories"]);
});

test("私人日程只用登录凭据和请求体，操作分开且不缓存", async () => {
  store.set("token", "owner");
  const slot = { zone: "Asia/Shanghai", start: "2027-01-04T23:00", end: "2027-01-05T00:30" };
  const change = { event: { ...slot, title: "模拟安排" } };
  await api.scheduleList({ zone: slot.zone, day: "2027-01-04" });
  await api.scheduleAssistant("模拟指令", slot.zone);
  await api.scheduleDraft(change);
  await api.checkDining(slot);
  await api.confirmSchedule({ draft_id: "ticket", change });
  assert.deepEqual(calls.map(c => c.url), ["occurrences","assistant","drafts","dining-check","confirm"]
    .map(p => "/api/schedules/" + p));
  for (const [i, c] of calls.entries()) {
    assert.equal(c.headers.Authorization, "Bearer owner");
    assert.equal(c.method, "POST");
    assert.equal(c.cache, "no-store");
    assert.equal(JSON.parse(c.body).confirmed, i === 4 ? true : undefined);
  }
  assert.deepEqual(JSON.parse(calls[3].body), slot);
  assert.deepEqual(JSON.parse(last().body), { draft_id: "ticket", change, confirmed: true });
});
