<!-- 移动端第一版：先不追求好看，只把「登录 → 发一句话 → 看它一个字一个字长出来」跑通。 -->
<script setup>
import { onMounted, ref } from "vue";
import { api, streamChat } from "./api.js";

const token = ref(localStorage.getItem("token") || "");
const username = ref(localStorage.getItem("username") || "");
const password = ref("");
const spaceId = ref(null);

const input = ref("");
const answer = ref("");
const tool = ref("");
const pings = ref(0);
const busy = ref(false);
const error = ref("");

async function enter() {
  error.value = "";
  busy.value = true;
  try {
    await api.register(username.value, password.value);
    token.value = await api.login(username.value, password.value);
    localStorage.setItem("username", username.value);
    await pickSpace();
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function pickSpace() {
  const spaces = await api.mySpaces();
  spaceId.value = spaces.length ? spaces[0].id : (await api.createSpace("我们的空间")).id;
}

async function send() {
  const question = input.value.trim();
  if (!question || busy.value) return;

  input.value = "";
  answer.value = "";
  tool.value = "";
  pings.value = 0;
  error.value = "";
  busy.value = true;

  try {
    await streamChat(spaceId.value, question, {
      // 文字一到就追加 —— 这就是「边生成边给」在前端唯一要写的一行
      onDelta: (text) => {
        tool.value = "";
        answer.value += text;
      },
      onTool: (name) => {
        tool.value = name;
      },
      onPing: () => {
        pings.value += 1;
      },
    });
  } catch (e) {
    // 后端约定：中途失败时这一轮作废，已经拼出来的半句要丢掉
    answer.value = "";
    error.value = e.message;
  } finally {
    busy.value = false;
    tool.value = "";
  }
}

function signOut() {
  localStorage.removeItem("token");
  token.value = "";
  spaceId.value = null;
}

onMounted(async () => {
  if (!token.value) return;
  try {
    await pickSpace();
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

    <!-- 没登录：只有两个输入框 -->
    <section v-if="!token" class="card">
      <label>用户名<input v-model="username" autocomplete="username" /></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" /></label>
      <button :disabled="busy || !username || !password" @click="enter">
        {{ busy ? "连接中…" : "进入" }}
      </button>
      <p class="hint">第一次用会自动注册；之后用同样的用户名密码登录。</p>
    </section>

    <!-- 登录之后：一个输入框 + 一片输出区 -->
    <section v-else class="chat">
      <div class="answer" :class="{ empty: !answer }">
        {{ answer || "问点什么吧，比如「今天几号」。" }}
      </div>

      <p v-if="tool" class="status">正在查 {{ tool }}…</p>
      <p v-if="pings" class="status faint">心跳 ×{{ pings }}</p>
      <p v-if="error" class="error">{{ error }}</p>

      <div class="composer">
        <input
          v-model="input"
          placeholder="说点什么…"
          :disabled="busy"
          @keyup.enter="send"
        />
        <button :disabled="busy || !input.trim()" @click="send">
          {{ busy ? "…" : "发送" }}
        </button>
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
  padding: 16px 16px calc(16px + env(safe-area-inset-bottom));
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 0 16px;
}
h1 { font-size: 18px; margin: 0; font-weight: 600; letter-spacing: .02em; }
.card { display: flex; flex-direction: column; gap: 12px; }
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
button.link { background: none; border: none; color: var(--muted); font-weight: 400; }
.chat { display: flex; flex-direction: column; flex: 1; gap: 12px; }
.answer {
  flex: 1;
  min-height: 40vh;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--card);
  white-space: pre-wrap;
  word-break: break-word;
}
.answer.empty { color: var(--muted); }
.status { margin: 0; font-size: 13px; color: var(--accent); }
.status.faint { color: var(--muted); }
.error { margin: 0; font-size: 14px; color: #ff8f8f; }
.hint { margin: 0; font-size: 13px; color: var(--muted); }
.composer { display: flex; gap: 8px; }
.composer input { flex: 1; }
</style>
