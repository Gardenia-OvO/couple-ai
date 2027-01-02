<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { api } from "./api.js";
import { localMinute } from "./once.js";
import { deviceZone, moveDay, today } from "./schedules.js";
import { activityLabel, actor, agenda, localStamp } from "./activities.js";
import { illustration, scenes } from "./scenes.js";
import DetailHead from "./DetailHead.vue";
import LensIcon from "./LensIcon.vue";
import PrivateDiningCheck from "./PrivateDiningCheck.vue";

const props = defineProps({
  me: Object, members: Array, space: Object, copied: Boolean, page: String, clock: Number, initialDay: String, dinner: Object,
});
const emit = defineEmits(["navigate", "schedule", "copy"]);
const partner = computed(() => props.members.find(m => m.user_id !== props.me.id));
const partnerName = computed(() => partner.value?.display_name || partner.value?.username || "对方");
const nickname = computed(() => props.me.display_name || props.me.username);
const now = computed(() => new Date(props.clock));
const start = computed(() => localMinute(now.value).slice(0, 10));
const greeting = computed(() => {
  const h = now.value.getHours();
  return h < 6 ? "夜深了" : h < 12 ? "早上好" : h < 18 ? "下午好" : "晚上好";
});
const dateTitle = computed(() => now.value.toLocaleDateString("zh-CN", { month:"long", day:"numeric", weekday:"short" }));
const week = computed(() => Array.from({length: 7}, (_, i) => moveDay(start.value, i)));
const day = ref(week.value.includes(props.initialDay) ? props.initialDay : today());
const screen = ref("main");
const panel = ref(null);
const events = ref([]);
const plans = ref([]);
const loading = ref(true);
const unavailable = ref("");
const calendarError = ref("");
const saving = ref(false);
const error = ref("");
const note = ref("");
const selected = ref(null);
const scene = ref("dining");
const style = ref(props.me.gender === "female" ? "flower" : "cap");
const time = ref("");
// 核对范围留在当前页面。共享请求仍只含双方约定的时间、地点和活动信息。
const checkMinutes = ref(60);
const place = ref("");
const action = ref("");
const revision = ref(0);
const editing = ref(false);
const entries = computed(() => week.value.map(d => agenda(events.value, plans.value, d)));
const daily = computed(() => entries.value[week.value.indexOf(day.value)] || []);
const featured = computed(() => plans.value.find(p => new Date(p.proposed_at) > now.value) || null);
const otherPlans = computed(() => plans.value.filter(p => p.id !== featured.value?.id));
const active = computed(() => plans.value.find(p => p.id === selected.value));
const hero = computed(() => featured.value ? scenes[featured.value.scene].title :
  partner.value ? "一起做点什么？" : "邀请另一半");
const heroButton = computed(() => {
  if (!partner.value) return props.space?.invite_code ? props.copied ? "已复制" : "复制邀请码" : "去配对";
  const p = featured.value;
  if (!p) return "发起邀请";
  if (p.status === "agreed") return "查看约定";
  return p.confirmed_by === props.me.id || (!p.confirmed_by && p.proposer_id === props.me.id) ? "查看邀请" : "回应邀请";
});
function openHero() {
  if (!partner.value) {
    if (props.space?.invite_code) emit("copy");
    else emit("navigate", props.space ? "space" : "chat");
  } else if (featured.value) detail(featured.value);
  else view("choose");
}
const heroStamp = computed(() => {
  const p = featured.value;
  if (!p) return "";
  const stamp = localMinute(new Date(p.proposed_at));
  const index = week.value.indexOf(stamp.slice(0,10));
  const date = ["今天","明天","后天"][index] || stamp.slice(5,10).replace("-", "/");
  return date + " " + stamp.slice(11) + " · " + p.place;
});
const title = computed(() => ({choose:"想一起做什么？", form:editing.value?"提议改约":"发起邀请",
  detail:"活动详情", close:closeLabel.value})[screen.value]);
const closeLabel = computed(() => ({cancel:"取消约定", withdraw: active.value?.agreed_at?"撤回改约":"撤回邀请",
  decline:active.value?.agreed_at?"婉拒改约":"婉拒邀请"})[action.value]);
const stale = computed(() => editing.value && (!active.value || active.value.revision !== revision.value));
const label = p => activityLabel(p, props.me.id, partnerName.value);
const ready = computed(() => !!partner.value && !unavailable.value && !loading.value);
const busy = computed(() => saving.value || !ready.value);
const sceneIcons = { dining:"dinner", cafe:"cup", hike:"hill", cinema:"movie", anniversary:"gift", walk:"leaf" };
let timer, read, scheduleRead, disposed = false;
function view(next) {
  screen.value = next;
  error.value = note.value = "";
  panel.value?.scrollTo(0, 0);
}
watch(() => props.page, () => view("main"));
watch(start, d => { day.value = d; loadCalendar(); });
async function loadCalendar() {
  scheduleRead?.abort();
  const controller = scheduleRead = new AbortController();
  calendarError.value = "正在读取日程…";
  events.value = [];
  try {
    const list = await api.scheduleList({day:start.value, zone:deviceZone(), days:7}, controller.signal);
    if (controller.signal.aborted) return;
    events.value = list;
    calendarError.value = "";
  } catch {
    if (!controller.signal.aborted) calendarError.value = "日程读取失败，点击重试";
  }
}
function suspend() {
  read?.abort();
  plans.value = [];
  note.value = "";
  unavailable.value = "暂时无法核实双人活动，请联网刷新。";
  loading.value = false;
}
async function refresh() {
  if (document.hidden || navigator.onLine === false) return suspend();
  if (saving.value || disposed || read && !read.signal.aborted) return;
  if (!partner.value) { unavailable.value = ''; plans.value = []; loading.value = false; return; }
  const ctl = read = new AbortController();
  try {
    const list = await api.activities(props.space.id, ctl.signal);
    if (ctl.signal.aborted) return;
    if (screen.value === "detail" && active.value) {
      const updated = list.find(row => row.id === selected.value);
      if (updated?.revision !== active.value.revision) {
        const current = active.value;
        if (updated && current.revision === revision.value &&
            current.proposed_at === updated.proposed_at && current.place === updated.place) {
          revision.value = updated.revision;
          note.value = "";
        } else {
          note.value = updated ? "对方已更新活动，请核对最新方案" : "";
        }
      }
    }
    plans.value = list;
    unavailable.value = "";
  } catch (e) {
    if (!ctl.signal.aborted) {
      plans.value = [];
      unavailable.value = e.status === 404 ? "服务端暂不支持双人活动，请更新服务。" : "活动读取失败，请重试。";
    }
  } finally {
    if (ctl === read) { loading.value = false; read = null; }
  }
}
function resume() {
  if (document.hidden || navigator.onLine === false) suspend();
  else { refresh(); loadCalendar(); }
}
watch(() => partner.value?.user_id, () => { suspend(); unavailable.value = ""; view("main"); refresh(); });
onMounted(() => {
  if (props.dinner && partner.value && props.page === "together") {
    compose("dining");
    time.value = props.dinner.start;
    checkMinutes.value = props.dinner.minutes;
  }
  resume();
  timer = setInterval(refresh, 10000);
  document.addEventListener("visibilitychange", resume);
  window.addEventListener("online", resume);
  window.addEventListener("offline", suspend);
});
onUnmounted(() => {
  disposed = true;
  read?.abort(); scheduleRead?.abort(); clearInterval(timer);
  document.removeEventListener("visibilitychange", resume);
  window.removeEventListener("online", resume);
  window.removeEventListener("offline", suspend);
});
function detail(p) {
  if (screen.value === "main") checkMinutes.value = 60;
  selected.value = p.id;
  revision.value = p.revision;
  view("detail");
}
function compose(key, p = null) {
  if (!p) checkMinutes.value = 60;
  scene.value = key;
  editing.value = !!p;
  revision.value = p?.revision || 0;
  time.value = p ? localMinute(new Date(p.proposed_at)) : moveDay(start.value, 1) + (key==="cafe"?"T15:00":"T19:00");
  place.value = p?.place || "";
  view("form");
}
function close(kind) {
  action.value = kind;
  revision.value = active.value.revision;
  view("close");
}
function back() {
  if (screen.value === "form" && !editing.value) view("choose");
  else if (["form","close"].includes(screen.value) && active.value) detail(active.value);
  else view("main");
}
function submit() {
  const at = new Date(time.value);
  if (!Number.isFinite(at.getTime()) || localMinute(at) !== time.value || at <= new Date()) {
    error.value = "请填写有效的未来时间。"; return;
  }
  if (!place.value.trim()) { error.value = "请填写见面地点。"; return; }
  const proposal = { proposed_at: at.toISOString(), place:place.value.trim() };
  save(editing.value ? "revise" : "invite", proposal);
}
async function save(kind, proposal) {
  if (busy.value) return;
  const sourcePage = props.page;
  const p = active.value;
  const creating = kind === "invite";
  const version = revision.value;
  if (!creating && (!p || version !== p.revision)) { error.value = "对方已更新活动，请返回核对。"; return; }
  const payload = creating ? {...proposal, scene:scene.value, inviter_style:style.value} :
    {revision:version, action:kind, proposal};
  saving.value = true;
  read?.abort(); error.value = "";
  try {
    const saved = await api.saveActivity(props.space.id, creating ? null : p.id, payload);
    const other = saved.inviter_id === props.me.id ? saved.guest_id : saved.inviter_id;
    if (disposed || sourcePage !== props.page || partner.value?.user_id !== other ||
        document.hidden || navigator.onLine === false) return;
    const remaining = plans.value.filter(row => row.id !== saved.id);
    if (saved.status === "closed") {
      plans.value = remaining;
      view("main"); note.value = "活动已结束";
    } else {
      plans.value = [saved, ...remaining];
      detail(saved);
    }
  } catch (e) {
    error.value = e.status === 422 ? "请检查时间和地点。" : e.message || "保存失败，请重试。";
  } finally {
    saving.value = false;
    refresh();
  }
}
</script>

<template>
  <section ref="panel" class="detail-page dashboard">
    <DetailHead v-if="screen !== 'main'" :title="title" :disabled="saving" @back="back"/>
    <div v-else class="greeting">
      <h1 v-if="page === 'today'">{{ greeting }}，{{ nickname }} <span>{{ now.getHours() >= 18 || now.getHours() < 6 ? '☾' : '☀' }}</span></h1>
      <h1 v-else>{{ space?.spacename || '我们' }}</h1>
      <small v-if="page === 'today'">{{ dateTitle }}</small>
      <button v-else-if="space" @click="emit('navigate','space')">空间资料 <LensIcon name="right" :size="14"/></button>
    </div>
    <p v-if="unavailable && partner" class="card" role="alert">{{ unavailable }}
      <button class="line" @click="refresh">重新加载</button>
    </p>
    <p v-else-if="loading" class="card" role="status">正在读取双人活动…</p>
    <p v-if="note" class="feedback" role="status">{{ note }}</p>
    <template v-if="screen === 'main'">
      <button v-if="(!partner || ready) && (page !== 'today' || featured)" class="poster" @click="openHero">
        <span class="poster-text">
          <strong>{{ hero }}</strong>
          <span v-if="featured" class="when">{{ heroStamp }}</span>
          <span v-if="featured" class="badge"><LensIcon name="us" :size="16"/>{{ label(featured) }}</span>
          <span v-else-if="space?.invite_code && !partner" class="code">{{ space.invite_code }}</span>
          <span class="gold">{{ heroButton }} <LensIcon name="arrow" :size="16"/></span>
        </span>
        <span class="dome"><img :src="illustration(featured?.scene || 'walk', actor(featured))" alt=""/></span>
      </button>

      <template v-if="page === 'today'">
        <div class="card planner">
          <div class="section-head">
            <button @click="emit('schedule',{mode:'list', day})">
              <b>我的日程</b><LensIcon name="right" :size="16"/>
            </button>
            <button v-if="daily.length" class="add-day" aria-label="新建日程" @click="emit('schedule',{mode:'draft', day})"><LensIcon name="plus" :size="18"/></button>
          </div>
          <div class="week">
            <button v-for="(d,i) in week" :key="d" :aria-label="d" :aria-pressed="d === day" @click="day=d">
              {{ "日一二三四五六"[new Date(d+'T12:00').getDay()] }}<b>{{ Number(d.slice(-2)) }}</b>
              <i :class="{ dot:entries[i].length }"></i>
            </button>
          </div>
          <button v-if="calendarError" class="quiet" @click="loadCalendar">{{ calendarError }}</button>
          <button v-else-if="!daily.length" aria-label="新建日程" class="quiet" @click="emit('schedule',{mode:'draft', day})">
            <LensIcon name="plus" :size="16"/>添加当天安排
          </button>
          <button v-for="e in daily" :key="e.key" class="entry" @click="e.plan ? detail(e.plan) : emit('schedule',{mode:'draft', day, row:e.item})">
            <time>{{ e.time }}</time>
            <span class="symbol"><LensIcon :name="e.plan ? sceneIcons[e.plan.scene] : e.icon" :size="19"/></span>
            <span class="caption"><b>{{ e.plan ? scenes[e.plan.scene].title : e.title }}</b><small>{{ e.plan ? '共同约定 · ' : '' }}{{ e.note }}</small></span>
            <LensIcon name="right" :size="15"/>
          </button>
        </div>
        <button v-if="!featured && (ready || !partner)" class="poster compact" @click="openHero">
          <span class="poster-text"><strong>{{ partner ? "和" + partnerName + "一起" : hero }}</strong>
            <span v-if="!partner && space?.invite_code" class="code">{{ space.invite_code }}</span>
            <span class="gold">{{ heroButton }} <LensIcon name="arrow" :size="16"/></span>
          </span>
          <span class="dome"><img :src="illustration('walk', -1)" alt=""/></span>
        </button>
      </template>

      <template v-else>
        <div v-if="ready && otherPlans.length" class="card planner">
          <div class="section-head">
            <b>{{ featured ? "其他活动" : "双人活动" }}</b>
            <button v-if="featured" class="new-plan" @click="view('choose')"><LensIcon name="plus" :size="16"/> 发起邀请</button>
          </div>
          <button v-for="p in otherPlans" :key="p.id" class="entry" @click="detail(p)">
            <span class="symbol"><LensIcon :name="sceneIcons[p.scene]"/></span>
            <span class="caption"><b>{{ scenes[p.scene].label }} · {{ label(p) }}</b><small>{{ localStamp(p.proposed_at) }} · {{ p.place }}</small></span>
            <LensIcon name="right" :size="16"/>
          </button>
        </div>
        <button v-else-if="ready && featured" class="card shared" @click="view('choose')">
          <LensIcon name="plus"/>发起邀请<LensIcon name="right" :size="16"/>
        </button>
        <button v-if="space" class="card shared" @click="emit('navigate','shared')"><LensIcon name="book"/>共同记忆<LensIcon name="right" :size="16"/></button>
      </template>
    </template>

    <div v-else-if="screen === 'choose'" class="choices">
      <button v-for="(s,key) in scenes" :key="key" class="card" :disabled="busy" @click="compose(key)">
        <img :src="illustration(key)" alt=""/>{{ s.label }}
      </button>
    </div>
    <form v-else-if="screen === 'form'" class="card" @submit.prevent="submit">
      <div class="summary">
        <img :src="illustration(scene, editing ? actor({...active, status:'pending', proposer_id:me.id, confirmed_by:null}) : style === 'cap' ? 0 : 1)" alt=""/>
        <div><b>{{ scenes[scene].title }}</b><p>和{{ partnerName }}</p></div>
      </div>
      <label><span class="label-line">见面时间（{{ deviceZone() }}）</span><input v-model="time" type="datetime-local" required/></label>
      <label><span class="label-line">见面地点</span><input v-model="place" maxlength="80" placeholder="输入店名或碰面地点" required/></label>
      <PrivateDiningCheck v-if="scene === 'dining' && ready && !stale" :start="time" v-model:minutes="checkMinutes"/>
      <label v-if="!editing" class="style-choice"><span class="label-line">我的形象（双方可见）</span>
        <select v-model="style"><option value="cap">戴帽子的 i</option><option value="flower">戴花的 i</option></select>
      </label>
      <p v-if="stale" role="alert">活动状态已变化，请返回核对。</p>
      <button class="primary" :disabled="busy || stale">{{ saving ? '正在发送…' : editing ? '发出改约' : '发送邀请' }}</button>
    </form>
    <div v-else-if="active && screen === 'detail'" class="card">
      <div class="summary">
        <img :src="illustration(active.scene,actor(active))" alt=""/>
        <div><b>{{ scenes[active.scene].title }}</b><p role="status">{{ label(active) }}</p></div>
      </div>
      <div class="meeting">
        <b><LensIcon name="clock" :size="17"/>{{ localStamp(active.proposed_at) }} <small>{{ deviceZone() }}</small></b>
        <b><LensIcon name="place" :size="17"/>{{ active.place }}</b>
      </div>
      <PrivateDiningCheck v-if="active.scene === 'dining' && ready" :key="active.id + ':' + active.revision"
        :start="active.proposed_at" v-model:minutes="checkMinutes"/>
      <template v-if="active.status === 'pending'">
        <p v-if="active.agreed_at">原约定仍有效<br/>{{ localStamp(active.agreed_at) }} · {{ active.agreed_place }}</p>
        <button v-if="active.confirmed_by !== me.id && revision !== active.revision" class="line"
          :disabled="busy" @click="detail(active)">核对最新方案</button>
        <button v-else-if="active.confirmed_by !== me.id" class="primary" :disabled="busy" @click="save('confirm')">确认时间和地点</button>
      </template>
      <div class="other-actions">
        <button class="line" :disabled="busy" @click="compose(active.scene,active)">提议改约</button>
        <button v-if="active.status === 'pending'" class="line" :disabled="busy" @click="close(active.proposer_id === me.id ? 'withdraw' : 'decline')">
          {{ active.proposer_id === me.id ? "撤回" : "婉拒" }}{{ active.agreed_at ? "改约" : "邀请" }}
        </button>
      </div>
      <button v-if="active.agreed_at" class="ghost danger-btn" :disabled="busy" @click="close('cancel')">取消约定</button>
    </div>
    <div v-else-if="active" class="card">
      <p v-if="revision !== active.revision" role="alert">活动已变化，请返回核对最新方案。</p>
      <b v-else>{{ scenes[active.scene].title }}<br/>
        {{ localStamp(action === "cancel" ? active.agreed_at : active.proposed_at) }} ·
        {{ action === "cancel" ? active.agreed_place : active.place }}
      </b>
      <p>{{ action === "cancel" ? "双方日程都会移除这份约定，待确认的改约也会关闭。" : active.agreed_at ? "原约定会继续保留。" : "双方的活动列表中都会移除这次邀请。" }}</p>
      <button class="line danger-btn" :disabled="busy || revision !== active.revision" @click="save(action)">确认{{ closeLabel }}</button>
      <button class="primary" :disabled="saving" @click="back">再想想</button>
    </div>
    <p v-else-if="ready" class="card">活动已结束</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
  </section>
</template>

<style scoped>
.dashboard { gap:16px; padding: 8px 3px 20px; overflow-wrap:anywhere; scrollbar-width:none }
:where(.dashboard) button { color:inherit; font:inherit; border:0; background:none; padding:0; }
.dashboard .greeting,.dashboard button,.dashboard .badge,.dashboard .gold,.dashboard .summary,.dashboard small { display:flex; align-items:center; gap:6px }
.dashboard .greeting { justify-content:space-between; margin:4px 4px 0 }
.greeting h1 { font-size:clamp(20px,6vw,26px); letter-spacing:-.7px; line-height:1.3; margin:0 }
.greeting h1 span { color:#f59926 }
.greeting small,.greeting button { flex:none; font-size:12px; font-weight:600; color:#355849 }
.dashboard .poster {
  position:relative; isolation:isolate; min-height:clamp(166px,46vw,190px); border-radius:29px;
  padding:18px 5.6%; text-align:left; color:#fff9eb; border:1px solid #dcfcdd78;
  background: radial-gradient(ellipse at 80% -30%,#cffff66b,transparent 62%),
    radial-gradient(ellipse at 100% 120%,#b5da96aa,transparent 54%),
    linear-gradient(118deg,#004542fa,#004c4aee 46%,#1e7b6fcc);
  box-shadow:inset 0 1.5px 1px #fcffed91,inset 0 -2px 1px #d3fef96b,inset 1px 0 1px #edffea83,
    inset -1px 0 1px #f6ffeb7a,inset 0 3px 14px #d8fff133,0 13px 25px -12px #073f3b8c;
}
.poster-text { display:flex; flex-direction:column; align-items:flex-start; width:49%; font-size:12px; line-height:1.5 }
.dashboard .compact { min-height:126px }
.compact .dome { width:min(31%,110px) }
.compact .poster-text { width:62% }
.poster .badge { color:#e5f6ec; margin-top:6px }
.poster .code { font-size:16px; letter-spacing:2px }
.poster strong { margin:0 0 3px; font-size:clamp(16px,5vw,22px); letter-spacing:-.4px }
.poster .when { max-width:100%; display:-webkit-box; overflow:hidden; -webkit-line-clamp:2; -webkit-box-orient:vertical }
.poster .gold { white-space:nowrap; margin-top:15px; border-radius:30px; padding:9px 15px; gap:10px; font-size:13px; font-weight:650; color:#083932;
  background:linear-gradient(146deg,#ffe1ac,#ffc474 47%,#fbb85f);
  box-shadow:inset 0 1.5px 1px #fff9e3ce,inset 0 -1.6px 1.6px #ffdc95c4,inset 0 0 5px #fffcdb94,0 4px 12px -4px #001e1aa8 }
.dome,.summary img,.choices img { overflow:hidden; aspect-ratio:1; border-radius:50%; background:linear-gradient(145deg,#639c8e,#004643); box-shadow:0 5px 12px #00383166 }
.dome { position:absolute; right:3%; width:min(46%,170px); top:50%; transform:translateY(-50%) }
.dome:after { content:""; position:absolute; inset:0; border-radius:50%; box-shadow:inset 0 1px 2px #fff,inset 0 -2px 5px #fff3cde6,inset 0 0 14px #ffefc8bf }
.dome img { position:absolute; width:110%; height:100%; right:0; bottom:0 }
.dashboard .planner { padding:16px 12px 7px; gap:0; border-radius:28px }
.planner .section-head { align-items:center; padding:0 4px 12px; flex-wrap:wrap }
.planner .section-head b { font-size:17px }
.planner .add-day,.symbol { display:grid; place-items:center; width:36px; height:36px; border-radius:50%; flex:none; background:#caebdfbd; color:#075549; box-shadow:var(--edge) }
.planner .add-day { background:#fff9; box-shadow:var(--edge),0 3px 7px #00383124 }
.planner .new-plan { font-size:14px; font-weight:600 }
.week { display:grid; grid-template-columns:repeat(7,1fr); gap:3px; padding-bottom:12px; border-bottom:1px solid var(--line) }
.week button { flex-direction:column; gap:1px; padding:6px 0 4px; font-size:12px; border-radius:24px }
.week button[aria-pressed=true] { background:var(--gradient); color:white; box-shadow:var(--jade-inner) }
.week b { font-size:16px; line-height:1.4 }
.week i { width:4px; height:4px; border-radius:50% }
.week .dot { background:#ee9935 }
.dashboard .entry { text-align:left; gap:12px; padding:13px 6px; font-size:15px; line-height:1.45 }
.entry + .entry { border-top:1px solid var(--line) }
.entry time { font-size:15px; font-weight:650; font-variant-numeric:tabular-nums; min-width:46px }
.entry:nth-of-type(3n+2) .symbol { background:#e2e2f5be; color:#605c92 }
.entry:nth-of-type(3n+3) .symbol { background:#ffe4aebd; color:#90521e }
.caption { flex:1 }
.dashboard small { font-size:12px }
.dashboard .quiet { justify-content:center; text-align:center; padding:24px 0; font-size:14px; color:var(--muted) }
.dashboard .shared { flex-direction:row; font-weight:600 }
.shared svg:last-child { margin-left:auto }
.choices { display:grid; grid-template-columns:1fr 1fr; gap:12px }
.choices img { width:min(100%,110px) }
.summary img { width:24%; flex:none }
.dashboard form.card { gap:12px }
.dashboard form .summary img { width:clamp(60px,18vw,82px) }
.dashboard form label { gap:3px }
.summary b { font-size:19px }
.dashboard .summary { gap:18px }
.dashboard p { color:var(--muted); font-size:14px; margin:0 }
.dashboard .error,.dashboard [role=alert] { color:#9b3327 }
.dashboard .feedback { text-align:center; font-weight:600; color:var(--accent-a) }
.dashboard .primary,.dashboard .line,.dashboard .danger-btn { justify-content:center }
.dashboard .danger-btn { color:#963e30; min-height:42px }
.dashboard .style-choice { flex-direction:row; justify-content:space-between; align-items:center; flex-wrap:wrap }
.dashboard .style-choice select { width:auto; font-size:14px; border:0; padding:8px 0 }
.meeting { display:grid; gap:6px }
.meeting b { display:flex; align-items:center; flex-wrap:wrap; gap:8px; font-size:16px }
.meeting small { font-weight:400 }
.other-actions { display:flex; gap:10px; flex-wrap:wrap }
.other-actions .line { flex:1 1 117px }
.dashboard .choices button { gap:12px; font-weight:600 }
.dashboard .greeting h1,.dashboard .caption,.dashboard .summary div { min-width:0 }

@media (max-width:360px) {
  .poster .gold { padding:8px 10px; font-size:12px }
  .dashboard .entry { gap:7px }
  .poster strong { font-size:15px }
}
</style>
