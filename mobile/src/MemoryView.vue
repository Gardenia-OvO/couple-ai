<!-- 记忆管理页：这个空间记住了什么、补一条、删掉自己记错的。

     记忆是**关系级**的（挂在 space_id 上，不是 user_id）：小红记下的忌口，
     小明问晚饭时也该用上。所以页头写的是空间名，不是「我的记忆」。

     删除按钮只在「我记的」那几条上出现。后端对「同空间但不是你记的」
     也回 403 —— 隐藏按钮只是把规则提前显示出来，不是权限本身。 -->
<script setup>
import { ref, watch } from "vue";

import { api } from "./api.js";
import { canDeleteMemory, memoryAbout, nameOf, shortDate } from "./labels.js";

const props = defineProps({
  space: { type: Object, default: null },
  me: { type: Object, default: null },
  members: { type: Array, default: () => [] },
});

// 类别只是给 prompt 一个词，模型那边按 [类别] 展示。开放输入没必要，
// 五类覆盖了情侣场景里绝大多数会记下来的事。
const CATEGORIES = ["饮食", "纪念日", "喜好", "习惯", "其他"];

const rows = ref([]);
const content = ref("");
const category = ref("其他");
const subject = ref("self");
const SUBJECTS = [
  { value: "self", label: "关于我" },
  { value: "partner", label: "关于对方" },
  { value: "both", label: "关于我们俩" },
];
const busy = ref(false);
const loading = ref(false);
const error = ref("");

async function load() {
  if (!props.space) {
    rows.value = [];
    return;
  }
  loading.value = true;
  error.value = "";
  try {
    // 后端已经按「最近记的在前」排好了，前端不再排一次——
    // 两处排序规则一旦不一致，列表顺序和「哪条是刚记的」就会对不上
    rows.value = await api.memories(props.space.id);
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}

// 切空间就重新拉：记忆属于空间，上一段关系的忌口不该出现在这一段里
watch(() => props.space?.id, load, { immediate: true });

async function add() {
  const text = content.value.trim();
  if (!text || busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const created = await api.addMemory(props.space.id, text, category.value, subject.value);
    rows.value = [created, ...rows.value];
    content.value = "";
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

async function remove(row) {
  if (!canDeleteMemory(row, props.me?.id) || busy.value) return;
  if (!window.confirm(`删掉这条记忆？\n\n${row.content}`)) return;
  busy.value = true;
  error.value = "";
  try {
    await api.deleteMemory(row.id);
    rows.value = rows.value.filter((one) => one.id !== row.id);
  } catch (e) {
    // 403 会走到这里：比如两个人同时开着页面，对方刚被移出空间
    error.value = e.code === "NotMemoryOwner" ? "这条不是你记的，删不了" : e.message;
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="memory">
    <p class="hint">
      {{ space?.spacename }} 共同记住的事。问「今晚吃什么」时，这些会跟着问题一起给模型看。
    </p>

    <div class="add">
      <label>
        <span>记一条（忌口、纪念日、喜欢的东西…）</span>
        <input
          v-model="content"
          placeholder="比如：我不吃香菜"
          :disabled="busy"
          @keyup.enter="add"
        />
      </label>
      <div class="row">
        <select v-model="subject" :disabled="busy">
          <option v-for="one in SUBJECTS" :key="one.value" :value="one.value">{{ one.label }}</option>
        </select>
        <select v-model="category" :disabled="busy">
          <option v-for="one in CATEGORIES" :key="one" :value="one">{{ one }}</option>
        </select>
        <button class="primary small" :disabled="busy || !content.trim()" @click="add">
          {{ busy ? "…" : "记住" }}
        </button>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
    </div>

    <div class="list">
      <p v-if="loading" class="hint center">读取中…</p>
      <p v-else-if="!rows.length" class="hint center">还没有记下任何事。</p>

      <article v-for="row in rows" :key="row.id" class="item">
        <div class="meta">
          <span class="tag">{{ memoryAbout(row) }}</span>
          <span class="tag">{{ row.category }}</span>
          <span>{{ nameOf(row.created_by, me?.id, members) }}</span>
          <span class="dot">·</span>
          <span>{{ shortDate(row.created_at) }}</span>
          <button
            v-if="canDeleteMemory(row, me?.id)"
            class="delete"
            :disabled="busy"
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
  overflow: hidden;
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
label { display: flex; flex-direction: column; gap: 7px; }
label span { font-size: 12px; color: var(--muted); letter-spacing: .04em; }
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
  flex: 1;
  padding: 8px 2px;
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
  min-height: 0;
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
.delete {
  margin-left: auto;
  padding: 2px 4px;
  border: none;
  background: none;
  color: var(--muted);
  font-size: 11px;
}
.delete:disabled { opacity: .4; }
.content { margin: 6px 0 0; font-size: 15px; line-height: 1.7; word-break: break-word; }
</style>
