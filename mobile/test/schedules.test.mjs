import test from "node:test";
import assert from "node:assert/strict";
import { moveDay, asEvent, asTarget, ruleLabel, slotLabel, scheduleIntent, timedDinner, diningWindow, diningRange } from "../src/schedules.js";

test("表单时间和已有邀请按同一时刻核对，跨日按设备日期展示", () => {
  const stamp = "2027-01-04T23:30";
  const slot = diningWindow(stamp, 90);
  assert.deepEqual(slot, diningWindow(new Date(stamp).toISOString(), 90));
  assert.equal(diningRange(slot), "23:30 – 次日 01:00");
  assert.equal(diningRange(diningWindow(stamp, 1500)), "23:30 – 2027-01-06 00:30");
  assert.equal(diningWindow("", 60), null);
  assert.equal(diningWindow("2027-02-30T10:00", 60), null);
  assert.equal(diningWindow(stamp, 0), null);
});

test("跨越夏令时跳时的约饭按实际分钟数核对", () => {
  assert.deepEqual(diningWindow("2027-03-14T01:30:00-05:00", 60),
    { start: "2027-03-14T06:30", end: "2027-03-14T07:30", zone: "UTC" });
});

test("明确日程指令先去草稿，不影响普通找店或已有提醒", () => {
  for (const text of ["日程 明天开会", "帮我新建私人日程 每周一上课", "请把周三上课记到日程"]) {
    assert.equal(scheduleIntent(text), "draft");
  }
  assert.equal(scheduleIntent("约饭 2027-01-01 18:00-19:00"), "dining");
  assert.equal(scheduleIntent("帮我找家餐厅"), "");
  assert.equal(scheduleIntent("提醒我明天早上8点开会"), "");
  assert.equal(timedDinner("明天18:30到19:30一起吃饭"), true);
  assert.equal(timedDinner("明天去哪吃饭"), false);
});

test("只改本次保留原始日期和版本，展示按原时区，跨日显示两天", () => {
  const row = {
    id: "one", revision: 3, original: "2027-01-06", title: "模拟",
    start: "2027-02-03T23:30:00-05:00", end: "2027-02-04T00:40:00-05:00",
    zone: "America/New_York", frequency: "weekly", interval: 2, until: "2027-02-28",
  };
  assert.equal(asEvent(row).start, "2027-02-03T23:30");
  assert.equal(asEvent(row).frequency, "once");
  assert.deepEqual(asTarget(row, true), { id: "one", revision: 3, original: "2027-01-06" });
  assert.equal(asTarget(row, false).original, null);
  assert.equal(ruleLabel(row), "每 2 周 · 至 2027-02-28");
  assert.equal(slotLabel(row), "2027-02-03 23:30 – 2027-02-04 00:40 · America/New_York");
  assert.equal(moveDay("2028-03-01", -1), "2028-02-29");
});
