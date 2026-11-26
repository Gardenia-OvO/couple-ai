// 生日三个下拉的规则：闰年、月末夹取、未来日期不给出、只选一半算没填。
//
// 日期钉在 2026-11-26 这一天：规则里「今年只到本月 / 今天」的分支要拿它当基准，
// 跟着真实时间走的话，跨月那天测试会莫名其妙变红。

import assert from "node:assert/strict";
import test from "node:test";

import {
  clampDay,
  composeBirthday,
  dayOptions,
  daysInMonth,
  isPartial,
  monthOptions,
  splitBirthday,
  yearOptions,
} from "../src/birthday.js";

const TODAY = new Date(2026, 10, 26); // 2026-11-26

test("daysInMonth：闰年二月 29 天，平年 28 天", () => {
  assert.equal(daysInMonth(2024, 2), 29);
  assert.equal(daysInMonth(2001, 2), 28);
  assert.equal(daysInMonth(2026, 2), 28);
  assert.equal(daysInMonth(2024, 4), 30);
  assert.equal(daysInMonth(2024, 12), 31);
});

test("yearOptions：今年打头、倒序、到 1900 为止", () => {
  const years = yearOptions(TODAY);
  assert.equal(years[0], 2026);
  assert.equal(years[years.length - 1], 1900);
  assert.equal(years.length, 2026 - 1900 + 1);
  for (let i = 1; i < years.length; i += 1) assert.equal(years[i], years[i - 1] - 1);
});

test("monthOptions：今年只到本月，往年给满 12 个月", () => {
  assert.deepEqual(monthOptions(2026, TODAY), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  assert.equal(monthOptions(2000, TODAY).length, 12);
  assert.equal(monthOptions("", TODAY).length, 12); // 还没选年
});

test("dayOptions：今年本月只到今天，闰年二月按年算", () => {
  assert.equal(dayOptions(2026, 11, TODAY).length, 26);
  assert.equal(dayOptions(2026, 11, TODAY).at(-1), 26);
  assert.equal(dayOptions(2024, 2, TODAY).at(-1), 29);
  assert.equal(dayOptions(2025, 2, TODAY).at(-1), 28);
  assert.equal(dayOptions(2025, 12, TODAY).at(-1), 31);
  assert.equal(dayOptions(2000, 1, TODAY).at(-1), 31);
});

test("clampDay：换到天数更少的月份时，日夹到当月最后一天", () => {
  assert.equal(clampDay("31", 2024, 2, TODAY), "29");
  assert.equal(clampDay("31", 2025, 4, TODAY), "30");
  assert.equal(clampDay("31", 2026, 11, TODAY), "26"); // 今年本月只能到今天
  assert.equal(clampDay("5", 2024, 2, TODAY), "5"); // 合法就不动
  assert.equal(clampDay("", 2024, 2, TODAY), ""); // 没选就还是没选
});

test("composeBirthday：三个都选齐才拼成 YYYY-MM-DD", () => {
  assert.equal(composeBirthday({ year: "2000", month: "5", day: "31" }), "2000-05-31");
  assert.equal(composeBirthday({ year: "1998", month: "3", day: "7" }), "1998-03-07");
  assert.equal(composeBirthday({ year: "2000", month: "5", day: "" }), "");
  assert.equal(composeBirthday({ year: "", month: "", day: "" }), "");
});

test("splitBirthday：后端存的日期回填成三个下拉的值", () => {
  assert.deepEqual(splitBirthday("1998-03-07"), { year: "1998", month: "3", day: "7" });
  assert.deepEqual(splitBirthday("2000-01-01"), { year: "2000", month: "1", day: "1" });
  assert.deepEqual(splitBirthday(""), { year: "", month: "", day: "" });
  assert.deepEqual(splitBirthday("1998-3-7"), { year: "", month: "", day: "" }); // 脏数据当没填
  assert.deepEqual(splitBirthday(undefined), { year: "", month: "", day: "" });
});

test("isPartial：只选了一半要提示（保存时会被拦）", () => {
  assert.equal(isPartial({ year: "2000", month: "", day: "" }), true);
  assert.equal(isPartial({ year: "2000", month: "5", day: "" }), true);
  assert.equal(isPartial({ year: "2000", month: "5", day: "31" }), false);
  assert.equal(isPartial({ year: "", month: "", day: "" }), false); // 完全不填是合法的
});
