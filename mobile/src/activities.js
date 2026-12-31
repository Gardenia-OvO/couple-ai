import { localMinute } from "./once.js";
import { moveDay } from "./schedules.js";

export function waitingId(plan) {
  return plan?.status === "pending" ? plan.confirmed_by ?? plan.proposer_id : null;
}

export function actor(plan) {
  const id = waitingId(plan);
  if (!id) return -1;
  const first = plan.inviter_style === "flower" ? 1 : 0;
  return id === plan.inviter_id ? first : 1 - first;
}

export function activityLabel(plan, myId, partner) {
  if (!plan) return "两个人的时间";
  if (plan.status === "agreed") return "两人已确认";
  const mine = waitingId(plan) === myId;
  if (plan.confirmed_by) return mine ? "等" + partner + "确认" : partner + "已确认，等你确认";
  if (plan.agreed_at) return mine ? "你提议了改约" : partner + "提议了改约";
  return mine ? "你发出的邀请" : partner + "在等你回应";
}

export function localStamp(iso) {
  const s = localMinute(new Date(iso));
  return s.slice(5, 10).replace("-", " 月 ") + " 日 " + s.slice(11);
}

// 按设备时区显示跨日安排。结束时间恰为零点时不计入次日。
export function agenda(rows, plans, day) {
  const next = moveDay(day, 1);
  const events = [];
  for (const item of rows) {
    const start = localMinute(new Date(item.start));
    const end = localMinute(new Date(item.end));
    if (start >= next || end <= day + "T00:00") continue;
    events.push({ key: item.id + ":" + item.original, title: item.title,
      time: start < day ? "跨日" : start.slice(11), icon: "today",
      note: end > next + "T00:00" ? "跨至次日" : "至 " + end.slice(11), start, item });
  }
  for (const plan of plans) {
    if (!plan.agreed_at) continue;
    const start = localMinute(new Date(plan.agreed_at));
    if (!start.startsWith(day)) continue;
    events.push({ key: plan.id, time: start.slice(11), start, plan, note: plan.agreed_place });
  }
  return events.sort((a, b) => a.start.localeCompare(b.start));
}
