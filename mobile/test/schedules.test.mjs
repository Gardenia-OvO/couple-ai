import test from "node:test";
import assert from "node:assert/strict";
import { moveDay, asEvent, asTarget, ruleLabel, slotLabel, scheduleIntent, timedDinner } from "../src/schedules.js";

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
