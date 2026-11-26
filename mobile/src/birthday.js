// 生日「年 / 月 / 日」三个下拉的规则。
//
// 后端的约定（app/services/profile_service.py）只有两条：
//   · 空串表示没填；
//   · 否则必须是合法的 YYYY-MM-DD，且不能是未来。
// 所以这里要保证：选不齐 → 空串；选得齐 → 后端一定收得下的日期。
//
// `today` 一律由调用方传进来（默认取现在），测试里就能钉死在某一天，
// 不会因为跑测试那天正好是 2 月 29 日就变红。

export const EARLIEST_YEAR = 1900;

export function currentParts(today = new Date()) {
  return {
    year: today.getFullYear(),
    month: today.getMonth() + 1,
    day: today.getDate(),
  };
}

/** 这个月有几天：闰年二月 29 天，其余看日历 */
export function daysInMonth(year, month) {
  if (!year || !month) return 31;
  return new Date(year, month, 0).getDate();
}

function range(from, to) {
  const out = [];
  for (let value = from; value <= to; value += 1) out.push(value);
  return out;
}

/**
 * 年份倒序：出生年通常离今年很远，正序的话每次都要翻到最后。
 * 今年出生（刚出生就注册）也允许，所以从今年开始。
 */
export function yearOptions(today = new Date()) {
  const { year } = currentParts(today);
  return range(EARLIEST_YEAR, year).reverse();
}

/**
 * 月份：今年只给到本月。
 * 不限制的话，现在 3 月也能选 12 月，存下去后端回一句「生日不能是未来」，
 * 用户却在表单里找不到自己错在哪。
 */
export function monthOptions(year, today = new Date()) {
  const now = currentParts(today);
  if (Number(year) !== now.year) return range(1, 12);
  return range(1, now.month);
}

/** 日：今年本月只给到今天；其余月份给满（闰年按 year 算） */
export function dayOptions(year, month, today = new Date()) {
  const now = currentParts(today);
  const last = daysInMonth(Number(year), Number(month));
  const isThisMonth = Number(year) === now.year && Number(month) === now.month;
  return range(1, Math.min(last, isThisMonth ? now.day : last));
}

/** 换年月以后，原来的「31 日」可能不存在了：夹到当月最后一天 */
export function clampDay(day, year, month, today = new Date()) {
  const options = dayOptions(year, month, today);
  if (!day) return "";
  return options.includes(Number(day)) ? String(day) : String(options[options.length - 1]);
}

function pad2(value) {
  return String(value).padStart(2, "0");
}

/** 三个都选了才拼日期；差一个就返回空串（保存时前端会拦下来提示） */
export function composeBirthday({ year, month, day }) {
  if (!year || !month || !day) return "";
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

/** "YYYY-MM-DD" → 三个下拉的字符串值；空值或脏数据 → 三个空 */
export function splitBirthday(value) {
  const matched = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
  if (!matched) return { year: "", month: "", day: "" };
  return {
    year: String(Number(matched[1])),
    month: String(Number(matched[2])),
    day: String(Number(matched[3])),
  };
}

/** 只选了一部分（比如只挑了年）——界面要提示「这样保存会丢」 */
export function isPartial({ year, month, day }) {
  const picked = [year, month, day].filter(Boolean).length;
  return picked > 0 && picked < 3;
}
