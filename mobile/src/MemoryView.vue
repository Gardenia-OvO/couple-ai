<script setup>
import { computed, onUnmounted, ref, watch } from "vue";

import { api } from "./api.js";
import { canDeleteMemory, memoryAbout, nameOf, shortDate } from "./labels.js";

const props = defineProps({
  space: { type: Object, default: null },
  me: { type: Object, default: null },
  members: { type: Array, default: () => [] },
  initialTab: { type: String, default: "private" },
  pause: { type: String, default: "" },
});

// 类别只是给 prompt 一个词，模型那边按 [类别] 展示。开放输入没必要，
// 五类覆盖了情侣场景里绝大多数会记下来的事。
const CATEGORIES = ["饮食", "纪念日", "喜好", "习惯", "其他"];

const rows = ref([]);
const visibility = ref("private");
const tab = ref(props.initialTab);
const groups = [
  { value: "private", label: "私人记忆" },
  { value: "shared", label: "共同记忆" },
];
const displayed = computed(() => rows.value.filter(row => row.visibility === tab.value));
const content = ref("");
const category = ref("其他");
const subject = ref("self");
const subjects = computed(() => {
  const partner = props.members.find(member => member.user_id !== props.me?.id);
  const mine = props.me?.display_name || props.me?.username || "我";
  const theirs = partner?.display_name || partner?.username || "对方";
  return [
    { value: "self", label: mine === theirs ? "我" : mine },
    { value: "partner", label: mine === theirs ? "对方" : theirs },
    { value: "both", label: "双方" },
  ];
});
const busy = ref(false);
const loading = ref(false);
const error = ref("");
const pauseText = computed(() => ({
  offline: "已离线，暂时隐藏对方共享的记忆。联网后自动核对。",
  checking: "正在核对共享权限…",
  failed: "暂时无法核对权限，已隐藏对方共享的记忆。稍后自动重试。",
})[props.pause]);

function keepMine() {
  rows.value = rows.value.filter(row => canDeleteMemory(row, props.me?.id));
}

// 重连或再次回到前台时立即重新核对，旧请求不能覆盖新列表或结束新请求的加载状态。
let currentLoad;
onUnmounted(() => currentLoad?.abort());
async function load() {
  currentLoad?.abort();
  if (props.pause) {
    keepMine();
    loading.value = false;
    return;
  }
  currentLoad = new AbortController();
  const { signal } = currentLoad;
  if (!props.space) {
    rows.value = [];
    loading.value = false;
    return;
  }
  loading.value = true;
  error.value = "";
  try {
    // 后端已经按「最近记的在前」排好了，前端不再排一次——
    // 两处排序规则一旦不一致，列表顺序和「哪条是刚记的」就会对不上
    const result = await api.memories(props.space.id, signal);
    if (!signal.aborted) rows.value = result;
  } catch (e) {
    if (signal.aborted) return;
    if (e.status) rows.value = [];
    else keepMine();
    error.value = e.message;
  } finally {
    if (!signal.aborted) loading.value = false;
  }
}

// 切空间就重新拉：记忆属于空间，上一段关系的忌口不该出现在这一段里
// App 以账号和空间为 key 重建组件。恢复前台及定时核对成员后同步撤回。
let pendingReload = false;
watch([() => props.members, () => props.pause], () => {
  pendingReload = busy.value && !props.pause;
  if (!pendingReload) load();
}, { immediate: true });
watch(busy, writing => {
  if (!writing && pendingReload) {
    pendingReload = false;
    load();
  }
});

async function add() {
  const text = content.value.trim();
  if (!text || props.pause || busy.value || loading.value) return;
  if (visibility.value === "shared" && !window.confirm(`将这条记忆共享给对方和对方的助手？\n\n${text}`)) return;
  busy.value = true;
  error.value = "";
  try {
    const created = await api.addMemory(props.space.id, text, category.value, subject.value, visibility.value);
    tab.value = created.visibility;
    visibility.value = "private";
    // 重复保存会返回已有记录，保留其原本的位置和记录者。
    if (rows.value.some(row => row.id === created.id)) {
      rows.value = rows.value.map(row => row.id === created.id ? created : row);
    } else {
      rows.value = [created, ...rows.value];
    }
    content.value = "";
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function changeVisibility(row) {
  if (!canDeleteMemory(row, props.me?.id) || props.pause || busy.value || loading.value) return;
  const next = row.visibility === "shared" ? "private" : "shared";
  const message = next === "shared" ? "共享给对方和对方的助手？" : "撤回共享？对方已看到的内容和以前的聊天仍会保留。";
  if (!window.confirm(`${message}\n\n${row.content}`)) return;
  busy.value = true;
  error.value = "";
  try {
    const updated = await api.updateMemory(row.id, { visibility: next }, row.etag);
    rows.value = rows.value.map(item => item.id === row.id ? updated : item);
    tab.value = updated.visibility;
  } catch (e) {
    if (e.code === "MemoryConflict" || e.code === "MemoryNotFound") {
      rows.value = [];
      await load();
      if (!error.value) error.value = "记忆已变化，未调整可见范围。请重新核对。";
    } else error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function remove(row) {
  if (!canDeleteMemory(row, props.me?.id) || props.pause || busy.value || loading.value) return;
  if (!window.confirm(`删掉这条记忆？\n\n${row.content}`)) return;
  busy.value = true;
  error.value = "";
  try {
    await api.deleteMemory(row.id, row.etag);
    rows.value = rows.value.filter((one) => one.id !== row.id);
  } catch (e) {
    if (e.code === "MemoryConflict" || e.code === "MemoryNotFound") {
      rows.value = [];
      await load();
      if (!error.value) error.value = "记忆已变化，本次未删除。请核对最新列表后再操作。";
      return;
    }
    // 403 会走到这里：比如两个人同时开着页面，对方刚被移出空间
    error.value = e.code === "NotMemoryOwner" ? "这条不是你记的，删不了" : e.message;
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="memory">
    <h2>记忆</h2>

    <div class="add">
      <label>
        <input
          v-model="content"
          aria-label="记忆内容"
          placeholder="记一条新记忆…"
          :disabled="busy"
          @keyup.enter="add"
        />
      </label>
      <div class="row">
        <label>
          <span class="label-line">记忆对象</span>
          <select v-model="subject" :disabled="busy">
            <option v-for="one in subjects" :key="one.value" :value="one.value"
              :disabled="one.value === 'partner' && members.length !== 2">{{ one.label }}</option>
          </select>
        </label>
        <label>
          <span class="label-line">类别</span>
          <select v-model="category" :disabled="busy">
            <option v-for="one in CATEGORIES" :key="one" :value="one">{{ one }}</option>
          </select>
        </label>
      </div>
      <div class="row">
        <label>
          <span class="label-line">查看权限</span>
          <select v-model="visibility" :disabled="busy">
            <option value="private">仅我和我的助手</option>
            <option value="shared" :disabled="members.length !== 2">双方和各自的助手</option>
          </select>
        </label>
        <button class="primary small" :disabled="!!pause || busy || loading || !content.trim() || (subject === 'partner' && members.length !== 2)" @click="add">
          {{ busy ? "…" : visibility === "shared" ? "共享" : "保存" }}
        </button>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
    </div>

    <div class="row groups">
      <button v-for="group in groups" :key="group.value" :aria-pressed="tab === group.value"
        @click="tab = group.value">{{ group.label }} · {{ rows.filter(r => r.visibility === group.value).length }}</button>
    </div>
    <div class="list">
      <p v-if="pauseText" class="hint center" role="status">{{ pauseText }}</p>
      <p v-else-if="loading" class="hint center">读取中…</p>
      <p v-else-if="!displayed.length" class="hint center">暂无记忆</p>

      <article v-for="row in displayed" :key="row.id" class="item">
        <div class="meta">
          <span class="tag">{{ memoryAbout(row) }}</span>
          <span class="tag">{{ row.category }}</span>
          <span>{{ nameOf(row.created_by, me?.id, members) }}</span>
          <span class="dot">·</span>
          <span>{{ shortDate(row.created_at) }}</span>
          <button v-if="canDeleteMemory(row, me?.id)" class="scope"
            :disabled="!!pause || busy || loading || (row.visibility === 'private' && members.length !== 2)"
            @click="changeVisibility(row)">{{ row.visibility === "shared" ? "撤回共享" : "共享" }}</button>
          <button
            v-if="canDeleteMemory(row, me?.id)"
            class="delete"
            :disabled="!!pause || busy || loading"
            @click="remove(row)"
          >
            删除
          </button>
        </div>
        <p class="content">{{ row.content }}</p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.memory {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-top: 12px;
  overflow-y: auto;
}
.hint { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.7; }
.hint.center { text-align: center; padding: 28px 0; }
.error { margin: 0; font-size: 13px; color: #d9534f; }

.add {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
}
label { display: flex; flex-direction: column; gap: 2px; }
.add .row { align-items: flex-end; }
.add .row label { flex: 1; min-width: 0; }
.label-line { padding-left: 2px; font-size: 12px; color: var(--muted); letter-spacing: .04em; }
input {
  width: 100%;
  padding: 8px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font-size: 16px; /* 小于 16px 时 iOS 会自动放大页面 */
}
input:focus { outline: none; border-bottom-color: var(--accent-a); }
input::placeholder { color: #b8bec7; }

.row { display: flex; align-items: center; gap: 10px; }
select {
  min-width: 0;
  width: 100%;
  text-overflow: ellipsis;
  padding: 5px 2px 8px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 15px;
}
.primary.small {
  flex: none;
  width: auto;
  padding: 9px 22px;
  border: none;
  border-radius: 999px;
  background: var(--gradient);
  color: #fff;
  font-size: 14px;
}
.primary.small:disabled { opacity: .4; }

.list {
  flex: 1;
  min-height: 110px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.item { padding: 12px 0; border-bottom: 1px solid var(--line); }
.item:last-child { border-bottom: none; }
.meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--muted);
}
.tag {
  padding: 1px 7px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  color: var(--ink);
}
.dot { color: #c4c9d1; }
.groups { background: var(--line); border-radius: 14px; padding: 4px; gap: 4px; }
.groups button { flex: 1; border: 0; border-radius: 11px; background: transparent; padding: 9px 0; color: var(--muted); }
.groups button[aria-pressed="true"] { background: var(--gradient); color: white; }
.meta { flex-wrap: wrap; }
.scope { margin-left: auto; background: none; border: none; color: var(--ink); font-size: 12px; }
.delete {
  padding: 2px 4px;
  border: none;
  background: none;
  color: var(--muted);
  font-size: 11px;
}
.delete:disabled { opacity: .4; }
.content { margin: 6px 0 0; font-size: 15px; line-height: 1.7; word-break: break-word; }
</style>
