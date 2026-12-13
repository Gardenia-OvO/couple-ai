import test from "node:test";
import assert from "node:assert/strict";
import { reminders, visibleReminders } from "../src/reminders.js";

const space = { id: 2, anniversary: "2020-01-01" };
const members = [{user_id: 1, birthday: "2000-02-29"}, {user_id: 3, display_name: "小雨", birthday: "2001-01-01"}];
const at = (iso, s = space, id = 1) => reminders(s, members, id, Date.parse(iso));
const tomorrow = at("2026-12-31T15:59Z");
const today = at("2026-12-31T16:00Z");

test("北京时间跨年，同时显示两个事件", () => {
  assert.deepEqual(tomorrow.map(x => x.text), ["明天是你们的纪念日", "明天是小雨的生日"]);
  assert.equal(today[0].text, "今天是你们的纪念日");
  assert.equal(at("2027-01-01T16:00Z").length, 0);
});
test("闰日只在闰年提醒", () => {
  assert.equal(at("2027-02-28").length, 0);
  assert.equal(at("2028-02-28")[0].text, "明天是你的生日");
});
test("非成员、空日期、未来日期和无效日期", () => {
  assert.deepEqual(at("2027-01-01", space, 8), []);
  for (const anniversary of ["", "2030-01-01", "2022-02-29", "bad"])
    assert.equal(at("2027-01-01", {id: 2, anniversary}).length, 1);
});
test("关闭只影响当前账号、空间和当天", () => {
  const saved = Object.fromEntries(tomorrow.map(x => [x.key, x.occurrence]));
  const visible = items => visibleReminders(items, {}, {getItem: k => saved[k]});
  assert.equal(visible(tomorrow).length, 0);
  assert.equal(visible(today).length, 2);
  assert.equal(visible(at("2026-12-31", space, 3)).length, 2);
  assert.equal(visible(at("2026-12-31", {...space, id: 9})).length, 2);
  assert.deepEqual(visibleReminders(tomorrow, saved, undefined), []);
  assert.deepEqual(visibleReminders(today, {}, undefined), today);
});

