import test from "node:test";
import assert from "node:assert/strict";
import { localMinute, timeZoneLabel, scheduleOnce, pendingOnce, cancelOnce } from "../src/once.js";

function setup() {
  const device = {
    rows: [{ id: 60000001 }, { id: 80000000, extra: { owner: "other" } }],
    async checkPermissions() { return { display: "granted" }; },
    async getPending() { return { notifications: structuredClone(this.rows) }; },
    async schedule({ notifications }) { this.rows.push(...notifications); },
    async cancel({ notifications }) { this.rows = this.rows.filter(n => n.id !== notifications[0].id); },
  };
  const draft = { requestId: "event", body: "出发去测试餐厅", time: localMinute(new Date(Date.now() + 3600000)) };
  const log = [];
  const activity = {
    async confirm(data) { log.push(data); return { status: "confirmed" }; },
    report(status) { log.push(status); },
  };
  const save = () => scheduleOnce(device, draft, () => true, "me", activity);
  return { device, draft, log, activity, save };
}

test("同一出发安排只确认一次，携带偏移，重启后从系统恢复并单独取消", async () => {
  const { device, draft, log, save } = setup();
  assert.equal(log.length, 0);
  await Promise.all([save(), save()]);
  assert.equal(log.length, 2);
  assert.equal(log[0].confirmed, true);
  assert.equal(log[0].request_id, draft.requestId);
  assert.equal(Date.parse(log[0].trigger_at), Date.parse(draft.time));
  assert.match(timeZoneLabel(draft.time), /^UTC[+-]\d\d:\d\d$/);
  assert.equal(log[1], "scheduled");
  const restarted = setup().device;
  restarted.rows = JSON.parse(JSON.stringify(device.rows));
  const items = await pendingOnce(restarted, "me");
  assert.equal(items.length, 1);
  assert.equal(items[0].at, Date.parse(draft.time));
  assert.equal(await cancelOnce(restarted, items[0], () => true, "me"), true);
  assert.equal(await cancelOnce(restarted, items[0], () => true, "me"), false);
  assert.deepEqual(restarted.rows.map(n => n.id), [60000001, 80000000]);
});

test("同一编号已复用或身份改变时不误删", async () => {
  const { device, save } = setup();
  await save();
  const [old] = await pendingOnce(device, "me");
  assert.equal(await cancelOnce(device, old, () => false, "me"), false);
  device.rows.at(-1).extra.requestId = "another";
  assert.equal(await cancelOnce(device, old, () => true, "me"), false);
  assert.equal(device.rows.length, 3);
});

test("Android 仍返回已到时的通知时，不再列为待提醒，也不清掉通知栏", async () => {
  const { device, save } = setup();
  await save();
  device.rows.at(-1).extra.at = Date.now() - 100;
  assert.deepEqual(await pendingOnce(device, "me"), []);
  assert.equal(device.rows.length, 3);
});

test("授权拒绝、服务器拒绝或确认过程中切换账号时不安排通知", async () => {
  const { device, log, save, activity, draft } = setup();
  device.checkPermissions = async () => ({ display: "denied" });
  await assert.rejects(save(), /通知/);
  assert.deepEqual(log, []);
  device.checkPermissions = async () => ({ display: "granted" });
  activity.confirm = async () => ({ status: "cancelled" });
  await assert.rejects(save(), /结束/);
  let active = true;
  activity.confirm = async () => { active = false; return { status: "confirmed" }; };
  await assert.rejects(scheduleOnce(device, draft, () => active, "me", activity), /切换/);
  assert.equal(device.rows.length, 2);
});

test("通知排程失败只回报失败，不误报送达", async () => {
  const { device, log, save } = setup();
  device.schedule = async () => { throw Error("offline"); };
  await assert.rejects(save(), /offline/);
  assert.equal(log[1], "failed");
  assert.equal(device.rows.length, 2);
});
