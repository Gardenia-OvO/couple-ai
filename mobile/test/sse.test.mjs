// SSE 解析器的单元测试：不用浏览器，也不连后端。
//
// 重点守的是「分片」：网络给的字节块和帧边界完全无关，
// 一帧可能被切在任意位置，甚至切在 "data:" 中间。

import assert from "node:assert/strict";
import test from "node:test";

import { createSSEParser } from "../src/sse.js";

const frame = (payload) => `data: ${JSON.stringify(payload)}\n\n`;

test("一帧普通正文", () => {
  const push = createSSEParser();
  assert.deepEqual(push(frame({ delta: "你好" })), [
    { type: "data", payload: { delta: "你好" } },
  ]);
});

test("一次喂进来三帧", () => {
  const push = createSSEParser();
  const events = push(frame({ delta: "a" }) + frame({ delta: "b" }) + frame({ done: true }));
  assert.deepEqual(
    events.map((e) => e.payload),
    [{ delta: "a" }, { delta: "b" }, { done: true }],
  );
});

test("一帧被切成两半，第二次才凑齐", () => {
  const push = createSSEParser();
  const raw = frame({ delta: "半句话" });

  assert.deepEqual(push(raw.slice(0, 7)), []); // 还没见到空行
  assert.deepEqual(push(raw.slice(7)), [{ type: "data", payload: { delta: "半句话" } }]);
});

test("切在 data: 中间也不能丢", () => {
  const push = createSSEParser();
  const raw = frame({ delta: "x" });
  const cut = raw.indexOf("data:") + 2; // 切在 "da|ta:" 之间

  push(raw.slice(0, cut));
  assert.deepEqual(push(raw.slice(cut)), [{ type: "data", payload: { delta: "x" } }]);
});

test("心跳是注释行，识别成 ping 而不是正文", () => {
  const push = createSSEParser();
  assert.deepEqual(push(": ping\n\n"), [{ type: "ping" }]);
});

test("心跳夹在正文之间也不影响顺序", () => {
  const push = createSSEParser();
  const events = push(frame({ delta: "a" }) + ": ping\n\n" + frame({ delta: "b" }));
  assert.deepEqual(
    events.map((e) => e.type),
    ["data", "ping", "data"],
  );
});

test("代理把换行改成 \\r\\n 也照样能切", () => {
  const push = createSSEParser();
  assert.deepEqual(push('data: {"delta":"x"}\r\n\r\n'), [
    { type: "data", payload: { delta: "x" } },
  ]);
});

test("坏帧不抛异常，标记出来就行", () => {
  const push = createSSEParser();
  const [event] = push("data: {不是 json}\n\n");
  assert.equal(event.type, "broken");
});
