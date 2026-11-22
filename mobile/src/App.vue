<!-- 移动端：登录 / 注册 → 建或加入空间 → 看历史 → 流式对话。 -->
<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api, getApiBase, setApiBase, streamChat } from "./api.js";
import { renderMarkdown } from "./markdown.js";

const token = ref(localStorage.getItem("token") || "");
const username = ref(localStorage.getItem("username") || "");
const password = ref("");

// 登录和注册是**两件事**，各有一个按钮：以前合成一个「进入」，
// 结果谁也不知道自己是在注册还是在登录。
const mode = ref("login");

// 密码规则：英文字符 / 大写字母 / 小写字母 / 数字，四类里至少占三类。
// 登录时不管——老账号的密码可能是按旧规则来的，拦下来会让人登不进去。
const PASSWORD_RULE = "密码至少需要包含英文字符、大写英文字母、小写英文字母、数字中的三项";
const PASSWORD_GROUPS = [/[A-Za-z]/, /[A-Z]/, /[a-z]/, /[0-9]/];

function passwordIsWeak(value) {
  return PASSWORD_GROUPS.filter((re) => re.test(value)).length < 3;
}

const space = ref(null);
const spaces = ref([]);              // 我加入的所有空间，多于一个时界面给个下拉切换
const spaceName = ref("");
const joinCode = ref("");            // 「还没有空间」那一步的邀请码输入
const registerInviteCode = ref("");  // 注册表单里的可选项：填了就直接进对方空间
const otherInviteCode = ref("");     // 已经在空间里时，再加入/切换到另一个空间
const joinError = ref("");           // 加入空间失败只提示在这一小块，不污染对话区
const copied = ref(false);

const messages = ref([]);
const input = ref("");
const tool = ref("");
const pings = ref(0);
const busy = ref(false);
const error = ref("");
const scroller = ref(null);

const tailLength = computed(() => messages.value.at(-1)?.content.length ?? 0);

// 打包成 App 后页面在 http://localhost，必须告诉它后端在哪
const isPackaged = typeof window !== "undefined" && !!window.Capacitor;
const serverLabel = ref(getApiBase() || location.origin);

function editServer() {
  const next = window.prompt("后端地址（这台手机要能访问到）", getApiBase() || "http://192.168.1.10:8000");
  if (next === null) return;
  setApiBase(next);
  location.reload();
}

function switchMode(next) {
  mode.value = next;
  error.value = "";
  joinError.value = "";
  password.value = "";
}

async function refreshSpaces() {
  spaces.value = await api.mySpaces();
  return spaces.value;
}

async function submitAuth() {
  error.value = "";
  // 注册前先按同一套规则检查一遍：省一次往返，也不用等后端 400 才知道格式不对
  if (mode.value === "register" && passwordIsWeak(password.value)) {
    error.value = PASSWORD_RULE;
    return;
  }
  busy.value = true;
  try {
    const isRegister = mode.value === "register";
    if (isRegister) {
      await api.register(username.value.trim(), password.value);
    }
    token.value = await api.login(username.value.trim(), password.value);
    localStorage.setItem("username", username.value.trim());
    password.value = "";

    let joined = null;
    if (isRegister && registerInviteCode.value.trim()) {
      // 邀请码填错不该把刚注册好的账号也一起否掉：账号已经建好、token 也有了，
      // 这里只把用户带到「还没有空间」那一步，让他重填或直接建一个。
      try {
        joined = await api.joinSpace(registerInviteCode.value.trim());
      } catch (e) {
        joinCode.value = registerInviteCode.value.trim();
        registerInviteCode.value = "";
        error.value = describeInviteError(e, "注册成功，但");
        return;
      }
      registerInviteCode.value = "";
    }

    await refreshSpaces();
    space.value = joined ?? spaces.value[0] ?? null;
    await loadHistory();
  } catch (e) {
    error.value = describeAuthError(e);
  } finally {
    busy.value = false;
  }
}

function describeAuthError(e) {
  if (e.code === "UsernameAlreadyExist" || e.status === 409) return "该用户名已被使用";
  if (e.code === "InvalidPassword") return PASSWORD_RULE;
  if (e.status === 401) return "用户名或密码错误";
  return e.message || "请求失败，检查一下服务器地址";
}

function describeInviteError(e, prefix = "") {
  const reason = e.code === "InvalidInviteCode" ? "邀请码不对，或者已经被换掉了" : e.message;
  return prefix + reason;
}

async function createSpace() {
  error.value = "";
  busy.value = true;
  try {
    space.value = await api.createSpace(spaceName.value.trim() || "我们的空间");
    await refreshSpaces();
    await loadHistory();
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function joinSpace() {
  error.value = "";
  busy.value = true;
  try {
    space.value = await api.joinSpace(joinCode.value.trim());
    joinCode.value = "";
    await refreshSpaces();
    await loadHistory();
  } catch (e) {
    error.value = describeInviteError(e);
  } finally {
    busy.value = false;
  }
}

// 已经在某个空间里时，加入/切换到另一个空间（比如先自己建了一个，后来拿到对方的码）
async function joinOtherSpace() {
  const code = otherInviteCode.value.trim();
  if (!code || busy.value) return;
  error.value = "";
  joinError.value = "";
  busy.value = true;
  try {
    space.value = await api.joinSpace(code);
    otherInviteCode.value = "";
    await refreshSpaces();
    await loadHistory();
  } catch (e) {
    joinError.value = describeInviteError(e);
  } finally {
    busy.value = false;
  }
}

async function switchSpace(spaceId) {
  const next = spaces.value.find((one) => one.id === Number(spaceId));
  if (!next || next.id === space.value?.id) return;
  error.value = "";
  joinError.value = "";
  space.value = next;
  await loadHistory();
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

async function loadHistory() {
  if (!space.value) {
    messages.value = [];
    return;
  }
  const conversations = await api.conversations(space.value.id);
  if (!conversations.length) {
    messages.value = [];
    return;
  }
  // 会话是**空间级**的：两个人聊的是同一个会话
  const page = await api.messages(conversations[0].id, 50);
  messages.value = page.items.map((m) => ({ role: m.role, content: m.content, streaming: false }));
}

async function send() {
  const question = input.value.trim();
  if (!question || busy.value || !space.value) return;

  input.value = "";
  error.value = "";
  tool.value = "";
  pings.value = 0;
  busy.value = true;

  messages.value.push({ role: "user", content: question, streaming: false });
  messages.value.push({ role: "assistant", content: "", streaming: true });
  const index = messages.value.length - 1;

  try {
    await streamChat(space.value.id, question, {
      onDelta: (text) => {
        tool.value = "";
        messages.value[index].content += text;
      },
      onTool: (name) => {
        tool.value = name;
      },
      onPing: () => {
        pings.value += 1;
      },
    });
    messages.value[index].streaming = false;
    await loadHistory();
  } catch (e) {
    messages.value.splice(index - 1, 2);
    error.value = e.message;
  } finally {
    busy.value = false;
    tool.value = "";
  }
}

function signOut() {
  localStorage.removeItem("token");
  token.value = "";
  space.value = null;
  spaces.value = [];
  messages.value = [];
  joinCode.value = "";
  otherInviteCode.value = "";
  joinError.value = "";
}

function scrollToBottom() {
  nextTick(() => {
    const element = scroller.value;
    if (element) element.scrollTop = element.scrollHeight;
  });
}

watch([() => messages.value.length, tailLength], scrollToBottom);

onMounted(async () => {
  if (!token.value) return;
  try {
    await refreshSpaces();
    space.value = spaces.value[0] ?? null;
    await loadHistory();
  } catch {
    signOut();
  }
});
</script>

<template>
  <main>
    <header>
      <div class="brand">
        <img src="/apple-touch-icon.png" alt="" />
        <span>Couple AI</span>
      </div>
      <button v-if="token" class="ghost" @click="signOut">退出</button>
    </header>

    <!-- ① 登录 / 注册：两个标签页，各一个按钮 -->
    <section v-if="!token" class="centered">
      <div class="auth">
        <div class="tabs">
          <button :class="{ on: mode === 'login' }" @click="switchMode('login')">登录</button>
          <button :class="{ on: mode === 'register' }" @click="switchMode('register')">注册</button>
        </div>

        <label>
          <span>用户名</span>
          <input v-model="username" autocomplete="username" />
        </label>
        <label>
          <span>密码</span>
          <input v-model="password" type="password" autocomplete="current-password" />
        </label>
        <label v-if="mode === 'register'">
          <span>邀请码（可选）</span>
          <input v-model="registerInviteCode" autocomplete="off" />
        </label>

        <button class="primary" :disabled="busy || !username || !password" @click="submitAuth">
          {{ busy ? "请稍候…" : mode === "login" ? "登录" : "注册并登录" }}
        </button>

        <p v-if="error" class="error">{{ error }}</p>
        <p class="hint">
          {{
            mode === "login"
              ? "还没有账号？点上面的「注册」。"
              : "注册成功后会自动登录；填了邀请码就直接进入对方的空间。"
          }}
        </p>
        <button v-if="isPackaged" class="ghost small" @click="editServer">
          服务器：{{ serverLabel }}
        </button>
      </div>
    </section>

    <!-- ② 还没有空间 -->
    <section v-else-if="!space" class="centered">
      <div class="auth">
        <p class="hint">还没有情侣空间。两个人要看到彼此的话，必须待在同一个空间里。</p>

        <label>
          <span>新建一个空间</span>
          <input v-model="spaceName" placeholder="比如：小明 &amp; 小红" />
        </label>
        <button class="primary line create-space" :disabled="busy" @click="createSpace">创建空间</button>

        <div class="divider"><span>或者</span></div>

        <label>
          <span>填对方给的邀请码</span>
          <input v-model="joinCode" placeholder="8 位，比如 AB3K9P2M" />
        </label>
        <button class="primary line join-space" :disabled="busy || !joinCode.trim()" @click="joinSpace">
          加入 Ta 的空间
        </button>

        <p v-if="error" class="error">{{ error }}</p>
      </div>
    </section>

    <!-- ③ 有空间：邀请码 + 对话 -->
    <section v-else class="chat">
      <button class="invite" @click="copyInvite">
        <span class="invite-name">{{ space.spacename }}</span>
        <span class="invite-code">{{ space.invite_code }}</span>
        <span class="invite-hint">{{ copied ? "已复制 ✓" : "轻触复制邀请码" }}</span>
      </button>

      <!-- 自己已经有空间，也可以填别人的码加进去；多于一个空间时这里还能切换 -->
      <details class="join-other">
        <summary>加入 / 切换空间</summary>
        <div class="join-body">
          <label v-if="spaces.length > 1" class="join-pick">
            <span>我的空间</span>
            <select
              :value="space.id"
              :disabled="busy"
              @change="switchSpace($event.target.value)"
            >
              <option v-for="one in spaces" :key="one.id" :value="one.id">{{ one.spacename }}</option>
            </select>
          </label>
          <div class="join-row">
            <input
              v-model="otherInviteCode"
              autocomplete="off"
              placeholder="填写对方的邀请码"
              :disabled="busy"
              @keyup.enter="joinOtherSpace"
            />
            <button class="send" :disabled="busy || !otherInviteCode.trim()" @click="joinOtherSpace">
              {{ busy ? "…" : "加入" }}
            </button>
          </div>
          <p v-if="joinError" class="error">{{ joinError }}</p>
        </div>
      </details>

      <div ref="scroller" class="thread">
        <p v-if="!messages.length" class="hint center">问点什么吧，比如「今天几号」。</p>

        <div v-for="(message, index) in messages" :key="index" class="bubble" :class="message.role">
          <div
            v-if="message.role === 'assistant'"
            class="md"
            v-html="renderMarkdown(message.content)"
          ></div>
          <template v-else>{{ message.content }}</template>
          <span v-if="message.streaming" class="caret">|</span>
        </div>
      </div>

      <p v-if="tool" class="status">正在查 {{ tool }}…</p>
      <p v-if="pings" class="status faint">心跳 ×{{ pings }}</p>
      <p v-if="error" class="error">{{ error }}</p>

      <div class="composer">
        <input v-model="input" placeholder="说点什么…" :disabled="busy" @keyup.enter="send" />
        <button class="send" :disabled="busy || !input.trim()" @click="send">
          {{ busy ? "…" : "发送" }}
        </button>
      </div>
    </section>
  </main>
</template>

<style>
/* 简约线条风：接近白的底、发丝线、大量留白；
   唯一的彩色是图标上的蓝→粉渐变，只用在主按钮和光标上。 */
:root {
  color-scheme: light;
  --bg: #fbfbfc;
  --ink: #15171a;
  --muted: #7b838f;
  --line: #e6e8ec;
  --line-strong: #d3d7de;
  --accent-a: #7c8cf8;
  --accent-b: #f78fb3;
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
  font: 16px/1.65 -apple-system, "PingFang SC", "Hiragino Sans GB", sans-serif;
}
main {
  max-width: 560px;
  margin: 0 auto;
  /* 顶部留出状态栏/刘海的高度：少了这一行，内容会贴着屏幕最上沿 */
  padding: calc(var(--safe-top) + 10px) 22px calc(var(--safe-bottom) + 12px);
  height: 100dvh;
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
.brand { display: flex; align-items: center; gap: 9px; }
.brand img { width: 24px; height: 24px; border-radius: 7px; }
.brand span { font-size: 15px; font-weight: 500; letter-spacing: .14em; text-transform: uppercase; }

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
.auth { width: 100%; display: flex; flex-direction: column; gap: 18px; }

.tabs { display: flex; gap: 22px; border-bottom: 1px solid var(--line); }
.tabs button {
  flex: none;
  background: none;
  border: none;
  padding: 0 0 10px;
  font-size: 16px;
  color: var(--muted);
  position: relative;
}
.tabs button.on { color: var(--ink); }
.tabs button.on::after {
  content: "";
  position: absolute;
  left: 0; right: 0; bottom: -1px;
  height: 2px;
  background: var(--gradient);
  border-radius: 2px;
}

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
.ghost.small { font-size: 12px; text-align: left; word-break: break-all; }

.divider {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--muted);
  font-size: 12px;
}
.divider::before, .divider::after {
  content: "";
  flex: 1;
  height: 1px;
  background: var(--line);
}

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

/* 有空间之后再加/切换空间：默认折叠，只占一行，不抢对话区的高度 */
.join-other {
  flex: none;
  padding: 0 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
}
.join-other summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 0;
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
  list-style: none;
}
.join-other summary::-webkit-details-marker { display: none; }
.join-other summary::after { content: "＋"; color: #b8bec7; }
.join-other[open] summary::after { content: "－"; }
.join-body { display: flex; flex-direction: column; gap: 12px; padding-bottom: 14px; }
.join-row { display: flex; align-items: center; gap: 8px; }
.join-row input { flex: 1; padding: 8px 2px; font-size: 15px; }
.join-pick select {
  width: 100%;
  padding: 8px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 15px;
}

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
.caret { color: var(--accent-b); animation: blink 1s steps(2) infinite; }
@keyframes blink { 50% { opacity: 0; } }

.status { margin: 0; font-size: 12px; color: var(--accent-a); letter-spacing: .04em; }
.status.faint { color: var(--muted); }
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
.composer input { flex: 1; border-bottom: none; padding: 10px 2px; }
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
</style>
