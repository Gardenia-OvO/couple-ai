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

export function timeZoneLabel(time) {
  const date = time ? new Date(time) : new Date();
  if (!Number.isFinite(+date)) return "";
  const offset = -date.getTimezoneOffset();
  const two = n => String(Math.floor(n)).padStart(2, "0");
  return "UTC" + (offset < 0 ? "-" : "+") + two(Math.abs(offset) / 60) + ":" + two(Math.abs(offset) % 60);
}

function owned(notification, owner) {
  return Boolean(owner && isOnce(notification) && notification.extra?.owner === owner);
}

// 系统通知队列是本机排程的依据。重新进入时只读回，不从服务端重复发通知。
export function pendingOnce(plugin, owner) {
  return serial(async () => {
    const { notifications } = await plugin.getPending();
    return notifications.filter(n => owned(n, owner)).map(n => ({
      id: n.id, body: n.body, requestId: n.extra.requestId,
      at: new Date(n.extra.at ?? n.schedule?.at).getTime(),
    // Android 可能保留已送达的记录直到用户点开通知。旧版无有效时间时仍允许手工取消。
    })).filter(item => !Number.isFinite(item.at) || item.at > Date.now())
      .sort((a, b) => a.at - b.at);
  });
}

export function cancelOnce(plugin, item, active, owner) {
  return serial(async () => {
    const { notifications } = await plugin.getPending();
    // 通知编号可复用，不能凭上一次渲染的编号直接取消。
    const current = notifications.find(n => n.id === item.id && owned(n, owner));
    if (!active() || !current || current.body !== item.body ||
        current.extra.requestId !== item.requestId ||
        !Object.is(new Date(current.extra.at ?? current.schedule?.at).getTime(), item.at)) return false;
    await plugin.cancel({ notifications: [{ id: item.id }] });
    const saved = await plugin.getPending();
    if (saved.notifications.some(n => n.id === item.id)) throw Error("取消未生效，请重试。");
    return true;
  });
}

export function scheduleOnce(plugin, draft, active, owner, activity = null) {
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
    if (permission?.display !== "granted") throw Error("请在手机设置中允许 InSync 发送通知。");
    check();
    // 独立高重要性渠道，避免沿用已被系统固定为静默的默认渠道。
    let channelId = "couple_once_v2";
    if (plugin.createChannel && draft.platform !== "ios") {
      try {
      await plugin.createChannel({
        id: channelId, name: "一次性提醒", importance: 4,
        visibility: 1, vibration: true, lights: true,
      });
      const channels = await plugin.listChannels();
      const channel = channels.channels.find(c => c.id === channelId);
      if (!channel || channel.importance === 0)
        throw Error("请在手机通知设置中开启「一次性提醒」。");
      } catch (error) {
        if (error.code !== "UNAVAILABLE") throw error;
        channelId = undefined;
      }
    }
    check();
    const { notifications } = await plugin.getPending();
    check();
    if (activity) {
      const duplicate = notifications.some(n => owned(n, owner) && n.extra.requestId &&
        n.extra.at === +at && n.body === body);
      if (duplicate) return;
      const result = await activity.confirm({
        request_id: draft.requestId, confirmed: true, body,
        trigger_at: draft.time + ":00" + timeZoneLabel(draft.time).slice(3),
      });
      check();
      if (!["confirmed", "failed", "scheduled"].includes(result.status))
        throw Error("这条提醒已经结束，请重新选择。");
    }
    const used = new Set(notifications.map(n => n.id));
    let id = BASE;
    while (used.has(id)) id++;
    if (!isOnce({ id })) throw Error("待发送提醒数量已达上限。");
    check();
    try {
      const result = await plugin.schedule({ notifications: [{
        id, channelId, isExactNotification: true, title: "InSync 提醒", body,
        extra: { owner, at: +at, ...(activity ? { requestId: draft.requestId } : {}) },
        schedule: { at, allowWhileIdle: true },
      }] });
      const saved = await plugin.getPending();
      if (!active() || !saved.notifications.some(n => n.id === id))
        throw Error("未能确认提醒已保存，请检查系统通知设置。");
      activity?.report("scheduled");
      return result?.warning?.code === "OS-PLUG-LNOT-0017";
    } catch (e) {
      if (active()) activity?.report("failed");
      await plugin.cancel({ notifications: [{ id }] });
      throw e;
    }
  });
}
