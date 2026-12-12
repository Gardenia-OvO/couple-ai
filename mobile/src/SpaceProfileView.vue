<!-- 空间资料：这个情侣空间共享的那一份。

     和「个人资料」的分工：
       · 个人资料 = 我的昵称/头像/手机号/生日/爱好，手机号只有我自己看得到；
       · 空间资料 = 空间名、纪念日、简介 + **双方公开资料卡片**。
     两个人读同一行 `couple_spaces`，所以谁改另一边都会看到。

     两个人都能改：这是两个人的空间，不该只有创建者能编辑。 -->
<script setup>
import { computed, reactive, ref, watch } from "vue";

import { api } from "./api.js";

const props = defineProps({
  space: { type: Object, default: null },
  members: { type: Array, default: () => [] },
  me: { type: Object, default: null },
});
const emit = defineEmits(["updated-space", "back", "left-space"]);

const form = reactive({ spacename: "", anniversary: "", description: "" });
const saving = ref(false);
const error = ref("");
const notice = ref("");
const copied = ref(false);
const leaving = ref(false);
const leaveError = ref("");

const full = computed(() => props.members.length >= 2);
const memberCount = computed(() => `${props.members.length}/2`);

function syncFrom(space) {
  form.spacename = space?.spacename || "";
  form.anniversary = space?.anniversary || "";
  form.description = space?.description || "";
}

// 和 ProfileView 同理：父组件打开空间资料页时会重新拉一次最新资料，
// 并且总是换一个新对象。盯对象本身才能看到伴侣刚改的纪念日/简介。
watch(() => props.space, (space) => syncFrom(space), { immediate: true });

const partner = computed(() =>
  props.members.find((one) => one.user_id !== props.me?.id),
);

const initialOf = (member) => (member?.display_name || member?.username || "?").slice(0, 1);

function roleLabel(role) {
  return role === "owner" ? "创建者" : "成员";
}

function flash(text) {
  notice.value = text;
  setTimeout(() => {
    if (notice.value === text) notice.value = "";
  }, 2400);
}

async function save() {
  error.value = "";
  if (!form.spacename.trim()) {
    error.value = "空间名称是必填项";
    return;
  }
  saving.value = true;
  try {
    const updated = await api.updateSpace(props.space.id, {
      spacename: form.spacename.trim(),
      anniversary: form.anniversary,
      description: form.description.trim(),
    });
    emit("updated-space", updated);
    syncFrom(updated);
    flash("空间资料已保存，Ta 那边刷新就能看到");
  } catch (e) {
    error.value = e.code === "InvalidProfile" ? e.message : e.message || "保存失败";
  } finally {
    saving.value = false;
  }
}

async function leaveSpace() {
  if (leaving.value) return;
  const message = full.value
    ? "退出后你就看不到这个空间的对话和记忆了。确定退出？"
    : "你是这个空间唯一的人，退出后空间和它的对话、记忆都会被删除。确定退出？";
  if (!window.confirm(message)) return;

  leaving.value = true;
  leaveError.value = "";
  try {
    await api.leaveSpace(props.space.id);
    emit("left-space", props.space.id);
  } catch (e) {
    leaveError.value = e.message || "退出失败";
  } finally {
    leaving.value = false;
  }
}

async function copyInvite() {
  const code = props.space?.invite_code;
  if (!code) return;
  try {
    await navigator.clipboard.writeText(code);
    copied.value = true;
    setTimeout(() => (copied.value = false), 1600);
  } catch {
    error.value = "浏览器不让复制，长按邀请码手动选中就行";
  }
}
</script>

<template>
  <section v-if="space" class="space-page">
    <div class="page-head">
      <button class="back" @click="emit('back')">← 返回</button>
      <h2>空间资料</h2>
      <p>这里的信息你们两个人看到的是同一份；谁改了，另一个人刷新后就能看到。</p>
    </div>

    <slot />
    <div class="card">
      <label>
        <span class="label-line">
          空间名称
          <em class="badge required">必填</em>
        </span>
        <input v-model="form.spacename" maxlength="30" placeholder="比如：小明 &amp; 小红" />
        <small>1–30 个字符，会显示在邀请卡和空间资料页。</small>
      </label>

      <label>
        <span class="label-line">
          纪念日
          <em class="badge optional">可选</em>
        </span>
        <input v-model="form.anniversary" type="date" />
        <small>在一起的第一天、领证日……你们自己定义。</small>
      </label>

      <label>
        <span class="label-line">
          空间简介
          <em class="badge optional">可选</em>
        </span>
        <textarea
          v-model="form.description"
          rows="3"
          maxlength="200"
          placeholder="一句话形容你们这个空间"
        ></textarea>
        <small>最多 200 个字符。</small>
      </label>

      <p v-if="error" class="error">{{ error }}</p>
      <p v-if="notice" class="notice">{{ notice }}</p>

      <button class="primary" :disabled="saving" @click="save">
        {{ saving ? "保存中…" : "保存空间资料" }}
      </button>
    </div>

    <button v-if="!full" class="invite" @click="copyInvite">
      <span class="invite-label">邀请码 · 还差 {{ 2 - members.length }} 个人</span>
      <span class="invite-code">{{ space.invite_code }}</span>
      <span class="invite-hint">{{ copied ? "已复制 ✓" : "轻触复制" }}</span>
    </button>
    <div v-else class="full-note">
      <span>空间已满 · 2/2</span>
      <small>邀请码已经不需要了，两个人都到齐了。</small>
    </div>

    <div class="card">
      <div class="section-head">
        <h3>我们</h3>
        <span class="hint">{{ memberCount }} 人 · 双方可见</span>
      </div>

      <article v-for="member in members" :key="member.user_id" class="member">
        <img v-if="member.avatar" class="avatar" :src="member.avatar" :alt="member.display_name" />
        <span v-else class="avatar avatar-fallback">{{ initialOf(member) }}</span>

        <div class="member-body">
          <p class="member-name">
            {{ member.display_name || member.username }}
            <em v-if="member.user_id === me?.id" class="you">我</em>
            <span class="role">{{ roleLabel(member.role) }}</span>
          </p>
          <p class="member-meta">
            <span>@{{ member.username }}</span>
            <span v-if="member.birthday">生日 {{ member.birthday }}</span>
            <span v-else>生日未填</span>
          </p>
          <p class="member-hobbies">{{ member.hobbies || "爱好还没填" }}</p>
        </div>
      </article>

      <p v-if="partner" class="hint">
        {{ partner.display_name || partner.username }} 的资料来自 Ta 的个人资料页，改完这边刷新就能看到。
      </p>
      <p v-else class="hint">对方还没加入这个空间。把上面的邀请码发给 Ta 就能进来。</p>
    </div>

    <div class="card danger">
      <div class="section-head">
        <h3>退出当前空间</h3>
      </div>
      <p class="hint">
        退出后你就看不到这里的对话和记忆了。如果这个空间只剩你一个人，
        空间本身也会被删除。
      </p>
      <button class="line danger-btn" :disabled="leaving" @click="leaveSpace">
        {{ leaving ? "退出中…" : "退出当前空间" }}
      </button>
      <p v-if="leaveError" class="error">{{ leaveError }}</p>
    </div>
  </section>
</template>

<style scoped>
.space-page {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px 0 8px;
}
.back {
  display: inline-flex;
  align-items: center;
  width: fit-content;
  margin-bottom: 10px;
  padding: 4px 8px 4px 0;
  border: none;
  background: none;
  color: var(--muted);
  font-size: 13px;
}
.page-head h2 { margin: 0 0 6px; font-size: 20px; font-weight: 600; letter-spacing: .02em; }
.page-head p { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.7; }

.card {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 16px 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
}
.section-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.section-head h3 { margin: 0; font-size: 15px; font-weight: 600; }

label { display: flex; flex-direction: column; gap: 6px; }
.label-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  color: var(--muted);
  letter-spacing: .04em;
}
.badge {
  font-style: normal;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  letter-spacing: .04em;
}
.badge.required { color: #c04a5c; border: 1px solid #f0c3ca; background: #fdf3f5; }
.badge.optional { color: var(--muted); border: 1px solid var(--line); }

input,
textarea {
  width: 100%;
  padding: 10px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 16px;
  resize: vertical;
}
input:focus,
textarea:focus { outline: none; border-bottom-color: var(--accent-a); }
input::placeholder,
textarea::placeholder { color: #b8bec7; }
small { font-size: 11px; color: var(--muted); line-height: 1.6; }

.primary {
  width: 100%;
  padding: 13px;
  border: none;
  border-radius: 12px;
  background: var(--gradient);
  color: #fff;
  font-weight: 500;
  letter-spacing: .04em;
}
.primary:disabled { opacity: .4; }
.line {
  width: 100%;
  padding: 13px;
  border: 1px solid var(--line-strong);
  border-radius: 12px;
  background: transparent;
  color: var(--ink);
  font-weight: 500;
  letter-spacing: .04em;
}
.line:disabled { opacity: .4; }
.danger { border-color: #f0c3ca; }
.danger-btn { color: #c04a5c; border-color: #f0c3ca; }

.invite {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 2px 12px;
  align-items: center;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: transparent;
}
.invite-label { font-size: 12px; color: var(--muted); }
.invite-code {
  grid-row: 1 / span 2;
  grid-column: 2;
  font: 500 17px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
  letter-spacing: .16em;
  background: var(--gradient);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.invite-hint { font-size: 11px; color: #b8bec7; }
.full-note {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 12px 14px;
  border: 1px dashed var(--line-strong);
  border-radius: 14px;
  color: var(--muted);
  font-size: 12px;
}
.full-note small { color: var(--muted); }

.member { display: flex; gap: 12px; padding: 2px 0; }
.avatar {
  flex: none;
  width: 48px;
  height: 48px;
  border-radius: 16px;
  object-fit: cover;
  background: #f1f3f6;
}
.avatar-fallback {
  display: grid;
  place-items: center;
  color: #fff;
  font-size: 19px;
  background: var(--gradient);
}
.member-body { min-width: 0; }
.member-name { margin: 0; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.you { font-style: normal; font-size: 10px; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 0 6px; }
.role { font-size: 10px; font-weight: 400; color: var(--muted); }
.member-meta { margin: 2px 0 0; font-size: 11px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 10px; }
.member-hobbies { margin: 4px 0 0; font-size: 13px; line-height: 1.6; word-break: break-word; }

.error { margin: 0; font-size: 13px; color: #d9534f; }
.notice { margin: 0; font-size: 13px; color: #3f8f68; }
.hint { margin: 0; font-size: 11px; color: var(--muted); line-height: 1.6; }
</style>
