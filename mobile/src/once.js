const digits = "零一二三四五六七八九";
function number(raw) {
  if (/^\d+$/.test(raw)) return Number(raw);
  const value = raw.replaceAll("两", "二");
  if (value.length === 1 && digits.includes(value)) return digits.indexOf(value);
  if (/^零[一二三四五六七八九]$/.test(value)) return digits.indexOf(value[1]);
  if (!/^[一二三四五六七八九]?十[一二三四五六七八九]?$/.test(value)) return NaN;
  const [tens, ones] = value.split("十");
  return (tens ? digits.indexOf(tens) : 1) * 10 + (ones ? digits.indexOf(ones) : 0);
}

export function localMinute(at) {
  return new Date(at.getTime() - at.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

const relative = /(?<![.\d负零一二两三四五六七八九十百-])(半|[零一二两三四五六七八九十\d]+)个?(分钟|小时|分)(?:之)?后/g;
const clock = /(今天|明天|后天|今晚|明晚)?\s*(上午|早上|凌晨|中午|晚上|下午)?\s*([零一二两三四五六七八九十\d]+)(点|:|：)(半|[零一二两三四五六七八九十\d]+)?分?/g;

// 不确定日期、重复指令或多个时间时保留原文，由用户填写时间。
export function parseReminder(text, now = new Date()) {
  if (!/提醒/.test(text) || /不要|别提醒|不用|取消|关闭|删除|修改|每天|每周|每月|为什么|怎么|如何/.test(text)) return null;
  const offsets = [...text.matchAll(relative)];
  const clocks = [...text.matchAll(clock)];
  const match = offsets[0] || clocks[0];
  const command = (match ? text.replace(match[0], "").replace(/的提醒/, "提醒") : text).trim();
  const intent = command.match(/^(?:请|帮我|给我|麻烦|设置|创建|新建|添加|一个|个|一下|定|设|\s)*(?:提醒我|提醒一下我|提醒)(?:一下)?[，,:：\s]*(.*)$/);
  if (!intent) return null;
  let at = null;
  const ambiguous = offsets.length + clocks.length !== 1 ||
    /今天|明天|后天|明晚|今晚|星期|周[一二三四五六日天末]|\d+[年月日号/-]|刻钟?|小时|分钟|[:：]\d/.test(command);
  if (!ambiguous && offsets.length) {
    const [, raw, unit] = match;
    const n = raw === "半" && unit === "小时" ? 0.5 : number(raw);
    if (n > 0 && n < 100000) at = new Date(now.getTime() + n * (unit === "小时" ? 3600000 : 60000));
  } else if (!ambiguous && clocks.length) {
    const [, day, period, hour, sep, minute] = match;
    let h = number(hour);
    const m = minute === "半" ? 30 : number(minute || "0");
    const evening = /晚|下午/.test(match[0]);
    const valid = (sep === "点" || /^\d{2}$/.test(minute)) &&
      !(day?.endsWith("晚") && period) && (!period && !evening || h >= 1 && h <= 12) &&
      (period !== "中午" || [11, 12, 1, 2].includes(h));
    if ((evening && h < 12) || (period === "中午" && h <= 2)) h += 12;
    if (h === 12 && /凌晨|上午/.test(period)) h = 0;
    if (valid && !(evening && h === 12) && h >= 0 && h < 24 && m >= 0 && m < 60) {
      const date = new Date(now);
      date.setDate(date.getDate() + ({ 明天: 1, 明晚: 1, 后天: 2 }[day] || 0));
      date.setHours(h, m, 0, 0);
      if (date.getHours() === h && date.getMinutes() === m) at = date;
    }
  }
  const body = !at && match ? text.trim() : intent[1].trim();
  return { body, time: at ? localMinute(at) : "", instant: at?.getTime() };
}

const BASE = 80000000;
const isOnce = n => n.id >= BASE && n.id < BASE + 1000000;
let queue = Promise.resolve();
function serial(run) {
  const result = queue.then(run);
  queue = result.catch(() => {});
  return result;
}

export function clearOtherReminders(plugin, owner) {
  return serial(async () => {
    const { notifications } = await plugin.getPending();
    const stale = notifications.filter(n => isOnce(n) && (!owner || n.extra?.owner !== owner));
    if (stale.length) await plugin.cancel({ notifications: stale.map(({ id }) => ({ id })) });
    if (plugin.getDeliveredNotifications) {
      const delivered = await plugin.getDeliveredNotifications();
      const old = delivered.notifications.filter(isOnce);
      if (old.length) await plugin.removeDeliveredNotifications({ notifications: old });
    }
  });
}

export function scheduleOnce(plugin, draft, active, owner) {
  return serial(async () => {
    const body = draft.body.trim();
    const at = new Date(draft.time);
    if (!body || body.length > 150 || !Number.isFinite(+at) || localMinute(at) !== draft.time)
      throw Error("请填写有效内容和未来时间。");
    if (draft.instant && localMinute(new Date(draft.instant)) === draft.time) at.setTime(draft.instant);
    function check() {
      if (!active()) throw Error("账号或空间已切换。");
      if (+at <= Date.now()) throw Error("请选择未来时间。");
    }
    check();
    let permission = await plugin.checkPermissions?.();
    check();
    if (!permission || permission.display?.startsWith("prompt")) permission = await plugin.requestPermissions();
    if (permission?.display !== "granted") throw Error("请在手机设置中允许 CoupleAI 发送通知。");
    check();
    const { notifications } = await plugin.getPending();
    const used = new Set(notifications.map(n => n.id));
    let id = BASE;
    while (used.has(id)) id++;
    if (!isOnce({ id })) throw Error("待发送提醒数量已达上限。");
    check();
    try {
      await plugin.schedule({ notifications: [{
        id, title: "CoupleAI 提醒", body, extra: { owner }, schedule: { at, allowWhileIdle: true },
      }] });
      const saved = await plugin.getPending();
      if (!active() || !saved.notifications.some(n => n.id === id))
        throw Error("未能确认提醒已保存，请检查系统通知设置。");
    } catch (e) {
      await plugin.cancel({ notifications: [{ id }] });
      throw e;
    }
  });
}
