// 与后端倒计时一致：北京时间，闰日只在闰年出现。
export function reminders(space, members, userId, now = Date.now()) {
  if (!space?.id || !userId || !members.some(m => m.user_id === userId)) return [];
  const events = [
    ["anniversary", space.anniversary, "你们的纪念日"],
    ...members.map(m => [
      "birthday-" + m.user_id, m.birthday,
      m.user_id === userId ? "你的生日" : (m.display_name || m.username) + "的生日",
    ]),
  ];
  const result = [];
  for (const [offset, when] of ["今天", "明天"].entries()) {
    const date = new Date(now + (8 + offset * 24) * 3600000).toISOString().slice(0, 10);
    for (const [id, start, label] of events) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(start) || !Number.isFinite(Date.parse(start)) || start > date ||
          start.slice(4) !== date.slice(4) ||
          new Date(start).toISOString().slice(0, 10) !== start) continue;
      result.push({
        key: ["couple-reminder", userId, space.id, id].join(":"),
        occurrence: date + ":" + offset,
        text: when + "是" + label,
      });
    }
  }
  return result;
}

export function visibleReminders(items, dismissed, storage) {
  return items.filter(({key, occurrence}) => {
    if (dismissed[key] === occurrence) return false;
    try { return storage.getItem(key) !== occurrence; }
    catch { return true; }
  });
}
