<!-- InSync 移动端：今日、助理、我们、记忆和二级页面。 -->
<script setup>
import { onUnmounted } from "vue";
import { reminders, visibleReminders } from "./reminders.js";

const clock = ref(Date.now());
const dismissed = ref({});
const updateClock = () => {
  clock.value = Date.now();
  if (page.value === "space" && pendingAlerts.value.some(item => item.at <= clock.value)) refreshPending();
};
let reminderTimer;
onMounted(() => {
  reminderTimer = setInterval(() => {
    updateClock();
    if (!document.hidden && space.value) syncMembership(false);
  }, 30000);
  document.addEventListener("visibilitychange", updateClock);
});
onUnmounted(() => {
  clearInterval(reminderTimer);
  document.removeEventListener("visibilitychange", updateClock);
});
let reminderStorage;
try { reminderStorage = window.localStorage; } catch { /* 仅本次有效 */ }
const notices = computed(() => visibleReminders(
  reminders(space.value, members.value, me.value?.id, clock.value),
  dismissed.value, reminderStorage,
));
function dismissNotices() {
  for (const { key, occurrence } of notices.value) {
    dismissed.value[key] = occurrence;
    try { reminderStorage?.setItem(key, occurrence); } catch { /* 仅本次有效 */ }
  }
}

import { computed, nextTick, onMounted, ref, watch } from "vue";
import { deviceLocation } from "./deviceLocation.js";

import { accessEvents, api, getApiBase, setApiBase, streamChat } from "./api.js";
import { diagnose, createLocationResolver, needsLocation } from "./location.js";
import { renderMarkdown } from "./markdown.js";
import { shortDate, toolStatus } from "./labels.js";
import PlaceCards from "./PlaceCards.vue";
import { mergePlaces } from "./places.js";
import MemoryView from "./MemoryView.vue";
import DashboardView from "./DashboardView.vue";
import LensIcon from "./LensIcon.vue";
import ScheduleView from "./ScheduleView.vue";
import { deviceZone, scheduleIntent, timedDinner } from "./schedules.js";
import JoinSpace from "./JoinSpace.vue";
import ProfileView from "./ProfileView.vue";
import SpaceProfileView from "./SpaceProfileView.vue";

const token = ref(localStorage.getItem("token") || "");
const username = ref(localStorage.getItem("username") || "");
const password = ref("");
const registerPhone = ref("");       // 注册时可选绑定手机号（测试期允许留空）

// 登录和注册是**两件事**，各有一个按钮：以前合成一个「进入」，
// 结果谁也不知道自己是在注册还是在登录。
const mode = ref("login");

// 密码规则：英文字符 / 大写字母 / 小写字母 / 数字，四类里至少占三类。
// 登录时不管——老账号的密码可能是按旧规则来的，拦下来会让人登不进去。
const PASSWORD_RULE = "大写字母、小写字母、数字至少选两类。";
const PASSWORD_GROUPS = [/[A-Za-z]/, /[A-Z]/, /[a-z]/, /[0-9]/];

function passwordIsWeak(value) {
  return PASSWORD_GROUPS.filter((re) => re.test(value)).length < 3;
}

// 用户名规则和后端完全一致（`app/services/auth_service.py` 的 USERNAME_RULE）。
// 前端这份只为「省一次往返 + 立刻给出原因」，真正的把关在后端——
// 绕过界面直接调接口也照样会被 400 挡住。
const USERNAME_RULE = "用户名 2–20 个字符，只能包含中文、字母、数字、下划线和短横线";
const USERNAME_PATTERN = /^[A-Za-z0-9_\-\u4e00-\u9fff]{2,20}$/;

function usernameIsInvalid(value) {
  return !USERNAME_PATTERN.test(value);
}

const space = ref(null);
const spaces = ref([]);              // 我加入的所有空间；加入/切换/退出都在个人资料页
const spaceName = ref("");
const copied = ref(false);

// 主导航保留四个页面，日程与资料沿用二级返回。
// 无空间时助理页提供建空间入口，进入空间后默认打开今日。
const page = ref("chat");
const sections = [
  ["today", "today", "今日"], ["chat", "chat", "助理"],
  ["together", "us", "我们"], ["memory", "book", "记忆"],
];
const topLevel = computed(() => sections.some(([key]) => key === page.value));
const returnPage = ref("chat");
const memoryTab = ref("private");
const sidebarOpen = ref(false);

// 我是谁。消息里带的是 user_id，界面上要显示「我 / Ta」就得把它翻过来。
const me = ref(null);
const members = ref([]);             // 花名册，把 user_id 翻成 username

// 会话：同一个空间可以有好几个话题（日常 / 旅行），列表按最近活跃排
const conversations = ref([]);
const conversationId = ref(null);
const hasMore = ref(false);          // 上面还有更早的消息
const loadingOlder = ref(false);

const messages = ref([]);
const input = ref("");
const tool = ref("");
const resolveLocation = createLocationResolver();
const pendingProposals = ref([]);
const busy = ref(false);
const error = ref("");
const scroller = ref(null);

const tailLength = computed(() => messages.value[messages.value.length - 1]?.content.length ?? 0);

const meName = computed(() => me.value?.display_name || me.value?.username || "");
const meInitial = computed(() => (meName.value || "?").slice(0, 1));

// 情侣空间固定两个人。满了就隐藏邀请码、禁止再加入别的空间。
const MAX_SPACE_MEMBERS = 2;
const spaceFull = computed(() => members.value.length >= MAX_SPACE_MEMBERS);
const memberCountLabel = computed(() => `${members.value.length}/${MAX_SPACE_MEMBERS}`);

// 打包成 App 后页面在 http://localhost，必须告诉它后端在哪
const isPackaged = Capacitor.isNativePlatform();
const serverLabel=ref(getApiBase() || "点击设置后端地址");
const checking=ref(false), checkedText=ref("");
async function testDevice(){
  checking.value=true;
  checkedText.value="请允许定位，最多等待 30 秒。";
  try {checkedText.value=await diagnose(deviceLocation);} finally {checking.value=false;}
}

function editServer() {
  const next = window.prompt("后端地址（这台手机要能访问到）", getApiBase() || "http://192.168.1.10:8000");
  if (next === null) return;
  setApiBase(next);
  location.reload();
}

function switchMode(next) {
  mode.value = next;
  error.value = "";
  password.value = "";
}

async function refreshSpaces() {
  const version = contextVersion;
  const list = await api.mySpaces();
  if (version !== contextVersion) return null;
  spaces.value = list;
  return list;
}

async function refreshMe() {
  // 拿 id 和 username：没有它，两个人的消息在界面上分不出谁是谁
  me.value = await api.me();
  return me.value;
}

async function submitAuth() {
  error.value = "";
  // 注册前先按同一套规则检查一遍：省一次往返，也不用等后端 400 才知道格式不对
  if (mode.value === "register" && usernameIsInvalid(username.value.trim())) {
    error.value = USERNAME_RULE;
    return;
  }
  if (mode.value === "register" && passwordIsWeak(password.value)) {
    error.value = PASSWORD_RULE;
    return;
  }
  busy.value = true;
  try {
    const isRegister = mode.value === "register";
    if (isRegister) {
      await api.register(username.value.trim(), password.value, registerPhone.value);
    }
    token.value = await api.login(username.value.trim(), password.value);
    localStorage.setItem("username", username.value.trim());
    password.value = "";
    registerPhone.value = "";

    if (!await refreshSpaces()) return;
    await refreshMe();
    // 无空间时进入创建或加入页面。
    await enterSpace(spaces.value[0] ?? null);
  } catch (e) {
    error.value = describeAuthError(e);
  } finally {
    busy.value = false;
  }
}

function describeAuthError(e) {
  if (e.code === "PhoneAlreadyBound") return "这个手机号已经绑定过其他账号";
  if (e.code === "InvalidPhone") return "手机号格式不对：11 位、1 开头";
  if (e.code === "UsernameAlreadyExist" || e.status === 409) return "该用户名已被使用";
  if (e.code === "InvalidUsername") return USERNAME_RULE;
  if (e.code === "InvalidPassword") return PASSWORD_RULE;
  if (e.status === 401) return "用户名或密码错误";
  return e.message || "请求失败，检查一下服务器地址";
}

async function createSpace() {
  error.value = "";
  busy.value = true;
  try {
    const created = await api.createSpace(spaceName.value.trim() || "我们的空间");
    const list = await refreshSpaces();
    if (list) await enterSpace(list.find(s => s.id === created.id) ?? list[0] ?? null);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function switchSpace(spaceId) {
  const next = spaces.value.find((one) => one.id === Number(spaceId));
  if (!next || next.id === space.value?.id) return;
  error.value = "";
  try {
    await enterSpace(next);
  } catch (e) {
    error.value = e.message;
  }
}

/** 个人资料页加入成功：刷新空间列表，直接进入新空间 */
async function onJoinedSpace(joined) {
  try {
    const list = await refreshSpaces();
    if (list) await enterSpace(list.find(s => s.id === joined.id) ?? list[0] ?? null);
  } catch (e) {
    error.value = e.message;
  }
}

/** 个人资料页切换空间：留在资料页，不跳到聊天 */
async function onSwitchSpace(spaceId) {
  await switchSpace(spaceId);
  page.value = "profile";
}

/**
 * 空间资料页退出成功。
 *
 * 退出后优先进入另一个空间；一个都没有就把用户留在个人资料页——
 * 那里有「加入 Ta 的空间」，正好是下一步该做的事。
 */
async function onLeftSpace(spaceId) {
  if (spaceId !== space.value?.id) return;
  spaces.value = spaces.value.filter(one => one.id !== spaceId);
  space.value = null;
  members.value = [];
  page.value = "profile";
  try {
    const list = await refreshSpaces();
    if (list?.length) {
      await enterSpace(list[0]);
      if (space.value?.id === list[0].id) page.value = "profile";
    }
  } catch (e) {
    error.value = e.message;
  }
}

async function copyInvite() {
  const code = space.value?.invite_code;
  if (!code) return;
  try {
    await navigator.clipboard.writeText(code);
    copied.value = true;
    setTimeout(() => (copied.value = false), 1600);
  } catch {
    error.value = "浏览器不让复制，长按上面的邀请码手动选中就行";
  }
}

/** 后端的一条消息 → 界面上的一个气泡 */
function toBubble(row) {
  return {
    id: row.id,
    role: row.role,
    content: row.content,
    places: row.role === "assistant" ? mergePlaces([], row.places ?? []) : [],
    userId: row.user_id ?? null,   // 旧数据没有发送者：留 null，界面不猜
    streaming: false,
  };
}

/**
 * 只拉「空间级」的两份数据：会话列表和花名册。不动当前选中的会话。
 *
 * 以前这里顺手把最近一个会话的消息也读了；现在「进应用默认新会话」，
 * 读旧消息反而会把用户刚打开的新对话顶掉。
 */
async function loadSpaceContext() {
  if (!space.value) {
    conversations.value = [];
    members.value = [];
    return;
  }
  // 花名册要每次都拉：两个人可能刚加进来，也可能有一个被移出
  const version = contextVersion;
  const result = await Promise.all([
    api.conversations(space.value.id),
    api.members(space.value.id),
  ]);
  if (version === contextVersion) [conversations.value, members.value] = result;
}

/** 发完一轮只刷新侧边栏的会话列表（标题和排序都变了），不动消息 */
async function refreshConversations() {
  if (!space.value) return;
  const version = contextVersion;
  const list = await api.conversations(space.value.id);
  if (version === contextVersion) conversations.value = list;
}

async function refreshProposals() {
  if (!space.value) {
    pendingProposals.value = [];
    return;
  }
  try {
    const version = contextVersion;
    const list = await api.proposals(space.value.id);
    if (version === contextVersion) pendingProposals.value = list;
  } catch {
    // 提议列表失败不该挡住聊天
  }
}

async function acceptProposal(item) {
  if (!["private", "shared"].includes(item.visibility)) {
    error.value = "无法核实记忆的可见范围，请更新服务后重新提议。";
    return;
  }
  const version = contextVersion;
  try {
    await api.acceptProposal(item.id);
    if (version !== contextVersion) return;
    pendingProposals.value = pendingProposals.value.filter((one) => one.id !== item.id);
    // 同一记录的其他替换卡片可能已经失效。
    if (item.supersedes_id) await refreshProposals();
  } catch (e) {
    if (version !== contextVersion) return;
    error.value = e.message;
    if (e.code === "ProposalNotFound" || e.code === "InvalidProfile") {
      pendingProposals.value = pendingProposals.value.filter((one) => one.id !== item.id);
      await refreshProposals();
    }
  }
}

async function dismissProposal(item) {
  try {
    await api.dismissProposal(item.id);
    pendingProposals.value = pendingProposals.value.filter((one) => one.id !== item.id);
  } catch (e) {
    error.value = e.message;
  }
}

/** 进入某个空间：拉列表和成员，然后**开一个新的空会话** */
async function enterSpace(next) {
  // 先卸载旧关系的记忆和资料表单，再请求新数据。即便加载失败也不会显示旧内容。
  page.value = returnPage.value = next ? "today" : "chat";
  sidebarOpen.value = false;
  members.value = [];
  space.value = next;
  if (!next) {
    conversations.value = [];
    members.value = [];
    conversationId.value = null;
    messages.value = [];
    hasMore.value = false;
    pendingProposals.value = [];
    page.value = "chat";
    return;
  }
  const version = contextVersion;
  await loadSpaceContext();
  if (version !== contextVersion) return;
  await refreshProposals();
}

/**
 * 「新对话」/ 每次进入应用：开一个**还没落库**的空会话。
 *
 * 不立刻 POST 建会话的理由：用户只是打开 App 看了一眼、没说话，
 * 历史列表里不该多出一条空记录。等第一句话发出去时再建（ensureConversation）。
 */
function beginNewConversation() {
  if (!space.value) return;
  conversationId.value = null;
  messages.value = [];
  hasMore.value = false;
  input.value = "";
  tool.value = "";
  error.value = "";
  page.value = "chat";
  sidebarOpen.value = false;
}

/** 切到另一个会话：只换这一块，不动空间和花名册 */
async function openConversation(id) {
  const next = Number(id);
  if (!next || !space.value || busy.value) return;
  error.value = "";
  conversationId.value = next;
  messages.value = [];
  hasMore.value = false;
  page.value = "chat";
  sidebarOpen.value = false;
  try {
    const version = contextVersion;
    const firstPage = await api.messages(next, 50, 0);
    if (version !== contextVersion || next !== conversationId.value) return;
    messages.value = firstPage.items.map(toBubble);
    hasMore.value = firstPage.has_more;
  } catch (e) {
    error.value = e.message;
  }
}

/**
 * 发第一句话之前把「空会话」变成真会话。
 *
 * 必须显式带上 conversation_id 去开流：不带的话后端会按「最近活跃」找，
 * 而用户刚打开 App 想要的是一个全新的会话，不是上次那个。
 */
async function ensureConversation(active) {
  if (conversationId.value) return conversationId.value;
  const created = await api.createConversation(space.value.id);
  // 不把它插进 conversations：这条会话现在还没有任何消息，侧边栏历史里
  // 不该出现一条空条目。等第一轮成功落库后 refreshConversations() 会把它带回来；
  // 如果这一轮失败，它就永远不出现（后端也过滤「没有消息的会话」）。
  if (!active()) return null;
  conversationId.value = created.id;
  return created.id;
}

/** 打开某个页面（侧边栏导航用）。空间资料和记忆要拿最新的共享数据。 */
async function openPage(next) {
  if (topLevel.value) returnPage.value = page.value;
  if (next === "shared" || next === "memory") {
    memoryTab.value = next === "shared" ? "shared" : "private";
    next = "memory";
  }
  sidebarOpen.value = false;
  error.value = "";
  const version = contextVersion;
  if (next === "profile") {
    try {
      await refreshMe();
    } catch (e) {
      error.value = e.message;
    }
  }
  if (next === "space" && space.value) {
    try {
      const profile = await api.spaceProfile(space.value.id);
      if (version !== contextVersion) return;
      await loadSpaceContext();
      if (version !== contextVersion) return;
      space.value = profile;
      spaces.value = spaces.value.map((one) => (one.id === profile.id ? profile : one));
    } catch (e) {
      error.value = e.message;
    }
  }
  if (version === contextVersion && token.value) page.value = next;
}

function goBack() {
  page.value = space.value ? returnPage.value : "chat";
}

function onProfileUpdated(updated) {
  if (updated.id !== me.value?.id) return;
  me.value = updated;
  // 花名册里也有一份自己的公开资料，空间资料页要立刻看到新昵称/头像
  members.value = members.value.map((one) =>
    one.user_id === updated.id
      ? {
          ...one,
          display_name: updated.display_name,
          avatar: updated.avatar,
          birthday: updated.birthday,
          hobbies: updated.hobbies,
        }
      : one,
  );
}

function onSpaceUpdated(updated) {
  if (updated.id !== space.value?.id) return;
  space.value = { ...space.value, ...updated };
  spaces.value = spaces.value.map((one) => (one.id === updated.id ? space.value : one));
}

/**
 * 往上翻一页历史。
 *
 * offset 用「已经显示了多少条」而不是页码：消息是按 id 升序的，
 * 前面没有删过行时两者等价，而「已经显示了几条」不用维护第二个计数器。
 */
async function loadOlder() {
  if (!conversationId.value || !hasMore.value || loadingOlder.value || busy.value) return;
  loadingOlder.value = true;
  error.value = "";
  try {
    const version = contextVersion;
    const id = conversationId.value;
    const older = await api.messages(id, 50, messages.value.length);
    if (version !== contextVersion || id !== conversationId.value) return;
    const element = scroller.value;
    const bottom = element && element.scrollHeight - element.scrollTop;
    messages.value = [...older.items.map(toBubble), ...messages.value];
    hasMore.value = older.has_more;
    await nextTick();
    if (element && element === scroller.value && id === conversationId.value)
      element.scrollTop = element.scrollHeight - bottom;
  } catch (e) {
    error.value = e.message;
  } finally {
    loadingOlder.value = false;
  }
}

import { parseReminder, scheduleOnce, clearOtherReminders, timeZoneLabel, pendingOnce, cancelOnce } from "./once.js";
import { receiptQueue } from "./receipts.js";
let contextVersion = 0;
const onceDialog = ref(null);
const draft = ref(null);
const onceStatus = ref("");
const onceError = ref("");
const savingOnce = ref(false);
const pendingAlerts = ref([]);
const pendingError = ref("");
const cancelling = ref(false);
const receiptStatus = ref("");

const scheduleEntry = ref(null);
const plannerDay = ref("");
const dinner = ref(null);
function prepareDinner({ start, minutes }) {
  if (!spaceFull.value || page.value !== "schedule") return;
  dinner.value = { start, minutes };
  openPage("together");
}
function backFromSchedule(day) {
  if (returnPage.value === "today") plannerDay.value = day;
  goBack();
}
function showSchedule(mode = "list", text = "") {
  openDay({ mode, text });
}
function openDay(entry) {
  scheduleEntry.value = entry;
  openPage("schedule");
}

function planDeparture(place) {
  editReminder({ body: ("出发去" + place.name).slice(0, 150), time: "", destination: place.name });
}

const receipts = receiptQueue(reminderStorage, api.reportActivity, message => {
  receiptStatus.value = message;
});
const reportActivity = receipts.report;

async function refreshPending() {
  const version = contextVersion;
  if (!nativeDates || !dateKey.value) return;
  try {
    const rows = await pendingOnce(LocalNotifications, dateKey.value);
    if (version === contextVersion) {
      pendingAlerts.value = rows;
      pendingError.value = "";
    }
  } catch {
    if (version === contextVersion) pendingError.value = "未能读取本机提醒，请重试。";
  }
}

async function cancelPending(item) {
  if (cancelling.value) return;
  const version = contextVersion;
  const active = () => version === contextVersion;
  cancelling.value = true;
  try {
    const removed = await cancelOnce(LocalNotifications, item, active, dateKey.value);
    if (!active()) return;
    if (removed) reportActivity(item.requestId, "cancelled");
    onceStatus.value = "";
    await refreshPending();
  } catch {
    if (active()) pendingError.value = "取消未确认，请刷新列表后重试。";
  } finally {
    cancelling.value = false;
  }
}

async function editReminder(value = { body: "", time: "" }) {
  draft.value = value;
  onceError.value = "";
  onceStatus.value = "";
  await nextTick();
  onceDialog.value?.showModal();
}
async function confirmOnce() {
  if (savingOnce.value) return;
  const key = dateKey.value;
  const version = contextVersion;
  const item = draft.value;
  savingOnce.value = true;
  try {
    const active = () => key && version === contextVersion && key === dateKey.value;
    let activity = null;
    if (item.destination) {
      const signature = JSON.stringify([item.body.trim(), item.time, timeZoneLabel(item.time)]);
      if (item.signature !== signature) {
        item.requestId = crypto.randomUUID();
        item.signature = signature;
      }
      const spaceId = space.value.id;
      activity = {
        confirm: data => api.confirmActivity(spaceId, data),
        report: status => { if (active()) reportActivity(item.requestId, status); },
      };
    }
    const warning = await scheduleOnce(LocalNotifications, { ...item, platform: Capacitor.getPlatform() }, active, key, activity);
    if (version !== contextVersion || !draft.value) return;
    onceStatus.value = "本机已安排提醒 · " + item.time.replace("T", " ") +
      (warning ? " · 未获精确闹钟权限，可能延迟" : "");
    if (item.fromChat) input.value = "";
    onceDialog.value.close();
    draft.value = null;
    refreshPending();
  } catch (e) {
    if (version === contextVersion) onceError.value = e.message || "提醒创建失败，请检查通知权限。";
  } finally {
    savingOnce.value = false;
  }
}

async function send() {
  const question = input.value.trim();
  if (!question || busy.value || loadingOlder.value || !space.value) return;
  onceStatus.value = "";
  // 明确的私人指令直接去预览，不进会话历史、模型或地图。
  const intent = scheduleIntent(question);
  if (intent) {
    input.value = "";
    return showSchedule(intent, question);
  }
  const reminder = parseReminder(question);
  if (reminder) {
    if (!nativeDates) {
      error.value = "创建本机提醒需要使用支持系统通知的手机 App。";
      return;
    }
    error.value = "";
    return editReminder({ ...reminder, fromChat: true });
  }

  const version = contextVersion;
  const active = () => version === contextVersion;
  const locate = needsLocation(question);
  input.value = "";
  error.value = "";
  tool.value = "";
  busy.value = true;

  // 新会话先落一条会话记录，再开流。失败就不放气泡：
  // 没建成会话却先把「我说的」画上去，用户会以为消息发出去了。
  let target = null;
  try {
    target = await ensureConversation(active);
    if (!active()) return;
  } catch (e) {
    if (!active()) return;
    error.value = e.message || "没能创建会话，检查一下网络";
    busy.value = false;
    return;
  }

  messages.value.push({
    role: "user",
    content: question,
    userId: me.value?.id ?? null,
    streaming: false,
  });
  messages.value.push({ role: "assistant", content: "", streaming: true });
  const index = messages.value.length - 1;
  if (timedDinner(question)) {
    // 只附在本次本机气泡，既不拼进正文也不传给模型。
    const bubble = messages.value[index];
    api.scheduleAssistant(question, deviceZone(), true).then(result => {
      if (!active()) return;
      bubble.dining = result.question ? "补充约饭时间"
        : result.conflicts.length ? "与我的日程冲突" : "我的日程无冲突";
    }).catch(() => {
      if (active()) bubble.dining = "重新检查约饭时段";
    });
  }

  try {
    // 当前位置或本地找店请求才读取定位。
    if (locate) tool.value = "location";
    const place = locate ? await resolveLocation.read(deviceLocation, question) : null;
    if (!active()) return;
    tool.value = "";
    await streamChat(
      space.value.id,
      question,
      {
        onDelta: (text) => {
          if (!active()) return;
          tool.value = "";
          messages.value[index].content += text;
        },
        onTool: (name) => {
          if (!active()) return;
          tool.value = name;
        },
        onPlaces: (places) => {
          if (!active()) return;
          const reply = messages.value[index];
          reply.places = mergePlaces(reply.places, places);
        },
        onProposal: (proposal) => {
          if (!active()) return;
          tool.value = "";
          if (!pendingProposals.value.some((one) => one.id === proposal.id)) {
            pendingProposals.value = [...pendingProposals.value, proposal];
          }
        },
      },
      // 点名会话：不传的话后端会「接着最近那个聊」，
      // 用户切到旧会话之后发消息就会莫名其妙写进另一个
      target,
      place,
    );
    if (!active()) return;
    messages.value[index].streaming = false;
    // 只刷侧边栏：标题会被第一句话替换，排序也会变。
    // 不再整页重拉消息——流式已经把它们显示对了，重拉只会让画面闪一下。
    try {
      await refreshConversations();
    } catch {
      // 侧边栏晚一拍更新不影响这轮对话
    }
  } catch (e) {
    if (!active()) return;
    messages.value[index].streaming = false;

    if (e.serverSide) {
      // 服务端明确说这一轮失败（生成中断、库里没写）：两个气泡都撤掉，
      // 留下半句会让人以为它真的答完了
      messages.value.splice(index - 1, 2);
      error.value = e.message;
    } else {
      // 网络断 / 连接被掐：服务端**还在后台把这一轮跑完并落库**。
      // 所以气泡不撤，只把状态说清楚，然后过一会儿去问后端要结果。
      error.value = "连接断了，这一轮还在后台生成…";
      recoverTurn(question, active);
    }
  } finally {
    if (active()) {
      busy.value = false;
      tool.value = "";
    }
  }
}

/**
 * 断线之后把这一轮「找回来」。
 *
 * 为什么不能立刻拉历史：后台线程可能还没写完，这时拿到的是上一轮的状态，
 * 看起来像「这条消息丢了」。所以每 1.5 秒问一次，最多 5 次；判断依据是
 * **这个问题后面有没有跟一条回答**，而不是「最后一条是不是 assistant」
 * ——后者在上一轮已经答完时会立刻误判成功。
 */
async function recoverTurn(question, active) {
  for (let attempt = 0; attempt < 5; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    if (!active() || !conversationId.value) return;
    try {
      await openConversation(conversationId.value);
      if (!active()) return;
      const answered = messages.value.some(
        (message, position) =>
          message.role === "user" &&
          message.content === question &&
          messages.value[position + 1]?.role === "assistant",
      );
      if (answered) {
        // 这一轮是后台补写的：侧边栏列表要重新拉一次，才会出现这条新会话
        try {
          await refreshConversations();
        } catch {
          // 列表晚一拍不影响消息已经找回来
        }
        error.value = "";
        return;
      }
    } catch {
      // 还没网：继续等下一轮
    }
  }
  error.value = "还没取回这一轮。后台可能已经保存了，从左侧历史里再进来看看。";
}

async function signOut() {
  // 先让后端作废 refresh token，再清界面。顺序反了就拿不到那条 token 了，
  // 它会在服务端活到 30 天后——「退出登录」就成了一句空话。
  const signedOut = api.logout();
  clearScreen();
  await signedOut;
}

function clearScreen() {
  resolveLocation.clear();
  if (!dateKey.value) { syncDates(); reconcileOnce(""); }
  password.value = "";
  scheduleEntry.value = dinner.value = null;
  plannerDay.value = "";
  token.value = "";
  spaceName.value = "";
  input.value = "";
  error.value = "";
  busy.value = false;
  checkedText.value = "";
  space.value = null;
  spaces.value = [];
  me.value = null;
  members.value = [];
  conversations.value = [];
  conversationId.value = null;
  hasMore.value = false;
  page.value = "chat";
  sidebarOpen.value = false;
  messages.value = [];
  pendingProposals.value = [];
  registerPhone.value = "";
}

function scrollToBottom() {
  nextTick(() => {
    const element = scroller.value;
    if (element) element.scrollTop = element.scrollHeight;
  });
}

watch([() => messages.value.length, tailLength], () => {
  if (!loadingOlder.value) scrollToBottom();
});

import { Capacitor } from "@capacitor/core";
import { LocalNotifications } from "@capacitor/local-notifications";
import { dateQueue, planDates } from "./dateNotifications.js";

const nativeDates = Capacitor.isNativePlatform() && Capacitor.isPluginAvailable("LocalNotifications");
const applyDates = dateQueue(LocalNotifications);
const dateKey = computed(() => me.value?.id && space.value?.id
  ? "date-alerts:" + me.value.id + ":" + space.value.id : "");
const alertsOn = ref(false);
const alertStatus = ref("");
const requesting = ref(false);
let generation = 0;
async function syncDates() {
  if (!nativeDates) return;
  const current = ++generation;
  const enabled = Boolean(dateKey.value && alertsOn.value);
  try {
    const plan = enabled ? planDates(space.value, members.value, me.value.id,
      dismissed.value, reminderStorage) : [];
    const status = await applyDates(plan, enabled);
    if (current === generation) alertStatus.value = status;
  } catch {
    if (current === generation) alertStatus.value = "通知同步失败，请检查系统通知设置后重试。";
  }
}
async function toggleDates() {
  const key = dateKey.value;
  if (!key || requesting.value) return;
  requesting.value = true;
  try {
    const next = !alertsOn.value;
    if (next) {
      const permission = await LocalNotifications.requestPermissions();
      if (key !== dateKey.value) return;
      if (permission.display !== "granted") {
        alertStatus.value = "未开启，请在手机系统设置中允许通知。";
        return;
      }
    }
    reminderStorage.setItem(key, next ? "1" : "0");
    alertsOn.value = next;
    await syncDates();
  } catch {
    alertStatus.value = "无法保存设置，请检查设备权限。";
  } finally {
    requesting.value = false;
  }
}
function reconcileOnce(key) {
  if (!nativeDates) return;
  clearOtherReminders(LocalNotifications, key).catch(() => {
    error.value = "无法核对旧提醒，请检查手机通知设置。";
  });
}
watch(dateKey, key => {
  contextVersion++;
  plannerDay.value = "";
  dinner.value = null;
  copied.value = false;
  dismissed.value = {};
  loadingOlder.value = false;
  spaceName.value = "";
  error.value = "";
  pendingAlerts.value = [];
  pendingError.value = "";
  if (nativeDates) receipts.activate(getApiBase(), key, space.value?.id);
  messages.value = [];
  conversations.value = [];
  conversationId.value = null;
  pendingProposals.value = [];
  hasMore.value = false;
  resolveLocation.clear();
  input.value = "";
  busy.value = false;
  tool.value = "";
  onceError.value = "";
  reconcileOnce(key);
  if (key) refreshPending();
  onceDialog.value?.close();
  draft.value = null;
  onceStatus.value = "";
  alertsOn.value = false;
  alertStatus.value = "";
  try { alertsOn.value = Boolean(key && reminderStorage?.getItem(key) === "1"); }
  catch { alertStatus.value = "无法读取本机设置"; }
  syncDates();
}, { flush: "sync" });
watch([space, members, dismissed], () => syncDates(), { deep: true });

// 对方可能已在另一台设备退出，恢复前台时先核对空间，再刷新原生排程。
// 共享内容所在的页面要同步成员，其他页面只检查空间列表。
let membershipCheck = 0;
const offline = ref(globalThis.navigator?.onLine === false);
const memoryPause = ref("");
async function syncMembership(resume) {
  if (!token.value || !me.value) return;
  const version = contextVersion;
  const check = ++membershipCheck;
  const active = () => version === contextVersion && check === membershipCheck;
  try {
    const list = await api.mySpaces();
    if (!active()) return;
    spaces.value = list;
    const current = list.find(one => one.id === space.value?.id);
    if (!current) {
      if (space.value || list.length) await enterSpace(list[0] ?? null);
      return;
    }
    // 旧空间升级后 ID 不变。服务端停用旧码并清空未经核实的资料时，
    // 同步更新表单和日期排程。资料没有变化时保留正在编辑的草稿。
    const resetProfile = current.invite_code === "" &&
      ["invite_code", "spacename", "anniversary", "description"].some(
        key => current[key] !== space.value[key],
      );
    if (resetProfile) space.value = current;
    if (!resume && !["memory","today","together"].includes(page.value)) return;
    const roster = await api.members(current.id);
    if (!active()) return;
    if (page.value !== "space") space.value = current;
    members.value = roster;  // 触发上面的 watch，使用新成员资料重排日期提醒
    if (!document.hidden && !offline.value) memoryPause.value = "";
    refreshPending();
    receipts.flush();
  } catch (e) {
    if (active() && page.value === "memory") memoryPause.value = "failed";
    if (active() && e.status === 401 && !localStorage.getItem("token")) clearScreen();
  }
}
function resumeSession(event) {
  if (event.type === "offline") offline.value = true;
  if (event.type === "online") offline.value = false;
  if (page.value === "memory") memoryPause.value = "checking";
  if (!offline.value && (event.type === "online" || !document.hidden)) syncMembership(true);
}
function onSpaceLost({ detail: spaceId }) {
  if (!spaceId) return syncMembership(true);
  if (spaceId === space.value?.id) onLeftSpace(spaceId);
}
function onStorageChanged(event) {
  // 另一个标签页退出或登录时停用本页。原账号正常轮换令牌不影响草稿。
  if (event.key === null || event.key === "apiBase" ||
      (event.key === "token" && (!event.oldValue || !event.newValue))) {
    clearScreen();
    location.reload();
  }
}
let receivedListener;
onMounted(() => {
  if (nativeDates) {
    receivedListener = LocalNotifications.addListener("localNotificationReceived", n => {
      if (!dateKey.value || n.extra?.owner !== dateKey.value) return;
      reportActivity(n.extra.requestId, "received");
      onceStatus.value = "本机已收到提醒";
      refreshPending();
    });
  }
  if (!token.value) { syncDates(); reconcileOnce(""); }
  accessEvents.addEventListener("space-lost", onSpaceLost);
  accessEvents.addEventListener("session-lost", clearScreen);
  document.addEventListener("visibilitychange", resumeSession);
  window.addEventListener("online", resumeSession);
  window.addEventListener("offline", resumeSession);
  window.addEventListener("storage", onStorageChanged);
});
onUnmounted(() => {
  accessEvents.removeEventListener("space-lost", onSpaceLost);
  accessEvents.removeEventListener("session-lost", clearScreen);
  document.removeEventListener("visibilitychange", resumeSession);
  window.removeEventListener("online", resumeSession);
  window.removeEventListener("offline", resumeSession);
  window.removeEventListener("storage", onStorageChanged);
  receipts.activate();
  receivedListener?.then(listener => listener.remove());
});

// 从记忆/资料页切回来时把对话滚到底：不然看到的是很久以前的第一句，
// 而用户刚离开的地方其实是最新的一句
watch(page, (next) => {
  if (next !== "memory") memoryPause.value = "";
  if (next !== "schedule") scheduleEntry.value = null;
  if (next !== "together") dinner.value = null;
  if (next === "chat") scrollToBottom();
  if (next === "space") refreshPending();
});

onMounted(async () => {
  if (!token.value) return;
  const initialToken = token.value;
  try {
    if (!await refreshSpaces()) return;
    await refreshMe();
    // 今日为首页，历史对话只在用户选择后打开。
    await enterSpace(spaces.value[0] ?? null);
    if (!dateKey.value) reconcileOnce("");
  } catch {
    if (initialToken === token.value && !me.value) signOut();
  }
});
</script>

<template>
  <main class="lens-app">
    <header>
      <div class="head-left">
        <div class="brand">
          <img src="/apple-touch-icon.png?v=insync" alt="" />
          <span>InSync</span>
        </div>
      </div>
      <button v-if="token" class="menu" aria-label="打开侧边栏" @click="sidebarOpen = true">
        <LensIcon name="history" />
      </button>
      <button v-if="token" class="avatar-btn" aria-label="个人资料" @click="openPage('profile')">
        <img v-if="me?.avatar" :src="me.avatar" alt="我的头像" />
        <span v-else>{{ meInitial }}</span>
      </button>
    </header>

    <template v-if="token">
      <!-- 侧边栏：新对话 + 历史会话 + 页面导航。会话历史只在这里，不再放顶部下拉框 -->
      <aside class="sidebar" :inert="!sidebarOpen" :class="{ open: sidebarOpen }" :aria-hidden="!sidebarOpen">
        <div class="side-head">
          <!-- 这一块只是「当前是谁」，不是入口；个人资料从头像/导航进 -->
          <div class="side-user">
            <img v-if="me?.avatar" class="side-avatar" :src="me.avatar" alt="" />
            <span v-else class="side-avatar side-avatar-fallback">{{ meInitial }}</span>
            <span class="side-user-text">
              <strong>{{ meName || "我" }}</strong>
              <small>@{{ me?.username }}</small>
            </span>
          </div>
          <button class="side-close" aria-label="关闭侧边栏" @click="sidebarOpen = false"><LensIcon name="close"/></button>
        </div>

        <button v-if="space" class="side-new" :disabled="busy" @click="beginNewConversation">
          <LensIcon name="plus" :size="18"/>新对话
        </button>

        <div class="side-block">
          <p v-if="conversations.length" class="side-label">最近对话</p>
          <div class="side-convs">
            <button
              v-for="one in conversations"
              :key="one.id"
              class="conv-item"
              :class="{ on: one.id === conversationId }"
              :disabled="busy"
              @click="openConversation(one.id)"
            >
              <span class="conv-title">{{ one.title }}</span>
              <span class="conv-date">{{ shortDate(one.updated_at) }}</span>
            </button>
            <p v-if="space && !conversations.length" class="side-empty">还没有历史会话</p>
          </div>
        </div>

        <nav class="side-nav" aria-label="快捷入口">
          <button :class="{ on: page === 'schedule' }" :disabled="!me" @click="showSchedule()"><LensIcon name="today"/>私人日程</button>
          <button :class="{ on: page === 'profile' }" @click="openPage('profile')"><LensIcon name="lock"/>个人资料</button>
          <button v-if="space" :class="{ on: page === 'space' }" @click="openPage('space')"><LensIcon name="us"/>空间资料</button>
        </nav>

        <div class="side-foot">
          <button class="side-out" @click="signOut">退出登录</button>
        </div>
      </aside>
      <div v-if="sidebarOpen" class="scrim" @click="sidebarOpen = false"></div>
    </template>

    <!-- ① 登录 / 注册：两个标签页，各一个按钮 -->
    <section v-if="!token" class="centered">
      <div class="auth">
        <div class="segments">
          <button :aria-pressed="mode === 'login'" @click="switchMode('login')">登录</button>
          <button :aria-pressed="mode === 'register'" @click="switchMode('register')">注册</button>
        </div>
        <label>
          <span>用户名</span>
          <input v-model="username" autocomplete="username" required
            :placeholder="mode === 'register' ? '2–20 个字符' : '输入用户名'" />
        </label>
        <label>
          <span>密码</span>
          <input v-model="password" type="password" required @input="error = ''" :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
            :placeholder="mode === 'register' ? '设置密码' : '输入密码'" @keyup.enter="!busy && username && password && submitAuth()" />
          <small v-if="mode === 'register'" :class="{ error: error === PASSWORD_RULE }" :role="error === PASSWORD_RULE ? 'alert' : undefined">{{ PASSWORD_RULE }}</small>
        </label>
        <label v-if="mode === 'register'">
          <span>绑定手机号（测试期选填）</span>
          <input v-model="registerPhone" inputmode="tel" autocomplete="tel" placeholder="11 位手机号" />
        </label>
        <p v-if="error && (mode !== 'register' || error !== PASSWORD_RULE)" class="error" role="alert">{{ error }}</p>
        <button class="primary" :disabled="busy || !username.trim() || !password" @click="submitAuth">
          {{ busy ? "请稍候…" : mode === "login" ? "登录" : "注册并登录" }}
        </button>
        <details class="gps">
          <summary>{{ isPackaged ? "定位与服务器设置" : "定位测试" }}</summary>
          <p role="status">{{ checkedText || "仅在本机测试，不上传坐标。" }}</p>
          <button type="button" :disabled="checking" @click="testDevice">{{ checking ? "正在定位…" : "测试手机定位" }}</button>
          <button v-if="isPackaged" @click="editServer">服务器 · {{ serverLabel }}</button>
        </details>
      </div>
    </section>

    <!-- ② 个人资料没有空间也能看 -->
    <ProfileView
      v-else-if="page === 'profile'"
      :me="me"
      :space="space"
      :spaces="spaces"
      :members="members"
      @location-failed="resolveLocation.clear()"
      @updated="onProfileUpdated"
      @back="goBack"
      @joined-space="onJoinedSpace"
      @switch-space="onSwitchSpace"
      @open-space="openPage('space')"
    />

    <ScheduleView v-else-if="page === 'schedule' && me" :key="me.id" :entry="scheduleEntry"
      :paired="spaceFull" @invite="prepareDinner" @back="backFromSchedule" />

    <DashboardView v-else-if="me && (page === 'today' || page === 'together')" :key="dateKey || me.id"
      :me="me" :members="members" :space="space" :page="page" :clock="clock" :copied="copied" :initial-day="plannerDay" :dinner="dinner"
      @navigate="openPage" @schedule="openDay" @copy="copyInvite" />

    <!-- ③ 还没有空间 -->
    <section v-else-if="!space" class="centered">
      <JoinSpace v-if="page === 'join'" class="auth pairing" :has-space="!!spaces.length" @joined-space="onJoinedSpace" v-slot="{ joining }">
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="button" class="ghost" :disabled="joining" @click="goBack">返回</button>
      </JoinSpace>
      <div v-else class="auth pairing">
        <h2><LensIcon name="us" :size="26"/>创建双人空间</h2>
        <label>
          <span>空间名称</span>
          <input v-model="spaceName" placeholder="我们的空间" />
        </label>
        <button class="primary create-space" :disabled="busy" @click="createSpace">创建空间</button>
        <button class="secondary" :disabled="busy" @click="openPage('join')">用邀请码加入空间</button>
        <small>每个账号只能加入一个空间。</small>
        <button class="ghost" @click="showSchedule()">查看私人日程</button>
        <p v-if="error" role="alert" class="error">{{ error }}</p>
      </div>
    </section>

    <!-- ④ 聊天：默认是一个新会话，历史在左侧抽屉 -->
    <section v-else-if="page === 'chat'" class="chat">
      <!-- 空间已经满员（2/2）时邀请码没有意义，不在会话窗口里露出来 -->
      <button v-if="!spaceFull && space.invite_code" class="invite" @click="copyInvite">
        <span class="invite-name">{{ space.spacename }}</span>
        <span class="invite-code">{{ space.invite_code }}</span>
        <span class="invite-hint">{{ copied ? "已复制 ✓" : "复制邀请码" }}</span>
      </button>
      <button v-else-if="members.length === 1" class="invite" @click="openPage('space')">
        <span class="invite-name">{{ space.spacename }}</span>
        <span class="invite-hint">旧邀请码已停用，查看空间资料</span>
      </button>

      <aside v-if="notices.length" class="date-notice" role="status">
        <span>{{ notices.map(item => item.text).join('，') }}</span>
        <button type="button" @click="dismissNotices">今天不再提醒</button>
      </aside>
      <div ref="scroller" class="thread">
        <button
          v-if="hasMore"
          class="older"
          :disabled="loadingOlder || busy"
          @click="loadOlder"
        >
          {{ loadingOlder ? "读取中…" : "加载更早的消息" }}
        </button>

        <div v-if="!messages.length" class="assistant-welcome">
          <LensIcon name="spark" :size="36"/>
          <h2>想让我帮你做什么？</h2>
          <button @click="openDay({ mode:'draft', assistant:true })"><LensIcon name="spark"/>安排日程</button>
          <button @click="showSchedule()"><LensIcon name="today"/>查看日程</button>
          <button v-if="spaceFull" @click="openPage('together')"><LensIcon name="us"/>安排双人活动</button>
        </div>

        <div
          v-for="(message, index) in messages"
          :key="message.id ?? ('live-' + index)"
          class="bubble"
          :class="[
            message.role,
            { mine: message.role === 'user' },
          ]"
        >
          <div
            v-if="message.role === 'assistant'"
            class="md"
            v-html="renderMarkdown(message.content)"
          ></div>
          <template v-else>{{ message.content }}</template>

          <PlaceCards v-if="message.places?.length" :places="message.places"
                      :can-remind="nativeDates && !busy" @depart="planDeparture" @check-dining="showSchedule('dining')" />
          <button v-if="message.dining" class="dining-check" @click="showSchedule('dining', messages[index - 1]?.content)">
            <LensIcon name="lock" :size="15"/> {{ message.dining }}
          </button>
          <span v-if="message.streaming" class="caret">|</span>
        </div>
      </div>

      <div v-if="pendingProposals.length" class="proposals">
        <article v-for="item in pendingProposals" :key="item.id" class="proposal">
          <p class="proposal-title">{{ item.supersedes_id ? "要更新这条记忆吗？" : "保存这条记忆？" }}</p>
          <p class="proposal-content">{{ item.content }}</p>
          <p class="proposal-meta">{{ item.about }} · {{ item.category }}{{ item.visibility === 'private' ? " · 仅我和我的助理" : "" }}</p>
          <p v-if="item.visibility !== 'private'" class="hint">{{ item.visibility === "shared" ? "双方和各自的助理可见" : "无法核实可见范围，请更新服务。" }}</p>
          <p v-if="item.note" class="hint">{{ item.note }}</p>
          <div class="proposal-actions">
            <button class="send" :disabled="busy" @click="acceptProposal(item)">{{ item.supersedes_id ? "确认更新" : "记下" }}</button>
            <button class="older" :disabled="busy" @click="dismissProposal(item)">不用</button>
          </div>
        </article>
      </div>

      <p v-if="tool" class="status">正在查 {{ toolStatus(tool) }}…</p>
      <p v-if="error" class="error">{{ error }}</p>

      <p v-if="onceStatus" role="status" class="status">{{ onceStatus }}</p>
      <p v-if="receiptStatus" role="status" class="status">{{ receiptStatus }}</p>
      <dialog ref="onceDialog" class="once" @cancel="savingOnce && $event.preventDefault()">
        <form v-if="draft" @submit.prevent="confirmOnce">
          <header class="once-title">
            <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M6 9a6 6 0 0 1 12 0c0 5 2 6 2 8H4c0-2 2-3 2-8M10 20q2 2 4 0M12 2v1"/>
            </svg>
            <strong>{{ draft.destination ? '出发提醒' : '创建提醒' }}</strong><span>仅此一次</span>
          </header>
          <strong v-if="draft.destination" class="destination">{{ draft.destination }}</strong>
          <label>提醒时间 · {{ timeZoneLabel(draft.time) }}<input type="datetime-local" required v-model="draft.time" :disabled="savingOnce" /></label>
          <label>提醒内容<input required v-model="draft.body" maxlength="150" :disabled="savingOnce" /></label>
          <small><template v-if="draft.destination">内容、时间和状态会保存到服务器。</template>退出账号或切换空间会取消本机提醒。</small>
          <p v-if="onceError" role="alert">{{ onceError }}</p>
          <div class="once-actions"><button type="button" :disabled="savingOnce" @click="onceDialog.close()">取消</button>
          <button class="primary" :disabled="savingOnce">{{ savingOnce ? "创建中…" : "确认创建" }}</button></div>
        </form>
      </dialog>
      <div class="composer">
        <button v-if="nativeDates" class="older" :disabled="busy" @click="editReminder()">提醒</button>
        <input v-model="input" placeholder="问问助理…" :disabled="busy" @keyup.enter="send" />
        <button class="send" :disabled="busy || !input.trim()" @click="send">
          {{ busy ? "…" : "发送" }}
        </button>
      </div>
    </section>

    <!-- ⑤ 记忆页：这个空间记住了什么。只看当前空间，不串台 -->
    <MemoryView v-else-if="page === 'memory'" :key="dateKey" :space="space" :me="me" :members="members"
      :initial-tab="memoryTab" :pause="offline ? 'offline' : memoryPause" />

    <!-- ⑥ 空间资料：情侣双方共享的同一份 -->
    <SpaceProfileView
      v-else-if="page === 'space'"
      :key="dateKey"
      :space="space"
      :members="members"
      :me="me"
      @updated-space="onSpaceUpdated"
      @left-space="onLeftSpace"
      @back="goBack"
    >
      <div v-if="nativeDates" class="card pending-once">
        <strong>本机提醒 · 仅自己可见</strong>
        <p v-if="pendingError" role="alert">{{ pendingError }} <button @click="refreshPending">刷新</button></p>
        <p v-else-if="!pendingAlerts.length">暂无待提醒事项</p>
        <div v-for="item in pendingAlerts" :key="item.id" class="pending-row">
          <div>{{ item.body }}<small>{{ Number.isFinite(item.at) ? new Date(item.at).toLocaleString() : '已安排' }}</small></div>
          <button type="button" :disabled="cancelling" @click="cancelPending(item)">取消提醒</button>
        </div>
        <small v-if="receiptStatus">{{ receiptStatus }}</small>
      </div>
      <div v-if="nativeDates" class="card date-settings">
        <strong>本机重要日期通知</strong>
        <p>仅当前账号和空间。生日、纪念日前一天及当天北京时间 9 点提醒，同日合并。打开应用时续排一年。</p>
        <button type="button" :disabled="requesting" :aria-pressed="alertsOn" @click="toggleDates">
          {{ alertsOn ? '关闭系统提醒' : '开启系统提醒' }}
        </button>
        <small role="status">{{ alertStatus }}</small>
      </div>
    </SpaceProfileView>
    <nav v-if="token && me && space && topLevel" class="lens-nav" aria-label="主导航">
      <button v-for="[key, icon, label] in sections" :key="key"
        :aria-current="page === key ? 'page' : undefined" @click="openPage(key)">
        <LensIcon :name="icon" :size="22"/>{{ label }}
      </button>
    </nav>
  </main>
</template>

<style>
/* 各业务页与磨砂透镜共用的基础颜色与安全区。 */
:root {
  color-scheme: light;
  --bg: #e5eee7;
  --ink: #082f2d;
  --muted: #42615a;
  --line: #16413625;
  --line-strong: #16413650;
  --accent-a: #004c4a;
  --accent-b: #11716a;
  --gradient: linear-gradient(100deg, var(--accent-a), var(--accent-b));
  /* 打包成 App 后，Capacitor 会用 JS 把真实内边距写进 --safe-area-inset-*；
     浏览器里没有这个变量，就回落到原生 env()。两条都写着才不会贴着状态栏。 */
  --safe-top: var(--safe-area-inset-top, env(safe-area-inset-top, 0px));
  --safe-bottom: var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px));
}
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  /* 不要用 -apple-system / system-ui 打头：iOS 的 WKWebView 会选中
     一个不含中日韩字形的系统字体，且不触发回退，页面中文全变 [?]。
     直接点名中文字体，最后用通用 sans-serif 兜底。 */
  font: 16px/1.65 "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
}
main {
  max-width: 560px;
  margin: 0 auto;
  /* 顶部留出状态栏/刘海的高度：少了这一行，内容会贴着屏幕最上沿 */
  padding: calc(var(--safe-top) + 10px) 22px calc(var(--safe-bottom) + 12px);
  height: 100vh; height: 100dvh;
  display: flex;
  flex-direction: column;
}
header {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
}
.head-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.menu {
  flex: none;
  width: 34px;
  height: 34px;
  margin-left: -6px;
  border: none;
  border-radius: 10px;
  background: transparent;
  color: var(--ink);
  font-size: 19px;
  line-height: 1;
}
.menu:active { background: #f1f3f6; }
.avatar-btn {
  flex: none;
  width: 34px;
  height: 34px;
  padding: 0;
  border: 1px solid var(--line-strong);
  border-radius: 12px;
  background: transparent;
  color: var(--ink);
  overflow: hidden;
}
.avatar-btn img { width: 100%; height: 100%; object-fit: cover; display: block; }
.avatar-btn span {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: #fff;
  font-size: 14px;
  background: var(--gradient);
}
.brand { display: flex; align-items: center; gap: 9px; min-width: 0; }
.brand img { width: 24px; height: 24px; border-radius: 7px; }
.brand span { font-size: 16px; font-weight: 600; color: var(--accent-a); }

/* ── 侧边栏：新对话 + 历史会话 + 页面导航 ─────────────────── */
.sidebar {
  position: fixed;
  top: 0;
  bottom: 0;
  left: 0;
  z-index: 40;
  width: min(302px, 86vw);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: calc(var(--safe-top) + 16px) 16px calc(var(--safe-bottom) + 14px);
  background: var(--bg);
  border-right: 1px solid var(--line);
  box-shadow: 0 0 40px rgba(21, 23, 26, .08);
  transform: translateX(-102%);
  transition: transform .22s ease;
}
.sidebar.open { transform: translateX(0); }
.side-head { display: flex; align-items: center; gap: 6px; }
.side-user {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0;
  border: none;
  background: none;
  text-align: left;
}
.side-avatar {
  flex: none;
  width: 42px;
  height: 42px;
  border-radius: 14px;
  object-fit: cover;
  background: #f1f3f6;
}
.side-avatar-fallback {
  display: grid;
  place-items: center;
  color: #fff;
  font-size: 17px;
  background: var(--gradient);
}
.side-user-text { min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.side-user-text strong { font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side-user-text small { font-size: 11px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side-close {
  flex: none;
  width: 30px;
  height: 30px;
  border: none;
  border-radius: 9px;
  background: none;
  color: var(--muted);
  font-size: 21px;
  line-height: 1;
}
.side-new {
  flex: none;
  padding: 11px 14px;
  border: none;
  border-radius: 12px;
  background: var(--gradient);
  color: #fff;
  font-size: 14px;
  font-weight: 500;
  letter-spacing: .04em;
  text-align: left;
}
.side-new:disabled { opacity: .35; }
.side-block { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 6px; }
.side-label {
  margin: 0;
  padding: 0 2px;
  font-size: 10px;
  letter-spacing: .14em;
  color: var(--muted);
  text-transform: uppercase;
}
.side-convs { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 2px; }
.conv-item {
  flex: none;
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  padding: 9px 8px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--ink);
  text-align: left;
}
.conv-item.on { background: #f1f3f6; }
.conv-item:disabled { opacity: .4; }
.conv-title { flex: 1; min-width: 0; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv-date { flex: none; font-size: 10px; color: var(--muted); }
.side-empty { margin: 0; padding: 10px 8px; font-size: 12px; color: var(--muted); }
.side-nav { flex: none; display: flex; flex-direction: column; gap: 2px; padding: 8px 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); }
.side-nav button {
  padding: 9px 8px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  text-align: left;
}
.side-nav button.on { color: var(--ink); background: #f1f3f6; }
.side-nav button:disabled { opacity: .35; }
.side-foot { flex: none; display: flex; flex-direction: column; gap: 8px; }
.side-out { padding: 8px 2px; border: none; background: none; color: var(--muted); font-size: 12px; text-align: left; }
.scrim {
  position: fixed;
  inset: 0;
  z-index: 30;
  background: rgba(21, 23, 26, .28);
}

/* 登录/建空间：垂直居中，而不是贴着顶部 */
.centered {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px 0;
  overflow-y: auto;
}
.auth { transform: translateZ(0); width:100%;display:flex;flex-direction:column;gap:14px;margin:auto 0; }
.auth h2 { font-size:21px; margin:0; display:flex; gap:9px; align-items:center }
.auth small,.gps { font-size:12px; color:var(--muted); overflow-wrap:anywhere }
.gps,.pairing small { text-align:center }
.gps summary { cursor:pointer; padding:5px; font-size:13px }
.gps p { margin:6px 0 }
.gps button { color:var(--accent-a); border:0; padding:8px; background:transparent; font-size:14px }
.side-new,.side-nav button { display:flex; align-items:center; gap:10px; font-size:15px; min-height:43px }
.side-nav button.on,.conv-item.on { background:#cae7dd91 }
.side-label,.conv-date { font-size:12px; letter-spacing:normal }
.conv-title { font-size:14px }
.conv-item { min-height:42px }
label { display: flex; flex-direction: column; gap: 7px; }
label span { font-size: 12px; color: var(--muted); letter-spacing: .04em; }
input {
  width: 100%;
  padding: 13px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font-size: 16px; /* 小于 16px 时 iOS 会自动放大页面 */
}
input::placeholder { color: #b8bec7; }
input:focus { outline: none; border-bottom-color: var(--accent-a); }

button { font: inherit; cursor: pointer; }
button:disabled { opacity: .4; }

.primary {
  width: 100%;
  padding: 14px;
  border: none;
  border-radius: 12px;
  background: var(--gradient);
  color: #fff;
  font-weight: 500;
  letter-spacing: .06em;
}
/* 线条风格的第二按钮：只有一圈发丝线 */
.primary.line {
  background: transparent;
  color: var(--ink);
  border: 1px solid var(--line-strong);
}
.ghost {
  background: none;
  border: none;
  color: var(--muted);
  font-size: 13px;
  padding: 4px;
}
.date-notice { display: flex; align-items: center; gap: 10px; padding: 8px 12px; background: rgba(208, 118, 110, .12); border-radius: 14px; font-size: 14px; }
.date-notice span { flex: 1; overflow-wrap: anywhere; max-height: 4.5em; overflow: auto; }
.date-notice button { flex: none; font-size: 13px; }
.chat { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 12px; padding-top: 12px; }

.invite {
  flex: none;
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 1px 12px;
  align-items: center;
  text-align: left;
  padding: 11px 14px;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 12px;
}
.invite-name { font-size: 13px; color: var(--muted); }
.invite-code {
  grid-row: 1 / span 2;
  grid-column: 2;
  font: 500 15px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
  letter-spacing: .16em;
  background: var(--gradient);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.invite-hint { font-size: 11px; color: #b8bec7; }

.thread {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 0 8px;
}
.bubble { max-width: 88%; word-break: break-word; }
/* 助手：不画气泡，只用一条左侧发丝线，像笔记本的边线 */
.bubble.assistant {
  align-self: stretch;
  padding-left: 14px;
  border-left: 2px solid var(--line-strong);
}
/* 用户：只画一圈线，不填色 */
.bubble.user {
  align-self: flex-end;
  white-space: pre-wrap;
  padding: 9px 14px;
  border: 1px solid var(--line-strong);
  border-radius: 14px 14px 4px 14px;
}
/* 对方说的：靠左，和「我」分得开。光靠左右还不够——
   两个人都用同一套气泡时，一眼看过去仍然像自己发的，所以上面还有名字。 */
.bubble.user.theirs {
  align-self: flex-start;
  border-radius: 14px 14px 14px 4px;
}
.who {
  display: block;
  margin-bottom: 4px;
  font-size: 11px;
  color: var(--muted);
  letter-spacing: .04em;
}
.older {
  flex: none;
  align-self: center;
  padding: 4px 10px;
  border: none;
  background: none;
  color: var(--muted);
  font-size: 12px;
}
.older:disabled { opacity: .4; }
.caret { color: var(--accent-b); animation: blink 1s steps(2) infinite; }
@keyframes blink { 50% { opacity: 0; } }

.status { margin: 0; font-size: 12px; color: var(--accent-a); letter-spacing: .04em; }
.error { margin: 0; font-size: 13px; color: #d9534f; }
.hint { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.7; }
.hint.center { text-align: center; padding: 40px 0; }

.composer {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
.dining-check { display: flex; align-items:center; gap:6px; color: var(--accent-a); background: transparent; border: 1px solid var(--line-strong); border-radius: 12px; padding: 8px; margin-top: 10px; font-size: 13px; }
.composer input { min-width: 0; flex: 1; border-bottom: none; padding: 10px 2px; }
.send {
  flex: none;
  padding: 9px 16px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--ink);
  font-size: 14px;
}

/* ── Markdown ───────────────────────────────────────────── */
.md { white-space: normal; font-size: 15px; line-height: 1.75; }
.md > *:first-child { margin-top: 0; }
.md > *:last-child { margin-bottom: 0; }
.md p { margin: 0 0 10px; }
.md strong { font-weight: 600; }
.md ul, .md ol { margin: 8px 0; padding-left: 18px; }
.md li { margin: 4px 0; }
.md code {
  background: #f1f3f6;
  border-radius: 4px;
  padding: 1px 5px;
  font-size: 13px;
}
.md pre {
  background: #f7f8fa;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  overflow-x: auto;
}
.md pre code { background: none; padding: 0; }
.md blockquote {
  margin: 8px 0;
  padding-left: 12px;
  border-left: 2px solid var(--line-strong);
  color: var(--muted);
}
.md a { color: var(--accent-a); }
.md hr { border: none; border-top: 1px solid var(--line); margin: 12px 0; }
.proposals { overflow-y:auto; max-height:40%; overflow-wrap:anywhere; display: flex; flex-direction: column; gap: 8px; margin: 0 0 8px; }
.proposal {
  padding: 14px 16px;
  border-radius: 20px;
  background:var(--panel);
  box-shadow:var(--edge);
}
.proposal-title { margin: 0; font-size: 13px; font-weight: 600; }
.proposal-meta { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
.proposal-content { margin: 6px 0 0; font-size: 15px; }
.proposal-actions { display: flex; gap: 8px; margin-top: 8px; }
.proposal-actions .send, .proposal-actions .older { width: auto; padding: 8px 16px; }
</style>

<style scoped>
.destination, .pending-row div { overflow-wrap: anywhere; min-width: 0; }
.pending-row { display: flex; align-items: center; justify-content: space-between; gap: 12px;
  border-top: 1px solid var(--line); padding: 12px 0; font-size: 14px; }
.pending-row small { display: block; margin-top: 5px; color: var(--muted); }
.pending-once p, .date-settings p { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.6; }
.pending-once button, .date-settings button { flex: none; min-height: 44px; font-size: 14px;
  border: 0; background: transparent; color: var(--accent-a); cursor: pointer; }
.date-settings button { background: #d6eee6; font-weight: 600; border-radius: 12px; }
.date-settings small:empty { display: none; }
.once {
  width: min(90vw, 384px); max-height: 86dvh; overflow: auto; margin: auto;
  border: 1px solid var(--line); border-radius: 22px; padding: 22px;
  color: var(--ink); background: white; box-shadow: 0 16px 60px #15171a24;
}
.once::backdrop { background: #15171a55; }
.once form, .once label { display: grid; gap: 16px; min-width: 0; }
.once-title { display: flex; align-items: center; gap: 9px; font-size: 18px; }
.once-title svg { width: 23px; color: var(--accent-a); }
.once-title span { margin-left: auto; font-size: 12px; color: var(--muted); }
.once label { gap: 7px; font-size: 13px; font-weight: 600; }
.once input {
  width: 100%; min-width: 0; border: 1px solid var(--line); border-radius: 12px;
  padding: 12px; font-size: 15px; font-weight: 400; background: var(--bg); color: var(--ink);
}
.once input:focus { outline: 2px solid var(--accent-a); outline-offset: 1px; }
.once small { color: var(--muted); font-size: 12px; line-height: 1.6; }
.once-actions { display: grid; grid-template-columns: 1fr 1.6fr; gap: 12px; }
.once-actions button { min-height: 44px; border-radius: 12px; font-size: 15px; }
.once-actions button:first-child { color: var(--ink); border: 1px solid var(--line-strong); background: white; }
.once-actions .primary { background: var(--gradient); color: white; border: none; }
</style>
