import { localMinute } from "./once.js";

export const deviceZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
export const today = () => localMinute(new Date()).slice(0, 10);

export function moveDay(day, count) {
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function scheduleIntent(text) {
  if (/^(?:请|帮我|给我|新建|创建|添加|安排|记个|记下|一个|私人|\s)*日程/.test(text)
      || /(?:加入|添加到|记入|记到)(?:我的)?(?:私人)?日程[。！]?$/.test(text)) return "draft";
  if (/^(?:请)?帮我(?:安排|记下|添加)/.test(text) && /每天|每周|今天|明天|后天|下周|\d{4}-\d\d-\d\d/.test(text)
      && /\d{1,2}(?:点|[:：]\d{2})/.test(text) && !/约饭|吃饭|餐厅|提醒/.test(text)) return "draft";
  if (/^(?:帮我|请|检查|查一下|看看|核对|\s)*约饭(?:时间|时段|冲突|检查|[：:\s])/.test(text)) return "dining";
  return "";
}

export function timedDinner(text) {
  return /(约饭|一起吃|晚餐|午餐|晚饭|午饭|吃饭|餐厅|饭店)/.test(text)
    && /\d{1,2}(?:点|[:：]\d{2})/.test(text);
}

export function ruleLabel(event) {
  if (event.frequency === "once") return "单次";
  const unit = event.frequency === "weekly" ? "周" : "天";
  const rule = event.interval === 1 ? "每" + unit : "每 " + event.interval + " " + unit;
  return rule + (event.until ? " · 至 " + event.until : " · 不限期");
}

export function asEvent(row) {
  return {
    title: row.title, zone: row.zone, start: row.start.slice(0, 16), end: row.end.slice(0, 16),
    frequency: "once", interval: 1, until: null,
  };
}

export function asTarget(row, single) {
  return { id: row.id, revision: row.revision, original: single ? row.original : null };
}

export function slotLabel(row) {
  const from = row.start.slice(0, 16).replace("T", " ");
  const to = row.end.slice(row.start.slice(0, 10) === row.end.slice(0, 10) ? 11 : 0, 16).replace("T", " ");
  return from + " – " + to + " · " + row.zone;
}

// 双人活动只约定见面时刻。检查时长由本人在本机选择，不写入活动。
// 已有方案传带偏移的时间，新建表单传设备当地时间。用绝对时间加时长，跨日和夏令时不截断。
export function diningWindow(value, minutes) {
  if (!value || !Number.isInteger(minutes) || minutes <= 0) return null;
  const at = new Date(value);
  if (!Number.isFinite(+at)) return null;
  if (value.length === 16 && localMinute(at) !== value) return null;
  const until = new Date(+at + minutes * 60000);
  if (!Number.isFinite(+until) || at.getUTCFullYear() < 1900 || until.getUTCFullYear() > 9997) return null;
  return { zone: "UTC", start: at.toISOString().slice(0, 16), end: until.toISOString().slice(0, 16) };
}

export function diningRange(slot) {
  const from = localMinute(new Date(slot.start + "Z"));
  const to = localMinute(new Date(slot.end + "Z"));
  const day = from.slice(0, 10);
  const endDay = to.slice(0, 10);
  const prefix = day === endDay ? "" : moveDay(day, 1) === endDay ? "次日 " : endDay + " ";
  return from.slice(11) + " – " + prefix + to.slice(11);
}
