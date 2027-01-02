<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { api } from "./api.js";
import { diningRange, diningWindow, slotLabel } from "./schedules.js";
import LensIcon from "./LensIcon.vue";

const props = defineProps({ start: String, minutes: Number });
const emit = defineEmits(["update:minutes"]);
const slot = computed(() => diningWindow(props.start, props.minutes));
const choices = [30, 60, 90, 120, 180];
const matches = ref([]);
const state = ref("");
const expanded = ref(false);
let pending;

function clear() {
  pending?.abort();
  matches.value = [];
  expanded.value = false;
  state.value = "";
}
async function check() {
  clear();
  if (!slot.value || document.hidden) return;
  if (navigator.onLine === false) {
    state.value = "failed";
    return;
  }
  const controller = pending = new AbortController();
  state.value = "loading";
  const timeout = setTimeout(() => {
    controller.abort();
    state.value = "failed";
  }, 8000);
  controller.signal.addEventListener("abort", () => clearTimeout(timeout), { once: true });
  try {
    const result = await api.checkDining(slot.value, controller.signal);
    if (controller.signal.aborted) return;
    if (!Array.isArray(result?.conflicts)) throw Error();
    matches.value = result.conflicts;
    state.value = "done";
  } catch {
    if (!controller.signal.aborted) state.value = "failed";
  } finally {
    clearTimeout(timeout);
  }
}
watch(slot, check, { flush: "sync" });
onMounted(() => {
  check();
  document.addEventListener("visibilitychange", check);
  window.addEventListener("online", check);
  window.addEventListener("offline", clear);
});
onUnmounted(() => {
  clear();
  document.removeEventListener("visibilitychange", check);
  window.removeEventListener("online", check);
  window.removeEventListener("offline", clear);
});
</script>

<template>
  <section v-if="slot" class="private-check" :class="{ overlap: matches.length, neutral: state !== 'done' }" aria-label="私人日程核对">
    <div class="check-head">
      <span><LensIcon name="lock" :size="15"/>仅自己可见</span>
      <select aria-label="私人核对时长" :value="minutes" @change="emit('update:minutes', Number($event.target.value))">
        <option v-if="!choices.includes(minutes)" :value="minutes">核对 {{ minutes }} 分钟</option>
        <option v-for="m in choices" :key="m" :value="m">核对 {{ m }} 分钟</option>
      </select>
    </div>
    <div class="check-result" role="status">
      <span>{{ diningRange(slot) }}</span>
      <span v-if="state === 'loading'">正在核对…</span>
      <button v-else-if="state === 'failed'" type="button" @click="check">核对失败，重试</button>
      <button v-else-if="matches.length" type="button" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ matches.length }} 项冲突 · {{ expanded ? '收起' : '查看' }}
      </button>
      <span v-else-if="state === 'done'"><LensIcon name="check" :size="15"/>我的日程无冲突</span>
    </div>
    <template v-if="expanded">
      <div v-for="(item,i) in matches" :key="i" class="private-item">
        <b>{{ item.title }}</b>
        <small>{{ slotLabel(item) }}</small>
      </div>
    </template>
  </section>
</template>

<style scoped>
.private-check { border-radius:17px; padding:9px 13px 12px; background:#d1ebdf94; color:var(--accent-a); box-shadow:var(--edge); font-size:13px }
.private-check.overlap { color:#78460e; background:#ffe7b1ad }
.private-check.neutral { color:var(--muted); background:var(--panel) }
.check-head,.check-result,.private-check span { display:flex; align-items:center; gap:5px; flex-wrap:wrap }
.check-head,.check-result { justify-content:space-between }
.check-head { font-size:12px; padding-bottom:5px }
.check-result { font-weight:600; font-variant-numeric:tabular-nums }
.private-check .check-head select { color:inherit; width:auto; max-width:100%; padding:6px 0; border:0; font-size:13px; font-weight:500; background:transparent }
.check-result button { color:inherit; padding:4px 0; background:none; border:none; font-size:13px; font-weight:600 }
.private-item { border-top:1px solid #78460e30; padding-top:8px; margin-top:8px; overflow-wrap:anywhere }
.private-item small { display:block; color:inherit; margin-top:3px }
</style>
