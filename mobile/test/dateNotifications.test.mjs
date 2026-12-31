import test from "node:test";
import assert from "node:assert/strict";
import { dateQueue, planDates } from "../src/dateNotifications.js";

const members = [{user_id: 1, birthday: "2001-01-01", display_name: "秘密"}];
const space = {id: 2, anniversary: "2020-01-01"};
const plan = (at, dismissed = {}) => planDates(space, members, 1, dismissed, null, Date.parse(at));
const dates = plan("2026-12-31T00:59Z");

test("同日合并、北京时间九点、锁屏无姓名和事件详情", () => {
  assert.deepEqual(dates.slice(0, 2).map(n => n.schedule.at.toISOString()),
    ["2026-12-31T01:00:00.000Z", "2027-01-01T01:00:00.000Z"]);
  assert.doesNotMatch(JSON.stringify(dates), /秘密|生日|纪念日/);
  assert.equal(dates[0].title, "InSync");
  assert.equal(plan("2026-12-31T01:00Z")[0].id, dates[1].id);
});
test("当天关闭保留次日提醒", () => {
  const items = plan("2026-12-31T00:59Z", {
    "couple-reminder:1:2:birthday-1": "2027-01-01:1",
    "couple-reminder:1:2:anniversary": "2027-01-01:1",
  });
  assert.deepEqual(items, dates.slice(1));
});
function fake() {
  return {
    pending: [{id: 42}], calls: 0, display: "granted",
    async getPending() { return {notifications: this.pending}; },
    async checkPermissions() { return {display: this.display}; },
    async schedule({notifications}) { this.calls++; this.pending.push(...notifications); },
    async cancel({notifications}) {
      this.pending = this.pending.filter(n => !notifications.some(item => item.id === n.id));
    },
  };
}
test("重复刷新不重复排程，退出清理且不碰其他通知", async () => {
  const api = fake(), sync = dateQueue(api);
  await Promise.all([sync(dates,true), sync(dates,true), sync([],false)]);
  assert.equal(api.calls, 1);
  assert.deepEqual(api.pending, [{id:42}]);
});
test("切换空间、撤回权限与重试", async () => {
  const api = fake(), sync = dateQueue(api);
  await sync(dates,true);
  await sync(dates.slice(1),true);
  assert.deepEqual(api.pending, [{id:42}, ...dates.slice(1)]);
  api.display = "denied";
  assert.match(await sync(dates,true), /允许通知/);
  assert.deepEqual(api.pending, [{id:42}]);
  api.display = "granted";
  const original = api.getPending;
  api.getPending = async () => { throw Error("offline"); };
  await assert.rejects(sync(dates,true));
  api.getPending = original;
  await sync(dates,true);
  assert.deepEqual(api.pending, [{id:42}, ...dates]);
});
