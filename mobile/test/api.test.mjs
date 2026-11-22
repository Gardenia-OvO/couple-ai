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
    calls.push({ url: String(url), method: init.method || "GET", body: init.body, headers: init.headers });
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
  assert.equal(last().url, "/api/spaces/7/memories");
});

test("addMemory：正文和类别都进请求体", async () => {
  await api.addMemory(7, "我不吃香菜", "饮食");

  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/spaces/7/memories");
  assert.deepEqual(JSON.parse(last().body), { content: "我不吃香菜", category: "饮食" });
});

test("addMemory：不传类别时用默认的「其他」", async () => {
  await api.addMemory(7, "纪念日是 3 月 2 日");
  assert.deepEqual(JSON.parse(last().body), { content: "纪念日是 3 月 2 日", category: "其他" });
});

test("deleteMemory：DELETE /api/memories/{id}", async () => {
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method });
    return new Response(null, { status: 204 });
  };

  assert.equal(await api.deleteMemory(12), null, "204 没有响应体，不能当 JSON 解析");
  assert.equal(last().method, "DELETE");
  assert.equal(last().url, "/api/memories/12");
});

test("createConversation：POST 到空间的会话列表", async () => {
  await api.createConversation(7, "旅行计划");

  assert.equal(last().method, "POST");
  assert.equal(last().url, "/api/spaces/7/conversations");
  assert.deepEqual(JSON.parse(last().body), { title: "旅行计划" });
});

test("messages：limit 和 offset 都在 query 里", async () => {
  await api.messages(3, 20, 40);
  assert.equal(last().url, "/api/conversations/3/messages?limit=20&offset=40");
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
