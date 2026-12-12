import { reminders, visibleReminders } from "./reminders.js";

const DAY = 86400000;
const BASE = 60000000;

// 北京时间 09:00 对应 UTC 01:00。每个自然日最多一条，锁屏不含私人资料。
export function planDates(space, members, userId, dismissed, storage, now = Date.now()) {
  const plan = [];
  const first = Math.floor((now + 8 * 3600000) / DAY);
  for (let day = first; day < first + 366; day++) {
    const at = day * DAY + 3600000;
    if (at <= now) continue;
    const events = reminders(space, members, userId, at);
    if (!visibleReminders(events, dismissed, storage).length) continue;
    plan.push({
      id: BASE + day,
      title: "CoupleAI",
      body: "有重要日期即将到来，打开应用查看。",
      schedule: { at: new Date(at) },
    });
  }
  return plan;
}

// 串行执行，避免切换空间时旧请求最后完成。保留其他功能的通知。
export function dateQueue(plugin) {
  let tail = Promise.resolve();
  return (plan, enabled) => {
    const run = async () => {
      const { notifications } = await plugin.getPending();
      const wanted = new Set(plan.map(n => n.id));
      const pending = notifications.filter(n => n.id >= BASE && n.id < BASE + 100000);
      const allowed = enabled && (await plugin.checkPermissions()).display === "granted";
      const stale = pending.filter(n => !allowed || !wanted.has(n.id)).map(({id}) => ({id}));
      if (stale.length) await plugin.cancel({ notifications: stale });
      if (!allowed) return enabled ? "请在手机系统设置中允许通知。" : "";
      const missing = plan.filter(n => !pending.some(p => p.id === n.id));
      if (missing.length) await plugin.schedule({ notifications: missing });
      return plan.length ? "已安排 " + plan.length + " 次提醒" : "未来一年暂无待提醒日期";
    };
    const result = tail.then(run);
    tail = result.catch(() => {});
    return result;
  };
}
