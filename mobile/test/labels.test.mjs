// 「谁说的」这套判断的单元测试。
//
// 这些函数看着只有几行，但每条分支都对应界面上一处会错的地方：
// AI 被标成某个人、旧消息被安上错的名字、别人的记忆出现了删除按钮。
// 放纯函数里才能在 node 里跑，不用开浏览器。

import assert from "node:assert/strict";
import test from "node:test";

import {
  canDeleteMemory,
  isMine,
  nameOf,
  senderLabel,
  shortDate,
  memoryAbout,
  toolStatus,
} from "../src/labels.js";

const members = [
  { user_id: 1, username: "ming", role: "owner" },
  { user_id: 2, username: "hong", role: "partner" },
];

test("nameOf：自己显示「我」", () => {
  assert.equal(nameOf(1, 1, members), "我");
});

test("nameOf：对方显示用户名", () => {
  assert.equal(nameOf(2, 1, members), "hong");
});

test("nameOf：花名册里查不到时不空着，也不编名字", () => {
  assert.equal(nameOf(99, 1, members), "Ta");
});

test("nameOf：没有 user_id 就给空串", () => {
  assert.equal(nameOf(null, 1, members), "");
  assert.equal(nameOf(undefined, 1, members), "");
});

test("senderLabel：AI 的消息不标人", () => {
  assert.equal(senderLabel({ role: "assistant", userId: null }, 1, members), "");
});

test("senderLabel：旧消息（没有发送者）不猜", () => {
  assert.equal(senderLabel({ role: "user", userId: null }, 1, members), "");
});

test("senderLabel：私聊里不再标说话人，自己和对方都不写名字", () => {
  assert.equal(senderLabel({ role: "user", userId: 2 }, 1, members), "");
  assert.equal(senderLabel({ role: "user", userId: 1 }, 1, members), "");
});

test("isMine：只有 id 对得上才算自己的", () => {
  assert.equal(isMine({ userId: 1 }, 1), true);
  assert.equal(isMine({ userId: 2 }, 1), false);
  assert.equal(isMine({ userId: null }, 1), false, "没有发送者的旧消息不算自己的");
  assert.equal(isMine({ userId: 1 }, null), false, "还没拿到 me 时谁都不算");
});

test("canDeleteMemory：只能删自己记的", () => {
  assert.equal(canDeleteMemory({ created_by: 1 }, 1), true);
  assert.equal(canDeleteMemory({ created_by: 1 }, 2), false);
  assert.equal(canDeleteMemory({ created_by: null }, 1), false);
  assert.equal(canDeleteMemory({ created_by: 1 }, null), false);
});

test("shortDate：ISO 时间只取月日", () => {
  assert.equal(shortDate("2026-03-02T12:00:00"), "3月2日");
});

test("memoryAbout：用后端换算好的 about，没有就不猜", () => {
  assert.equal(memoryAbout({ about: "关于对方" }), "关于对方");
  assert.equal(memoryAbout({}), "未指定");
  assert.equal(memoryAbout(null), "未指定");
});

test("memoryAbout：同一对象在双方视角下都直接显示昵称", () => {
  assert.equal(memoryAbout({ about: "关于你（小林）" }), "关于小林");
  assert.equal(memoryAbout({ about: "关于对方（小林）" }), "关于小林");
  assert.equal(memoryAbout({ about: "关于对方（小雨）" }), "关于小雨");
  assert.equal(memoryAbout({ about: "关于你（小雨（雨））" }), "关于小雨（雨）");
  assert.equal(memoryAbout({ about: "关于你们俩" }), "关于双方");
  assert.equal(memoryAbout({ about: "未指定是关于谁" }), "未指定");
});

test("toolStatus：提议记下有一句人话", () => {
  assert.equal(toolStatus("propose_memory"), "要不要记下");
});

test("shortDate：解析不了就给空串，不显示 Invalid Date", () => {
  assert.equal(shortDate("不是时间"), "");
  assert.equal(shortDate(null), "");
});

test("nameOf：有昵称时优先显示昵称，不再显示登录名", () => {
  const withNickname = [
    { user_id: 2, username: "hong", display_name: "小红红", role: "partner" },
  ];
  assert.equal(nameOf(2, 1, withNickname), "小红红");
});

test("toolStatus：周边搜索和定位用中文，不认识的名字原样留下", () => {
  assert.equal(toolStatus("search_nearby"), "附近的地点");
  assert.equal(toolStatus("location"), "你的位置");
  assert.equal(toolStatus("today"), "今天的日期");
  assert.equal(toolStatus("get_weather"), "get_weather");
  assert.equal(toolStatus(""), "");
});
