<!-- 空间资料：这个情侣空间共享的那一份。

     和「个人资料」的分工：
       · 个人资料 = 我的昵称/头像/手机号/生日/爱好，手机号只有我自己看得到；
       · 空间资料 = 空间名、纪念日、简介 + **双方公开资料卡片**。
     旧版空间只展示当前成员重新填写的资料。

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
const leaveNotice = computed(() =>
  "退出后，原邀请码失效，空间内的对话和记忆将封存，暂时无法查看。本机将取消这个空间的提醒。" +
  (full.value ? "对方下次联网同步时会取消旧提醒。若没有其他空间，系统会为对方新建单人空间。" : ""),
);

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
  if (!window.confirm(leaveNotice.value + "\n\n确定退出？")) return;

  leaving.value = true;
  leaveError.value = "";
  const spaceId = props.space.id;
  try {
    await api.leaveSpace(spaceId);
    emit("left-space", spaceId);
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
  <section v-if="space" class="detail-page space-page">
    <div class="page-head">
      <button class="back" @click="emit('back')">← 返回</button>
      <h2>空间资料</h2>
      <p>空间名称、纪念日和介绍由两人共享。本机待提醒仅自己可见。</p>
    </div>

    <p v-if="space.invite_code === ''" class="hint">
      旧版资料无法确认属于哪段关系，已隐藏原值。这里仅显示当前成员重新填写的资料。
    </p>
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

    <button v-if="!full && space.invite_code" class="invite" @click="copyInvite">
      <span class="invite-label">邀请码 · 还差 {{ 2 - members.length }} 个人</span>
      <span class="invite-code">{{ space.invite_code }}</span>
      <span class="invite-hint">{{ copied ? "已复制 ✓" : "轻触复制" }}</span>
    </button>
    <div v-else-if="full" class="full-note">
      <span>空间已满 · 2/2</span>
      <small>邀请码已经不需要了，两个人都到齐了。</small>
    </div>
    <div v-else class="full-note">
      <span>旧邀请码已停用</span>
      <small>为保护过去的记录，旧版单人空间不再接受新成员。如需邀请，请退出后新建空间。</small>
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
      <p v-else-if="space.invite_code" class="hint">对方还没加入这个空间。把上面的邀请码发给 Ta 就能进来。</p>
    </div>

    <div class="card danger">
      <div class="section-head">
        <h3>退出当前空间</h3>
      </div>
      <p class="hint">
        {{ leaveNotice }}
      </p>
      <button class="line danger-btn" :disabled="leaving" @click="leaveSpace">
        {{ leaving ? "退出中…" : "退出当前空间" }}
      </button>
      <p v-if="leaveError" class="error">{{ leaveError }}</p>
    </div>
  </section>
</template>

<style scoped>
label { display: flex; flex-direction: column; gap: 6px; }
.badge {
  font-style: normal;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  letter-spacing: .04em;
}
.badge.required { color: #c04a5c; border: 1px solid #f0c3ca; background: #fdf3f5; }
.badge.optional { color: var(--muted); border: 1px solid var(--line); }

.danger { border-color: #f0c3ca; }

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
