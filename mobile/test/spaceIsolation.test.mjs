import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { setImmediate } from "node:timers/promises";
import { createRenderer, h } from "vue";
import { compileScript, parse } from "vue/compiler-sfc";
import { Capacitor } from "@capacitor/core";
import { api } from "../src/api.js";

// 只挂载真实组件的 setup 与生命周期。通知队列、网络和窗口均为测试替身。
const notificationsUrl = import.meta.resolve("@capacitor/local-notifications");
const loader = registerHooks({
  load(url, context, next) {
    if (url === notificationsUrl) {
      return { format: "module", shortCircuit: true, source: "export const LocalNotifications = {};" };
    }
    if (url.endsWith(".vue")) {
      const { descriptor } = parse(readFileSync(new URL(url), "utf8"));
      return { format: "module", shortCircuit: true, source: compileScript(descriptor, { id: url }).content };
    }
    return next(url, context);
  },
});
const { default: App } = await import("../src/App.vue");
const { default: MemoryView } = await import("../src/MemoryView.vue");
const { default: ScheduleView } = await import("../src/ScheduleView.vue");
const { default: PrivateDiningCheck } = await import("../src/PrivateDiningCheck.vue");
const { default: DashboardView } = await import("../src/DashboardView.vue");
const { default: JoinSpace } = await import("../src/JoinSpace.vue");
const { LocalNotifications } = await import("@capacitor/local-notifications");
loader.deregister();

async function mount(t) {
  globalThis.localStorage = { getItem: k => k === "token" ? "token" : null, removeItem() {} };
  globalThis.window = new EventTarget();
  window.localStorage = localStorage;
  globalThis.document = new EventTarget();
  let list = [{ id: 7, spacename: "旧空间" }];
  t.mock.method(api, "mySpaces", async () => list);
  t.mock.method(api, "me", async () => ({ id: 1 }));
  t.mock.method(api, "members", async id => id === 7 ? [{ user_id: 1 }, { user_id: 2 }] : [{ user_id: 1 }]);
  t.mock.method(api, "conversations", async id => id === 7 ? [{ id: 12 }] : []);
  t.mock.method(api, "proposals", async id => id === 7 ? [{ id: 18 }] : []);
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...App, render: () => null });
  const state = app.mount({}).$.setupState;
  t.after(() => app.unmount());
  await setImmediate();
  assert.equal(state.dateKey, "date-alerts:1:7");
  assert.equal(state.conversations.length, 1);
  assert.equal(state.pendingProposals.length, 1);
  state.messages = [{ content: "旧消息" }];
  state.input = "旧草稿";
  state.pendingAlerts = [{ body: "旧提醒" }];
  state.draft = { body: "待确认" };
  state.page = "memory";
  return { state, setSpaces(next) { list = next; } };
}

function assertCleared(state) {
  assert.deepEqual(state.messages, []);
  assert.deepEqual(state.conversations, []);
  assert.deepEqual(state.pendingProposals, []);
  assert.deepEqual(state.pendingAlerts, []);
  assert.equal(state.draft, null);
  assert.equal(state.input, "");
  assert.equal(state.members.some(member => member.user_id === 2), false);
  assert.notEqual(state.page, "memory");
}

test("对方退出后恢复前台，清掉旧空间数据，新空间加载失败也不恢复", async t => {
  const { state, setSpaces } = await mount(t);
  setSpaces([{ id: 8 }]);
  api.conversations.mock.mockImplementation(async () => { throw Error("断网"); });
  document.dispatchEvent(new Event("visibilitychange"));
  await setImmediate();
  assert.equal(state.dateKey, "date-alerts:1:8");
  assertCleared(state);
});

test("本账号在另一设备退出，重连时清掉旧空间，迟到的请求也不能重新打开", async t => {
  const { state, setSpaces } = await mount(t);
  const delayed = Promise.withResolvers();
  api.mySpaces.mock.mockImplementationOnce(() => delayed.promise);
  document.dispatchEvent(new Event("visibilitychange"));
  setSpaces([]);
  window.dispatchEvent(new Event("online"));
  await setImmediate();
  delayed.resolve([{ id: 7 }]);
  await setImmediate();
  assert.equal(state.space, null);
  assert.deepEqual(state.spaces, []);
  assertCleared(state);
});

test("服务端拒绝访问当前空间立即清理，普通权限错误不清理", async t => {
  const { state, setSpaces } = await mount(t);
  globalThis.fetch = async () => Response.json({ error: "NotMemoryOwner" }, { status: 403 });
  await assert.rejects(api.deleteMemory(1));
  assert.equal(state.space.id, 7);
  setSpaces([{ id: 8 }]);
  globalThis.fetch = async () => Response.json({ error: "NotSpaceMember" }, { status: 403 });
  await assert.rejects(api.memories(7));
  await setImmediate();
  assert.equal(state.space.id, 8);
  assertCleared(state);
});

test("仍处于原关系时重连不打断对话或清除草稿", async t => {
  const { state } = await mount(t);
  window.dispatchEvent(new Event("online"));
  await setImmediate();
  assert.equal(state.dateKey, "date-alerts:1:7");
  assert.equal(state.messages[0].content, "旧消息");
  assert.equal(state.input, "旧草稿");
  assert.equal(state.page, "memory");
});

test("新空间没有继承旧提醒，取消两类本机排程时保留无关通知", async t => {
  t.mock.method(Capacitor, "isNativePlatform", () => true);
  t.mock.method(Capacitor, "isPluginAvailable", () => true);
  let pending = [{ id: 42 }];
  Object.assign(LocalNotifications, {
    async addListener() { return { remove() {} }; },
    async getPending() { return { notifications: pending }; },
    async cancel({ notifications }) {
      pending = pending.filter(n => !notifications.some(old => old.id === n.id));
    },
  });
  const { state, setSpaces } = await mount(t);
  pending.push({ id: 60000001 }, { id: 80000001, extra: { owner: state.dateKey }, body: "原关系提醒" });
  await state.refreshPending();
  assert.equal(state.pendingAlerts[0].body, "原关系提醒");
  setSpaces([{ id: 8 }]);
  await state.syncMembership(false);
  await setImmediate();
  assertCleared(state);
  assert.deepEqual(pending, [{ id: 42 }]);
});

test("空间 ID 未变，升级后仍用服务端核实的资料替换旧名称、纪念日与简介", async t => {
  const { state, setSpaces } = await mount(t);
  state.page = "space";
  state.space = { id: 7, spacename: "旧资料", description: "旧说明", anniversary: "2020-05-20", invite_code: "" };
  const clean = { id: 7, spacename: "我的空间", description: "", anniversary: "", invite_code: "" };
  setSpaces([clean]);
  await state.syncMembership(false);
  assert.deepEqual(state.space, clean);
  const current = state.space;
  setSpaces([{ ...clean }]);
  await state.syncMembership(false);
  assert.equal(state.space, current);
});

test("确认失效时移除过期卡片并刷新其他提议", async t => {
  const { state } = await mount(t);
  t.mock.method(api, "acceptProposal", async () => {
    throw Object.assign(Error("原记忆已变化"), { code: "ProposalNotFound" });
  });
  api.proposals.mock.mockImplementation(async () => [{ id: 19 }]);
  await state.acceptProposal({ id: 18, supersedes_id: 3, visibility: "private" });
  assert.deepEqual(state.pendingProposals, [{ id: 19 }]);
  assert.equal(state.error, "原记忆已变化");
});

test("邀请码表单拦截重复请求，已有空间的账号不会提交", async t => {
  const pending = Promise.withResolvers();
  const join = t.mock.method(api, "joinSpace", () => pending.promise);
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const joined = [];
  function form(hasSpace) {
    const app = renderer.createApp({ ...JoinSpace, render: () => null }, {
      hasSpace, onJoinedSpace: row => joined.push(row.id),
    });
    t.after(() => app.unmount());
    const state = app.mount({}).$.setupState;
    state.inviteCode = " TEST1234 ";
    return state;
  }
  await form(true).joinWithCode();
  assert.equal(join.mock.callCount(), 0);
  const fresh = form(false);
  const first = fresh.joinWithCode();
  await fresh.joinWithCode();
  assert.equal(join.mock.callCount(), 1);
  assert.deepEqual(join.mock.calls[0].arguments, ["TEST1234"]);
  pending.resolve({ id: 7 });
  await first;
  assert.deepEqual(joined, [7]);
  assert.equal(fresh.inviteCode, "");
});

test("重复添加共同记忆沿用原记录者，列表只显示一次", async t => {
  const original = { id: 11, created_by: 2, content: "喜欢喝茶" };
  t.mock.method(api, "memories", async () => [{ id: 12 }, original]);
  t.mock.method(api, "addMemory", async () => ({ ...original }));
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...MemoryView, render: () => null }, { space: { id: 7 }, me: { id: 1 } });
  const state = app.mount({}).$.setupState;
  t.after(() => app.unmount());
  await setImmediate();
  state.content = original.content;
  await state.toggleEditor();
  await state.toggleEditor();
  assert.equal(state.content, original.content);
  await state.toggleEditor();
  await state.add();
  assert.equal(state.composing, false);
  assert.equal(state.content, "");
  assert.deepEqual(state.rows, [{ id: 12 }, original]);
});

test("旧空间 ID 不变时也撤销旧纪念日排程，保留无关通知", async t => {
  t.mock.method(Capacitor, "isNativePlatform", () => true);
  t.mock.method(Capacitor, "isPluginAvailable", () => true);
  let pending = [{ id: 42 }];
  Object.assign(LocalNotifications, {
    async addListener() { return { remove() {} }; },
    async getPending() { return { notifications: pending }; },
    async checkPermissions() { return { display: "granted" }; },
    async schedule({ notifications }) { pending.push(...notifications); },
    async cancel({ notifications }) {
      pending = pending.filter(n => !notifications.some(old => old.id === n.id));
    },
  });
  const { state, setSpaces } = await mount(t);
  state.alertsOn = true;
  const anniversary = new Date(Date.now() + 8 * 3600000 + 86400000).toISOString().slice(0, 10);
  state.space = { id: 7, spacename: "原资料", invite_code: "OLD", anniversary };
  await setImmediate();
  assert.ok(state.notices.some(n => n.key.endsWith(":anniversary")));
  assert.ok(pending.some(n => n.id >= 60000000));
  setSpaces([{ id: 7, spacename: "我的空间", invite_code: "", anniversary: "", description: "" }]);
  await state.syncMembership(false);
  await setImmediate();
  assert.deepEqual(state.notices, []);
  assert.deepEqual(pending, [{ id: 42 }]);
  assert.equal(state.alertsOn, true);
});

test("记忆默认私人，按版本共享和撤回，取消确认不发送请求", async t => {
  let confirmed = false;
  globalThis.window = { confirm: () => confirmed };
  const partner = { id: 8, created_by: 2, visibility: "shared" };
  const mine = { id: 9, created_by: 1, visibility: "private", etag: "v1", content: "模拟偏好" };
  t.mock.method(api, "memories", async () => [partner]);
  const create = t.mock.method(api, "addMemory", async () => mine);
  const patch = t.mock.method(api, "updateMemory", async (id, changes, etag) => (
    { ...mine, ...changes, etag: etag === "v1" ? "v2" : "v3" }
  ));
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...MemoryView, render: () => null }, {
    space: { id: 7 }, me: { id: 1 }, members: [{ user_id: 1 }, { user_id: 2 }],
  });
  const state = app.mount({}).$.setupState;
  t.after(() => app.unmount());
  await setImmediate();
  state.content = mine.content;
  await state.add();
  assert.equal(create.mock.calls[0].arguments[4], "private");
  assert.deepEqual(state.displayed, [mine]);
  await state.changeVisibility(mine);
  confirmed = true;
  await state.changeVisibility(partner);
  assert.equal(patch.mock.callCount(), 0);
  await state.changeVisibility(mine);
  assert.equal(state.tab, "shared");
  assert.equal(state.displayed.length, 2);
  await state.changeVisibility(state.displayed[0]);
  assert.deepEqual(patch.mock.calls.map(c => c.arguments), [
    [9, { visibility: "shared" }, "v1"], [9, { visibility: "private" }, "v2"],
  ]);
  assert.equal(state.tab, "private");
  assert.equal(state.displayed[0].etag, "v3");
});

test("弱网下再次恢复前台，迟到的列表不能恢复已撤回的记忆或清掉草稿", async t => {
  const shared = { id: 8, created_by: 2, visibility: "shared" };
  const delayed = Promise.withResolvers();
  const list = t.mock.method(api, "memories", async () => []);
  list.mock.mockImplementationOnce(async () => [shared]);
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...MemoryView, render: () => null }, {
    space: { id: 7 }, me: { id: 1 }, members: [],
  });
  const { props, setupState: state } = app.mount({}).$;
  t.after(() => app.unmount());
  await setImmediate();
  state.content = "模拟草稿";
  assert.deepEqual(state.rows, [shared]);
  const offline = Promise.withResolvers();
  list.mock.mockImplementationOnce(() => offline.promise);
  props.members = [{ user_id: 1 }, { user_id: 2 }];
  await setImmediate();
  list.mock.mockImplementationOnce(() => delayed.promise);
  props.members = [...props.members];
  await setImmediate();
  offline.reject(Error("旧请求断网"));
  await setImmediate();
  assert.equal(list.mock.calls[1].arguments[1].aborted, true);
  assert.equal(list.mock.calls[2].arguments[1].aborted, false);
  assert.equal(state.loading, true);
  assert.equal(state.error, "");
  props.members = [...props.members];
  await setImmediate();
  assert.equal(list.mock.calls[2].arguments[1].aborted, true);
  assert.deepEqual(state.rows, []);
  assert.equal(state.loading, false);
  delayed.resolve([shared]);
  await setImmediate();
  assert.deepEqual(state.rows, []);
  assert.equal(state.content, "模拟草稿");
});

async function mountMemoryPage(t) {
  const { state } = await mount(t);
  const mine = { id: 1, created_by: 1, visibility: "private" };
  const sharedByMe = { id: 2, created_by: 1, visibility: "shared" };
  const partner = { id: 3, created_by: 2, visibility: "shared" };
  const all = [mine, sharedByMe, partner];
  const list = t.mock.method(api, "memories", async () => all);
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {}, parentNode: () => ({}), nextSibling: () => null });
  const view = { ...MemoryView, render: () => null };
  const app = renderer.createApp({
    render: () => h(view, {
      space: state.space, me: state.me, members: state.members,
      pause: state.offline ? "offline" : state.memoryPause,
    }),
  });
  const page = app.mount({}).$.subTree.component.setupState;
  t.after(() => app.unmount());
  await setImmediate();
  page.tab = "shared";
  page.content = "未保存";
  assert.deepEqual(page.displayed, [sharedByMe, partner]);
  return { state, page, list, all, own: [mine, sharedByMe] };
}

test("离线只保留本人记录，旧请求不会恢复对方内容，重连核对后再显示", async t => {
  const { state, page, list, all, own } = await mountMemoryPage(t);
  const stale = Promise.withResolvers();
  list.mock.mockImplementationOnce(() => stale.promise);
  await state.syncMembership(false);
  await setImmediate();
  window.dispatchEvent(new Event("offline"));
  await setImmediate();
  assert.deepEqual(page.rows, own);
  assert.equal(page.loading, false);
  assert.match(page.pauseText, /离线/);
  stale.resolve(all);
  await setImmediate();
  assert.deepEqual(page.rows, own);
  const next = Promise.withResolvers();
  list.mock.mockImplementationOnce(() => next.promise);
  window.dispatchEvent(new Event("online"));
  await setImmediate();
  assert.equal(page.loading, true);
  assert.deepEqual(page.rows, own);
  next.resolve(all);
  await setImmediate();
  assert.deepEqual(page.rows, all);
  assert.equal(page.content, "未保存");
});

test("后台即隐藏，恢复时成员核验失败或列表断网均不展示对方记忆", async t => {
  const { state, page, list, own, all } = await mountMemoryPage(t);
  document.hidden = true;
  document.dispatchEvent(new Event("visibilitychange"));
  await setImmediate();
  assert.deepEqual(page.rows, own);
  const roster = Promise.withResolvers();
  api.members.mock.mockImplementationOnce(() => roster.promise);
  document.hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  await setImmediate();
  assert.deepEqual(page.rows, own);
  assert.equal(list.mock.callCount(), 1);
  roster.reject(Error("网络不通"));
  await setImmediate();
  assert.match(page.pauseText, /无法核对/);
  assert.deepEqual(page.rows, own);
  await state.syncMembership(false);
  await setImmediate();
  assert.deepEqual(page.rows, all);
  list.mock.mockImplementationOnce(async () => { throw TypeError("断网"); });
  await state.syncMembership(false);
  await setImmediate();
  assert.deepEqual(page.rows, own);
  assert.equal(page.content, "未保存");
});

test("保存期间离线立即隐藏，重连后等写入结束再按最新权限刷新", async t => {
  const { page, list, own } = await mountMemoryPage(t);
  const saving = Promise.withResolvers();
  const created = { id: 4, created_by: 1, visibility: "private" };
  t.mock.method(api, "addMemory", () => saving.promise);
  const write = page.add();
  window.dispatchEvent(new Event("offline"));
  await setImmediate();
  assert.deepEqual(page.rows, own);
  window.dispatchEvent(new Event("online"));
  await setImmediate();
  assert.equal(list.mock.callCount(), 1);
  list.mock.mockImplementationOnce(async () => [...own, created]);
  saving.resolve(created);
  await write;
  await setImmediate();
  assert.equal(list.mock.callCount(), 2);
  assert.deepEqual(page.rows, [...own, created]);
});

test("私人日程指令不进入对话，退出登录清除入口和原文", async t => {
  const { state } = await mount(t);
  state.page = "chat";
  state.input = "日程 每周三 23:30 到次日 01:00 夜读";
  await state.send();
  assert.equal(state.page, "schedule");
  assert.equal(state.scheduleEntry.mode, "draft");
  assert.equal(state.input, "");
  assert.deepEqual(state.messages, [{ content: "旧消息" }]);
  state.clearScreen();
  assert.equal(state.scheduleEntry, null);
});

function mountSchedule(t, entry) {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...ScheduleView, render: () => null }, { entry });
  t.after(() => app.unmount());
  return app.mount({}).$.setupState;
}

test("私人时段进入邀请只预填时间和核对时长，切换空间清空", async t => {
  const { state } = await mount(t);
  const save = t.mock.method(api, "saveActivity", async () => {});
  state.page = "schedule";
  state.prepareDinner({ start: "2027-05-03T19:00", minutes: 90, conflicts: [{ title: "个人安排" }] });
  await setImmediate();
  assert.equal(state.page, "together");
  assert.deepEqual(state.dinner, { start: "2027-05-03T19:00", minutes: 90 });
  assert.equal(save.mock.callCount(), 0);
  state.space = null;
  await setImmediate();
  assert.equal(state.dinner, null);
});

test("约饭邀请和改约只提交双方可见的活动字段", async t => {
  globalThis.window = new EventTarget();
  globalThis.document = new EventTarget();
  const start = "2099-01-01T23:30";
  const place = "测试餐厅";
  const rows = [];
  t.mock.method(api, "activities", async () => rows);
  t.mock.method(api, "scheduleList", async () => [{ title: "个人安排" }]);
  const save = t.mock.method(api, "saveActivity", async (_space, _id, payload) => {
    const row = { id: "one", revision: 1, inviter_id: 1, guest_id: 2, status: "pending", ...payload };
    rows.push(row);
    return row;
  });
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...DashboardView, render: () => null }, {
    page: "together", clock: Date.now(), me: { id: 1 }, space: { id: 7 },
    members: [{ user_id: 1 }, { user_id: 2 }], dinner: { start, minutes: 90 },
  });
  t.after(() => app.unmount());
  const state = app.mount({}).$.setupState;
  await setImmediate();
  assert.equal(state.screen, "form");
  assert.equal(state.checkMinutes, 90);
  assert.equal(save.mock.callCount(), 0);
  state.place = place;
  state.submit();
  await setImmediate();
  const proposal = { proposed_at: new Date(start).toISOString(), place };
  assert.deepEqual(save.mock.calls[0].arguments, [7, null, { ...proposal, scene: "dining", inviter_style: "cap" }]);
  state.compose("dining", state.active);
  state.checkMinutes = 120;
  state.time = "2099-01-02T18:00";
  state.submit();
  assert.deepEqual(save.mock.calls[1].arguments, [7, "one", {
    revision: 1, action: "revise", proposal: { proposed_at: new Date(state.time).toISOString(), place },
  }]);
});

test("约饭核对忽略迟到响应，隐藏清空详情，失败不会显示空闲", async t => {
  globalThis.window = new EventTarget();
  globalThis.document = new EventTarget();
  const pending = Promise.withResolvers();
  const check = t.mock.method(api, "checkDining", async () => ({ conflicts: [{ title: "新时段" }] }));
  check.mock.mockImplementationOnce(() => pending.promise);
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} });
  const app = renderer.createApp({ ...PrivateDiningCheck, render: () => null },
    { start: "2027-01-01T19:00", minutes: 60 });
  t.after(() => app.unmount());
  const state = app.mount({}).$.setupState;
  assert.equal(state.state, "loading");
  await state.check();
  assert.equal(check.mock.calls[0].arguments[1].aborted, true);
  pending.resolve({ conflicts: [] });
  await setImmediate();
  assert.deepEqual(state.matches, [{ title: "新时段" }]);
  state.expanded = true;
  document.hidden = true;
  document.dispatchEvent(new Event("visibilitychange"));
  assert.deepEqual(state.matches, []);
  assert.equal(state.expanded, false);
  check.mock.mockImplementationOnce(async () => { throw Error("断网"); });
  document.hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  await setImmediate();
  assert.equal(state.state, "failed");
  await state.check();
  assert.equal(state.state, "done");
});

test("手填和助理入口切换保留输入，清掉上种输入方式的提示", async t => {
  const state = mountSchedule(t, { mode: "draft", assistant: true });
  assert.equal(state.byAssistant, true);
  state.instruction = "每周日游泳";
  state.error = "还需要时间";
  state.switchInput(false);
  assert.equal(state.error, "");
  state.form.title = "游泳";
  state.switchInput(true);
  assert.equal(state.instruction, "每周日游泳");
  assert.equal(state.form.title, "游泳");
});

test("助理识别只展示草稿，确认中重复点击不会重复写入", async t => {
  const ticket = { draft_id: "d", change: { event: { title: "夜读", start: "2027-01-04T23:30" } } };
  t.mock.method(api, "scheduleAssistant", async () => ticket);
  const save = t.mock.method(api, "confirmSchedule", async () => ({ saved: true, start: "2027-01-04T23:30:00+08:00" }));
  t.mock.method(api, "scheduleList", async () => [ticket.change.event]);
  const state = mountSchedule(t, { mode: "draft", text: "日程指令" });
  await setImmediate();
  assert.deepEqual(state.draft, ticket);
  assert.equal(save.mock.callCount(), 0);
  await Promise.all([state.confirm(), state.confirm()]);
  assert.equal(save.mock.callCount(), 1);
  assert.equal(state.draft, null);
  assert.equal(state.mode, "list");
  assert.equal(state.rows[0].title, "夜读");
});

test("日程查阅忽略上一个七天窗口的迟到响应", async t => {
  const pending = Promise.withResolvers();
  const list = t.mock.method(api, "scheduleList", async () => [{ title: "本周" }]);
  list.mock.mockImplementationOnce(() => pending.promise);
  const state = mountSchedule(t, { mode: "list" });
  state.shift(7);
  await setImmediate();
  pending.resolve([{ title: "上周" }]);
  await setImmediate();
  assert.deepEqual(state.rows, [{ title: "本周" }]);
});
