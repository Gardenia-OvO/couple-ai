// 只补报状态，不重建通知。一个请求只保留最新回执，不保存正文、时间或令牌。
const final = new Set(["cancelled", "received"]);
const valid = new Set(["scheduled", "failed", ...final]);
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;

export function receiptQueue(storage, send, notice) {
  let current;
  function persist(q) {
    try {
      if (!storage) throw Error();
      if (q.items.size) storage.setItem(q.key, JSON.stringify([...q.items]));
      else storage.removeItem(q.key);
      q.volatile = false;
    } catch {
      q.volatile = true;
    }
  }

  function activate(server, owner, spaceId) {
    clearTimeout(current?.timer);
    current = null;
    notice("");
    if (!owner || !spaceId) return;
    const key = "activity-receipts:" + JSON.stringify([server, owner, spaceId]);
    const items = new Map();
    try {
      for (const [id, state] of JSON.parse(storage?.getItem(key) || "[]")) {
        if (uuid.test(id) && valid.has(state)) items.set(id, state);
      }
    } catch {
      notice("无法读取本机回执，请以本机待提醒列表为准。");
    }
    current = { key, items, spaceId, delay: 5000 };
    return flush();
  }

  async function flush() {
    const q = current;
    if (!q || q.busy || !q.items.size) return;
    clearTimeout(q.timer);
    q.busy = true;
    try {
      for (const [id, state] of [...q.items]) {
        if (current !== q) return;
        if (q.items.get(id) !== state) continue;
        try {
          await send(q.spaceId, id, state);
        } catch (error) {
          if (current !== q) return;
          // 网络故障和限流保留待重试。已离开空间或记录已删除时不继续上报。
          if (![400, 403, 404, 409, 422].includes(error?.status)) break;
          q.refused = true;
        }
        if (current !== q) return;
        if (q.items.get(id) === state) q.items.delete(id);
        persist(q);
      }
    } finally {
      q.busy = false;
      if (current === q) {
        if (q.items.size) {
          notice(q.volatile ? "回执暂未保存，请保持应用打开等待重试。" : "设备回执待同步，将自动重试。");
          q.timer = setTimeout(flush, q.delay);
          q.delay = Math.min(q.delay * 2, 60000);
        } else {
          q.delay = 5000;
          notice(q.refused ? "部分回执未被接受，请以本机待提醒列表为准。" : "");
          q.refused = false;
        }
      }
    }
  }

  function report(id, state) {
    const q = current;
    if (!q || !uuid.test(id) || !valid.has(state) || final.has(q.items.get(id))) return;
    q.items.set(id, state);
    persist(q);
    return flush();
  }

  return { activate, report, flush };
}
