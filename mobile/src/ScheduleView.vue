<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { api } from "./api.js";
import { localMinute } from "./once.js";
import { asEvent, asTarget, deviceZone, moveDay, ruleLabel, slotLabel, today } from "./schedules.js";

const props = defineProps({ entry: Object });
defineEmits(["back"]);
const mode = ref(props.entry?.mode || "list");
const day = ref(props.entry?.day || today());
const zone = deviceZone();
const rows = ref([]);
const instruction = ref(props.entry?.text || "");
const editing = ref(null);
const draft = ref(null);
const conflicts = ref(null);
const busy = ref(false);
const error = ref("");
const status = ref("");
const panel = ref(null);
const dining = computed(() => mode.value === "dining");
const single = computed(() => editing.value?.frequency !== "once" && !!editing.value);
const pageTitle = computed(() => {
  if (mode.value === "list") return "私人日程";
  if (dining.value) return "检查约饭时段";
  if (draft.value) return label.value;
  if (single.value) return "只改本次";
  return editing.value ? "修改日程" : "新建日程";
});
const label = computed(() => {
  const change = draft.value?.change;
  if (!change?.target) return "新增私人日程";
  if (change.target.original) return change.event ? "只改本次" : "仅取消本次";
  if (change.event) return "修改日程";
  return single.value ? "删除整组日程及所有例外" : "删除日程";
});
function empty() {
  return { title: "", start: "", end: "", zone, frequency: "once", interval: 1, until: null };
}
const form = ref(empty());
let read;
let active = true;
onUnmounted(() => { active = false; read?.abort(); });

function showError(e) {
  error.value = e.status === 422 && e.message.includes("[object")
    ? "请检查标题、起止时间、时区和重复间隔。" : e.message || "操作失败，请重试。";
}
async function refresh() {
  read?.abort();
  const controller = read = new AbortController();
  rows.value = [];
  busy.value = true;
  error.value = "";
  try {
    const list = await api.scheduleList({ day: day.value, zone, days: 7 }, controller.signal);
    if (!controller.signal.aborted) rows.value = list;
  } catch (e) {
    if (!controller.signal.aborted) showError(e);
  } finally {
    if (!controller.signal.aborted) busy.value = false;
  }
}
function open(next, row = null) {
  status.value = error.value = instruction.value = "";
  draft.value = conflicts.value = null;
  editing.value = row;
  form.value = row ? asEvent(row) : empty();
  mode.value = next;
  panel.value?.scrollTo(0, 0);
  if (next === "list") refresh();
}
async function run(task) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  conflicts.value = null;
  try {
    await task();
  } catch (e) {
    showError(e);
  } finally {
    busy.value = false;
    panel.value?.scrollTo(0, 0);
  }
}
function assist() {
  return run(async () => {
    const answer = await api.scheduleAssistant(instruction.value.trim(), form.value.zone, dining.value);
    if (answer.question) {
      error.value = answer.question;
    } else if (dining.value) {
      Object.assign(form.value, answer.slot);
      conflicts.value = answer.conflicts;
    } else {
      form.value = { ...answer.change.event };
      draft.value = answer;
    }
  });
}
function preview() {
  return run(async () => {
    const { start, end, zone, frequency } = form.value;
    if (dining.value) {
      conflicts.value = (await api.checkDining({ start, end, zone })).conflicts;
      return;
    }
    const event = { ...form.value };
    if (frequency === "once") event.interval = 1;
    if (frequency === "once" || !event.until) event.until = null;
    draft.value = await api.scheduleDraft({
      event, target: editing.value ? asTarget(editing.value, single.value) : null,
    });
  });
}
function remove(row, once) {
  open("draft", row);
  return run(async () => {
    draft.value = await api.scheduleDraft({ target: asTarget(row, once) });
  });
}
function confirm() {
  return run(async () => {
    const event = draft.value.change.event;
    const result = await api.confirmSchedule(draft.value);
    if (!active || !result.saved) return;
    if (event) day.value = localMinute(new Date(result.start)).slice(0, 10);
    mode.value = "list";
    status.value = event ? "日程已保存" : draft.value.change.target.original ? "已取消本次" : "日程已删除";
    editing.value = draft.value = null;
    instruction.value = "";
    form.value = empty();
    await refresh();
  });
}
function shift(count) {
  const next = count && day.value ? moveDay(day.value, count) : today();
  if (next < "1900-01-01" || next > "9997-12-31") return;
  day.value = next;
  refresh();
}
onMounted(() => {
  if (mode.value === "list") refresh();
  else if (instruction.value) assist();
  else if (props.entry?.row) open("draft", props.entry.row);
  else if (props.entry?.day) {
    form.value.start = day.value + "T19:00";
    form.value.end = day.value + "T20:00";
  }
});
</script>

<template>
  <section class="detail-page calendar" ref="panel">
    <div class="page-head">
      <button class="back" :disabled="busy" @click="mode === 'list' ? $emit('back') : open('list')">← 返回</button>
      <h2>{{ pageTitle }}</h2>
      <p v-if="dining">检查时段不会发送邀请。</p>
      <p v-else-if="draft">草稿有效期 30 分钟</p>
      <p v-else-if="single">本次原定 {{ editing.original }} 开始，其他日期不变。</p>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="status" class="status" role="status">{{ status }}</p>

    <template v-if="mode === 'list'">
      <div class="actions">
        <button class="primary" :disabled="busy" @click="open('draft')">＋ 新建日程</button>
        <button class="line" :disabled="busy" @click="open('dining')">检查约饭时段</button>
      </div>
      <div class="range">
        <button aria-label="上七天" @click="shift(-7)">‹</button>
        <input type="date" aria-label="查询起始日" v-model="day" min="1900-01-01" max="9997-12-31" required @change="day ? refresh() : shift(0)" />
        <button aria-label="下七天" @click="shift(7)">›</button>
        <button @click="shift(0)">今天</button>
      </div>
      <p class="hint">查询范围 7 天 · {{ zone }}</p>
      <p v-if="busy">正在读取日程…</p>
      <p v-else-if="error"><button class="ghost" @click="refresh">重新读取</button></p>
      <div v-else-if="!rows.length" class="empty hint center">
        <strong>这 7 天还没有安排</strong>
      </div>
      <article class="card" v-for="row in rows" :key="row.id + row.original">
        <small>{{ ruleLabel(row) }}{{ row.modified ? ' · 已改期，原定 ' + row.original : '' }}</small>
        <div class="section-head"><h3>{{ row.title }}</h3></div>
        <div>{{ slotLabel(row) }}</div>
        <div class="links">
          <button :disabled="busy" @click="open('draft', row)">{{ row.frequency === 'once' ? '修改' : '只改本次' }}</button>
          <button v-if="row.frequency !== 'once'" :disabled="busy" @click="remove(row, true)">取消本次</button>
          <button class="danger-btn" :disabled="busy" @click="remove(row, false)">{{ row.frequency === 'once' ? '删除' : '删除整组' }}</button>
        </div>
      </article>
    </template>

    <template v-else-if="draft">
      <p v-if="editing">原安排 · {{ editing.title }}<br />{{ slotLabel(editing) }}<br />{{ ruleLabel(editing) }}</p>
      <article class="card" v-if="draft.change.event">
        <div class="section-head"><h3>{{ draft.change.event.title }}</h3></div>
        <div>{{ slotLabel(draft.change.event) }}</div>
        <small>{{ ruleLabel(draft.change.event) }}</small>
        <p v-if="draft.change.event.frequency !== 'once'">按当地时间重复。时钟跳过该时刻时跳过本次，回拨时取第一次。</p>
      </article>
      <p v-if="draft.change.target?.original">仅影响原定 {{ draft.change.target.original }} 开始的这一次。</p>
      <p v-else-if="!draft.change.event" class="danger-btn">删除后无法恢复。</p>
      <button :class="draft.change.event ? 'primary' : 'line danger-btn'" :disabled="busy" @click="confirm">{{ draft.change.event ? '确认保存' : draft.change.target.original ? '确认取消本次' : '确认删除' }}</button>
      <button class="line" v-if="draft.change.event" :disabled="busy" @click="draft = null; error = ''">返回修改</button>
      <button class="ghost" :disabled="busy" @click="open('list')">放弃草稿</button>
    </template>

    <template v-else>
      <article class="card" v-if="conflicts !== null" aria-live="polite">
        <strong>{{ conflicts.length ? "和你的私人日程重叠" : "该时段与你的日程无重叠" }}</strong>
        <p v-for="(item, index) in conflicts" :key="index">{{ item.title }}<br />{{ slotLabel(item) }}</p>
      </article>
      <fieldset :disabled="busy">
        <form v-if="!editing" class="card assist" @submit.prevent="assist">
          <label><span class="label-line">告诉助理</span>
            <input v-model="instruction" maxlength="500" required @input="conflicts = null"
              :placeholder="dining ? '明天 18:30 到 20:00 约饭' : '每周三 19:00 到 20:00 游泳'" />
          </label>
          <button class="line" :disabled="!instruction.trim()">{{ dining ? "识别并检查" : "生成草稿" }}</button>
        </form>
        <form class="card" @submit.prevent="preview" @input="conflicts = null">
          <label v-if="!dining"><span class="label-line">标题</span><input v-model.trim="form.title" required maxlength="120" /></label>
          <label><span class="label-line">开始</span><input type="datetime-local" v-model="form.start" required /></label>
          <label><span class="label-line">结束</span><input type="datetime-local" v-model="form.end" required /></label>
          <label><span class="label-line">时区</span><input v-model.trim="form.zone" :disabled="single" required placeholder="Asia/Shanghai" /></label>
          <template v-if="!dining && !single">
            <label><span class="label-line">重复</span>
              <select aria-label="重复" v-model="form.frequency">
                <option value="once">不重复</option><option value="daily">每天</option><option value="weekly">每周</option>
              </select>
            </label>
            <template v-if="form.frequency !== 'once'">
              <label><span class="label-line">间隔（{{ form.frequency === 'daily' ? '天' : '周' }}）</span><input type="number" min="1" max="52" required v-model.number="form.interval" /></label>
              <label><span class="label-line">截止日期（含当天，选填）</span><input type="date" v-model="form.until" /></label>
            </template>
          </template>
          <button class="primary">{{ dining ? "检查我的日程" : "预览草稿" }}</button>
        </form>
      </fieldset>
    </template>
  </section>
</template>

<style scoped>
.calendar { overflow-wrap: anywhere; }
.calendar > * { flex: none; }
.calendar > p:not(.error, .status, .danger-btn), article p { margin: 0; font-size: 12px; color: var(--muted); }
.actions, .range, .links { display: flex; align-items: center; gap: 10px; }
.actions { display: grid; grid-template-columns: 1fr 1fr; }
.range button, .links button { padding: 8px 0; border: none; background: none; font-size: 14px; }
.range button:not(.danger-btn), .links button:not(.danger-btn) { color: var(--accent-a); }
.range button { flex: none; min-width: 36px; }
.range button[aria-label] { font-size: 22px; }
.range input { flex: 1; text-align: center; }
.links { flex-wrap: wrap; gap: 0 16px; margin-bottom: -8px; }
.links .danger-btn { margin-left: auto; }
article.card { gap: 6px; font-size: 14px; }
article[aria-live] { border-color: var(--accent-a); }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
.assist { margin-bottom: 14px; }
@media (max-width: 370px) {
  .actions { grid-template-columns: 1fr; }
}
</style>
