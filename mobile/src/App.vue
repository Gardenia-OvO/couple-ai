<!-- 移动端第一版：登录 → 建/加入空间 → 看历史 → 发消息 → 看着回答一个字一个字长出来。 -->
<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api, getApiBase, setApiBase, streamChat } from "./api.js";
import { renderMarkdown } from "./markdown.js";

const token = ref(localStorage.getItem("token") || "");
const username = ref(localStorage.getItem("username") || "");
const password = ref("");

// 当前空间：{ id, spacename, invite_code }。没有空间时是 null —— 说明
// 要么是刚注册的新人，要么还没拿到对方的邀请码。
const space = ref(null);
const spaceName = ref("");
const joinCode = ref("");
const copied = ref(false);

// 每一条：{ role: "user" | "assistant", content: string, streaming: bool }
const messages = ref([]);

const input = ref("");
const tool = ref("");
const pings = ref(0);
const busy = ref(false);
const error = ref("");
const scroller = ref(null);

const tailLength = computed(() => messages.value.at(-1)?.content.length ?? 0);

// 打包成 App 之后没有「同源」这个概念了（页面在 https://localhost），
// 必须告诉它后端在哪儿。默认用打包时注入的地址，也可以在界面里改，
// 这样换个 WiFi、IP 变了，不用重新打包。
const isPackaged = typeof window !== "undefined" && !!window.Capacitor;
const serverLabel = ref(getApiBase() || location.origin);

function editServer() {
  const next = window.prompt(
    "后端地址（这台手机要能访问到）",
    getApiBase() || "http://192.168.31.11:8000",
  );
  if (next === null) return;
  setApiBase(next);
  location.reload();
}

async function enter() {
  error.value = "";
  busy.value = true;
  try {
    await api.register(username.value, password.value);
    token.value = await api.login(username.value, password.value);
    localStorage.setItem("username", username.value);
    const spaces = await api.mySpaces();
    space.value = spaces[0] ?? null;
    await loadHistory();
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function createSpace() {
  error.value = "";
  busy.value = true;
  try {
    space.value = await api.createSpace(spaceName.value.trim() || "我们的空间");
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
    await loadHistory();
  } catch (e) {
    // 邀请码错了后端回 404，把话说明白，别只显示错误码
    error.value = e.message.includes("InviteCode") ? "邀请码不对，或者已经被换掉了" : e.message;
  } finally {
    busy.value = false;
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
    // http:// 不是安全上下文时浏览器不给剪贴板权限，退回到「长按手动选中」
    error.value = "浏览器不让复制，长按上面的邀请码手动选中就行";
  }
}

/** 历史以服务端为准：刷新页面、换设备，看到的是同一段对话。 */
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
  // 会话是**空间级**的：两个人聊的是同一个会话，不是各自一份历史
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

  // 先把「我说的」和「一个空的回答气泡」放上去，剩下的交给流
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
    await loadHistory(); // 后端已落库，拿它的版本覆盖
  } catch (e) {
    // 后端约定：中途失败这一轮作废、不落库，界面上也要整条去掉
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
  messages.value = [];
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
    const spaces = await api.mySpaces();
    space.value = spaces[0] ?? null;
    await loadHistory();
  } catch {
    signOut(); // token 过期（后端 24 小时），回登录页
  }
});
</script>

<template>
  <main>
    <header>
      <h1>Couple AI</h1>
      <button v-if="token" class="link" @click="signOut">退出</button>
    </header>

    <!-- ① 没登录 -->
    <section v-if="!token" class="card">
      <label>用户名<input v-model="username" autocomplete="username" /></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" /></label>
      <button :disabled="busy || !username || !password" @click="enter">
        {{ busy ? "连接中…" : "进入" }}
      </button>
      <p class="hint">第一次用会自动注册；之后用同样的用户名密码登录。</p>
      <button v-if="isPackaged" class="link server" @click="editServer">
        服务器：{{ serverLabel }}（点一下改）
      </button>
      <p v-if="error" class="error">{{ error }}</p>
    </section>

    <!-- ② 登录了但还没有空间：建一个，或凭邀请码加入 -->
    <section v-else-if="!space" class="card">
      <p class="hint">还没有情侣空间。两个人要看到彼此的对话，必须待在同一个空间里。</p>

      <label>新建一个空间<input v-model="spaceName" placeholder="比如：小明 &amp; 小红" /></label>
      <button class="create-space" :disabled="busy" @click="createSpace">创建空间</button>

      <hr />

      <label>或者：填对方给你的邀请码<input v-model="joinCode" placeholder="8 位邀请码，比如 AB3K9P2M" /></label>
      <button class="join-space" :disabled="busy || !joinCode.trim()" @click="joinSpace">
        加入 Ta 的空间
      </button>

      <p v-if="error" class="error">{{ error }}</p>
    </section>

    <!-- ③ 有空间了：邀请码 + 一列气泡 + 底下的输入框 -->
    <section v-else class="chat">
      <button class="invite" @click="copyInvite">
        <span class="invite-name">{{ space.spacename }}</span>
        <span class="invite-code">{{ space.invite_code }}</span>
        <span class="invite-hint">{{ copied ? "已复制 ✓" : "点一下复制邀请码" }}</span>
      </button>

      <div ref="scroller" class="thread">
        <p v-if="!messages.length" class="hint center">问点什么吧，比如「今天几号」。</p>

        <div v-for="(message, index) in messages" :key="index" class="bubble" :class="message.role">
          <div
            v-if="message.role === 'assistant'"
            class="md"
            v-html="renderMarkdown(message.content)"
          ></div>
          <template v-else>{{ message.content }}</template>
          <span v-if="message.streaming" class="caret">▋</span>
        </div>
      </div>

      <p v-if="tool" class="status">正在查 {{ tool }}…</p>
      <p v-if="pings" class="status faint">心跳 ×{{ pings }}</p>
      <p v-if="error" class="error">{{ error }}</p>

      <div class="composer">
        <input v-model="input" placeholder="说点什么…" :disabled="busy" @keyup.enter="send" />
        <button :disabled="busy || !input.trim()" @click="send">{{ busy ? "…" : "发送" }}</button>
      </div>
    </section>
  </main>
</template>

<style>
:root {
  color-scheme: dark;
  --bg: #0f1115;
  --card: #171a21;
  --line: #262b35;
  --text: #e6e8ee;
  --muted: #8b93a7;
  --accent: #6ea8fe;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font: 16px/1.6 -apple-system, "PingFang SC", "Hiragino Sans GB", sans-serif;
}
main {
  max-width: 640px;
  margin: 0 auto;
  padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
  height: 100dvh;
  display: flex;
  flex-direction: column;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0 12px;
  flex: none;
}
h1 { font-size: 18px; margin: 0; font-weight: 600; letter-spacing: .02em; }
.card { display: flex; flex-direction: column; gap: 12px; }
hr { border: none; border-top: 1px solid var(--line); width: 100%; margin: 4px 0; }
label { display: flex; flex-direction: column; gap: 6px; color: var(--muted); font-size: 14px; }
input {
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--text);
  font-size: 16px; /* 小于 16px 时 iOS 会自动放大页面 */
}
input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
button {
  padding: 12px 18px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--accent);
  color: #0b1020;
  font-size: 16px;
  font-weight: 600;
}
button:disabled { opacity: .45; }
button.link { background: none; border: none; color: var(--muted); font-weight: 400; padding: 4px; }
button.server { font-size: 12px; text-align: left; word-break: break-all; }

.chat { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; }

.invite {
  flex: none;
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 2px 10px;
  align-items: baseline;
  text-align: left;
  padding: 10px 14px;
  background: #12161d;
  border: 1px solid var(--line);
  color: var(--text);
}
.invite-name { font-size: 14px; color: var(--muted); }
.invite-code {
  grid-row: 1 / span 2;
  grid-column: 2;
  align-self: center;
  font: 700 17px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
  letter-spacing: .12em;
  color: #fff44f;
}
.invite-hint { font-size: 12px; color: var(--muted); }

.thread {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-bottom: 4px;
}
.bubble {
  max-width: 88%;
  padding: 10px 14px;
  border-radius: 14px;
  word-break: break-word;
}
.bubble.user { white-space: pre-wrap; }
.bubble.user {
  align-self: flex-end;
  background: #24344d;
  border: 1px solid #2f4463;
}
.bubble.assistant {
  align-self: flex-start;
  background: var(--card);
  border: 1px solid var(--line);
}
.caret { color: var(--accent); animation: blink 1s steps(2) infinite; }
@keyframes blink { 50% { opacity: 0; } }
.status { margin: 0; font-size: 13px; color: var(--accent); }
.status.faint { color: var(--muted); }
.error { margin: 0; font-size: 14px; color: #ff8f8f; }
.hint { margin: 0; font-size: 13px; color: var(--muted); }
.hint.center { text-align: center; padding: 32px 0; }
.composer { display: flex; gap: 8px; flex: none; }
.composer input { flex: 1; }

/* ── Markdown 渲染出来的东西 ───────────────────────────── */
.md { white-space: normal; }
.md > *:first-child { margin-top: 0; }
.md > *:last-child { margin-bottom: 0; }
.md p { margin: 0 0 8px; }
.md strong { color: #fff; }
.md ul, .md ol { margin: 6px 0; padding-left: 20px; }
.md li { margin: 3px 0; }
.md code {
  background: #0b0e13;
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 1px 5px;
  font-size: 14px;
}
.md pre {
  background: #0b0e13;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  overflow-x: auto;
}
.md pre code { border: none; padding: 0; background: none; }
.md blockquote {
  margin: 6px 0;
  padding-left: 10px;
  border-left: 3px solid var(--line);
  color: var(--muted);
}
.md a { color: var(--accent); }
.md hr { border: none; border-top: 1px solid var(--line); margin: 10px 0; }
</style>
