// 「这条消息是谁说的」——只有纯函数，方便用 node --test 直接测。
//
// 为什么单独一个文件：这件事看着简单（比一下 id），但边界不少——
// AI 的消息没有发送者、旧数据没有发送者、花名册可能还没加载完。
// 混在 App.vue 里就只能靠肉眼看界面，测不了。

/** 把 user_id 翻成人能读的名字：我 / 昵称 / username / Ta（查不到时）
 *
 * 优先用 display_name（用户自己起的昵称），没有才退回 username——
 * 改名之后气泡上的称呼要跟着变，而不是还挂着登录名。
 */
export function nameOf(userId, meId, members = []) {
  if (userId == null) return "";
  if (meId != null && userId === meId) return "我";
  const member = members.find((one) => one.user_id === userId);
  return member?.display_name || member?.username || "Ta";
}

/**
 * 消息左上角那个小标签。
 *
 * 规则：
 *   · AI 的消息      → 不标（不是人说的）
 *   · 自己说的       → 「我」
 *   · 对方说的       → 对方的 username
 *   · 旧消息（没有 user_id）→ 不标，不猜——回填一个猜测的名字比留白更误导
 */
export function senderLabel(message, meId, members = []) {
  if (!message || message.role !== "user" || message.userId == null) return "";
  return nameOf(message.userId, meId, members);
}

/** 这条消息是不是「我说的」。决定气泡靠左还是靠右。 */
export function isMine(message, meId) {
  return meId != null && message.userId != null && message.userId === meId;
}

/** 记忆只能由记录者删——后端也是这么判的，这里只负责把按钮显示对。 */
export function canDeleteMemory(memory, meId) {
  return meId != null && memory?.created_by === meId;
}

/** 工具帧上给人看的名字。不认识的就原样显示，别假装知道它是什么。 */
const TOOL_STATUS = {
  location: "你的位置",
  today: "今天的日期",
  days_between: "两个日期差几天",
  add_days: "往后数几天",
  search_nearby: "附近的地点",
  propose_memory: "要不要记下",
};

/** 记忆主体用后端已经按当前用户换算好的 about。没有就显示未指定，不自己猜。 */
export function memoryAbout(memory) {
  return memory?.about || "未指定";
}

export function toolStatus(name) {
  if (!name) return "";
  return TOOL_STATUS[name] || name;
}

/** 记忆列表上的日期：11月22日。解析不了就给空串，不显示 Invalid Date。 */
export function shortDate(value) {
  // `new Date(null)` 是 1970-01-01，不会报错——少了这一行，空时间会显示成「1月1日」
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getMonth() + 1}月${date.getDate()}日`;
}
