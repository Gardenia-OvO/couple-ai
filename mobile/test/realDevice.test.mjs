import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { needsLocation, implicitLocation, androidLocation, createLocationResolver } from "../src/location.js";
import { routeChoices } from "../src/places.js";
import { parseReminder, scheduleOnce, clearOtherReminders } from "../src/once.js";

test("调试包也关闭原生桥日志，避免记录提醒正文和插件参数", () => {
  const config = JSON.parse(readFileSync(new URL("../capacitor.config.json", import.meta.url), "utf8"));
  for (const platform of ["android", "ios"]) {
    assert.equal(config[platform]?.loggingBehavior ?? config.loggingBehavior, "none");
  }
});

test("找店和用餐意图，无需附近二字", () => {
  for (const q of ["帮我推荐一家咖啡厅", "今晚吃什么？", "找个适合约会的餐厅", "我想喝咖啡", "推荐几家餐馆"]) assert.ok(needsLocation(q), q);
  for (const q of ["我喜欢咖啡", "推荐上海的餐厅", "不用定位，帮我找餐厅", "昨天去餐厅吃饭了"]) assert.equal(needsLocation(q), false);
});
test("地图选择保留经纬度顺序，按需转换百度坐标", () => {
  const point = { lat: 24.5, lng: 118.1, name: "A&B", coordType: "gcj02" };
  const [a,b,t] = routeChoices(point).map(r => new URL(r.url).searchParams);
  assert.equal(a.get("to"), "118.1,24.5,A&B");
  assert.equal(b.get("destination"), "24.5,118.1");
  assert.equal(t.get("tocoord"), "24.5,118.1");
  const converted = new URL(routeChoices({...point, coordType:"bd09ll"})[2].url);
  assert.ok(Math.abs(parseFloat(converted.searchParams.get("tocoord")) - 24.494) < 0.001);
  assert.deepEqual(routeChoices({}), []);
});
test("一次性提醒识别与确认时间", () => {
  const now = new Date(2026,11,31,23,58,20);
  const r = parseReminder("五分钟后提醒我喝水", now);
  assert.equal(r.instant, now.getTime()+300000);
  assert.equal(r.body, "喝水");
  assert.equal(parseReminder("帮我设置一个五分钟后的提醒", now).instant, r.instant);
  assert.equal(parseReminder("提醒我明天下午三点开会", now).time,"2027-01-01T15:00");
  assert.equal(parseReminder("提醒我喝水").time, "");
  assert.equal(parseReminder("怎么创建提醒"),null);
});
test("权限拒绝、时间过期、通知未入队均不误报成功", async () => {
  const draft = parseReminder("5分钟后提醒我喝水");
  const notifications = [{id:80000000}];
  const plugin = {requestPermissions:async()=>({display:"denied"}),getPending:async()=>({notifications}),cancel:async()=>{},schedule:async()=>{}};
  const active = () => true;
  await assert.rejects(scheduleOnce(plugin,draft,active),/允许/);
  await assert.rejects(scheduleOnce(plugin,{body:"测试",time:"2000-01-01T12:00"},active),/未来/);
  plugin.requestPermissions = async()=>({display:"granted"});
  await assert.rejects(scheduleOnce(plugin,draft,active),/确认/);
  plugin.schedule = async plan=>notifications.push(...plan.notifications);
  await scheduleOnce(plugin,draft,active);
  assert.equal(notifications[1].id,80000001);
  assert.equal(notifications[1].body,"喝水");
});


test("隐含找店意图单独确认，拒绝或指定区域不主动取坐标", () => {
  assert.equal(implicitLocation("今晚吃什么？"), true);
  assert.equal(implicitLocation("附近有什么好吃的？"), false);
  for (const text of ["不想让你知道我的详细位置，找附近咖啡店", "关掉定位，附近有哪些店", "推荐上海外滩附近甜品店"]) {
    assert.equal(needsLocation(text), false, text);
  }
});

test("百度坐标保留原值，腾讯和高德按各自顺序使用同一转换结果", () => {
  const p = {lat: 39.921336, lng: 116.410369, coordType: "bd09ll", name: "A,B&店"};
  const [a, b, t] = routeChoices(p).map(r => new URL(r.url).searchParams);
  assert.equal(b.get("destination"), "39.921336,116.410369");
  assert.equal(b.get("coord_type"), "bd09ll");
  const [lat, lng] = t.get("tocoord").split(",").map(Number);
  assert.ok(Math.abs(lat - 39.915) < 0.0001 && Math.abs(lng - 116.404) < 0.0001);
  assert.equal(a.get("to"), [lng, lat, "A，B&店"].join(","));
  for (const v of [null, {...p,coordType:"wgs84"}, {...p,lng:-180}]) assert.deepEqual(routeChoices(v), []);
});

test("中文分钟、跨年和不明确的提醒不被静默改期", () => {
  const now = new Date(2026, 11, 31, 9, 0);
  assert.equal(parseReminder("提醒我明天早上八点零五分起床", now).time, "2027-01-01T08:05");
  assert.equal(parseReminder("提醒我中午十一点吃饭", now).time, "2026-12-31T11:00");
  assert.equal(parseReminder("半小时后提醒我喝水", now).instant, +now + 1800000);
  for (const q of ["提醒我明天下午十三点回家", "提醒我下周一九点出门", "提醒我25:90开会", "提醒我九点和十点喝水", "提醒我十十分钟后出发", "提醒我晚上十二点睡觉"]) {
    assert.equal(parseReminder(q, now).time, "", q);
  }
});

test("拒绝权限时不重复弹窗，权限请求中切换账号不会排程", async () => {
  const draft = parseReminder("5分钟后提醒我喝水");
  let active = true;
  const plugin = { checkPermissions: async () => ({display:"denied"}) };
  await assert.rejects(scheduleOnce(plugin, draft, () => active, "a"), /允许/);
  plugin.checkPermissions = async () => ({display:"prompt"});
  plugin.requestPermissions = async () => { active = false; return {display:"granted"}; };
  await assert.rejects(scheduleOnce(plugin, draft, () => active, "a"), /账号/);
});

test("并发安排使用不同编号，切换空间只清理旧的一次性提醒", async () => {
  let pending = [{id:60000001}];
  const plugin = {
    checkPermissions: async () => ({display:"granted"}),
    getPending: async () => ({notifications:pending}),
    schedule: async plan => pending.push(...plan.notifications),
    cancel: async plan => { pending = pending.filter(n => !plan.notifications.some(x => x.id === n.id)); },
  };
  await Promise.all(["a","b"].map(key => scheduleOnce(plugin, parseReminder("5分钟后提醒我喝水"), () => true, key)));
  assert.deepEqual(pending.map(x=>x.id), [60000001,80000000,80000001]);
  await clearOtherReminders(plugin,"b");
  assert.deepEqual(pending.map(x=>x.id), [60000001,80000001]);
  await clearOtherReminders(plugin,"");
  assert.deepEqual(pending, [{id:60000001}]);
});

test("找店仅检查设备授权，明确拒绝时不定位", () => {
  assert.equal(needsLocation("今晚吃什么"), true);
  assert.equal(needsLocation("不使用我的定位，找附近公园"), false);
  assert.equal(needsLocation("附近公园"), true);
});

test("排程成功后才切换空间也必须回滚旧提醒", async () => {
  let active = true;
  let pending = [];
  const plugin = {
    checkPermissions: async () => ({display:"granted"}),
    getPending: async () => ({notifications: pending}),
    schedule: async plan => { active = false; pending = plan.notifications; },
    cancel: async plan => { assert.equal(plan.notifications[0].id, pending[0].id); pending = []; },
  };
  await assert.rejects(scheduleOnce(plugin, parseReminder("半小时后提醒我休息"), () => active, "old"));
  assert.deepEqual(pending, []);
});


test("仅首次找店申请授权，撤销后不能使用缓存或静默重新申请", async () => {
  let state = "prompt", requests = 0, stored;
  const permission = () => ({ location: state, coarseLocation: state });
  const geo = androidLocation({
    checkPermissions: permission,
    requestPermissions() { requests++; state = "granted"; return permission(); },
    async watchPosition(opts, done) { done({ coords: { latitude: 1, longitude: 2 } }); return "watch"; },
    async clearWatch() {},
  }, { getItem: () => stored, setItem: (_, value) => { stored = value; } });
  const resolver = createLocationResolver();
  assert.ok(await resolver.read(geo, "今晚吃什么"));
  assert.ok(await resolver.read(geo, "找咖啡馆"));
  state = "prompt";
  assert.equal(await resolver.read(geo, "附近餐厅"), null);
  state = "granted";
  assert.ok(await resolver.read(geo, "附近餐厅"));
  assert.equal(requests, 1);
});

test("一次性提醒使用独立的高重要性锁屏渠道并允许休眠唤醒", async () => {
  let channel, notifications = [];
  const plugin = {
    checkPermissions: async () => ({ display: "granted" }),
    createChannel: async c => { channel = c; },
    listChannels: async () => ({ channels: [channel] }),
    getPending: async () => ({ notifications }),
    schedule: async options => { notifications = options.notifications; },
  };
  await scheduleOnce(plugin, parseReminder("5分钟后提醒我喝水"), () => true, "test");
  assert.equal(channel.importance, 4);
  assert.equal(channel.visibility, 1);
  assert.equal(notifications[0].channelId, channel.id);
  assert.ok(notifications[0].schedule.allowWhileIdle);
  assert.ok(notifications[0].isExactNotification);
});
