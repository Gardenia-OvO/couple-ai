<!-- 个人资料按空间内的可见范围分组。 -->
<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from "vue";

import DetailHead from "./DetailHead.vue";
import LensIcon from "./LensIcon.vue";
import JoinSpace from "./JoinSpace.vue";
import AvatarCropper from "./AvatarCropper.vue";
import BirthdaySelect from "./BirthdaySelect.vue";
import { api } from "./api.js";
import { deviceLocation } from "./deviceLocation.js";
import { currentCoords } from "./location.js";
import {
  clampDay,
  composeBirthday,
  dayOptions,
  monthOptions,
  splitBirthday,
  yearOptions,
} from "./birthday.js";

const props = defineProps({
  me: { type: Object, default: null },
  space: { type: Object, default: null },
  spaces: { type: Array, default: () => [] },
  members: { type: Array, default: () => [] },
});
const emit = defineEmits(["location-failed", "updated", "back", "joined-space", "switch-space", "open-space"]);

const form = reactive({
  display_name: "",
  phone: "",
  avatar: "",
  birthday: "",
  hobbies: "",
  gender: "",
  area: "",
});

const password = reactive({ old: "", new: "", confirm: "" });

const busy = ref(false);
const areaLookupEnabled = import.meta.env.VITE_AREA_LOOKUP !== "false";
const locating = ref(false);
const locationHint = ref("");
let lookupVersion = 0;
const toast = ref("");
let toastTimer;
function showToast(message) {
  clearTimeout(toastTimer);
  toast.value = message;
  toastTimer = setTimeout(() => { toast.value = ""; }, 3600);
}

function cancelLookup() {
  lookupVersion++;
  clearTimeout(toastTimer);
  toast.value = "";
  locating.value = false;
  locationHint.value = "";
}
onBeforeUnmount(cancelLookup);
watch(() => props.me?.id, cancelLookup);

async function fillArea() {
  const version = ++lookupVersion;
  locating.value = true;
  locationHint.value = "";
  try {
    let reason;
    const coords = await currentCoords(deviceLocation, {
      timeoutMs: 30000,
      onError: error => { reason = error; },
    });
    if (version !== lookupVersion) return;
    if (!coords) {
      emit("location-failed");
      locationHint.value = "未取得位置，也可以手动填写市区。";
      if (reason?.code === 1 || reason?.message === "denied" || reason?.code === "OS-PLUG-GLOC-0003") {
        showToast("未获得定位权限，请在系统设置中允许 InSync 访问位置");
      } else {
        showToast("暂时无法定位，请检查系统定位服务或手动填写市区");
      }
      return;
    }
    const result = await api.previewArea(coords);
    if (version !== lookupVersion) return;
    if (!result?.area) throw new Error();
    form.area = result.area;
    locationHint.value = "点击保存资料后生效。";
  } catch (error) {
    if (version !== lookupVersion) return;
    locationHint.value = error.status === 503 ? error.message : "暂时无法查询市区，请手动填写。";
  } finally {
    if (version === lookupVersion) locating.value = false;
  }
}

const saving = ref(false);
const error = ref("");
const notice = ref("");
const fileInput = ref(null);

// 裁剪弹层：cropSrc 有值就是打开状态
const cropSrc = ref("");

// 按账号检查所有空间，单人空间也占用名额。
const hasSpace = computed(() => Boolean(props.space || props.spaces.length));
const currentCount = computed(() => `${props.members.length}/2`);
const currentSpaceName = computed(() => props.space?.spacename || "还没有空间");

// 和后端 register/changePassword 用的是同一条规则：四类字符至少占三类。
const PASSWORD_GROUPS = [/[A-Za-z]/, /[A-Z]/, /[a-z]/, /[0-9]/];
const NEW_PASSWORD_RULE = "大写字母、小写字母、数字至少选两类。";
const PHONE_PATTERN = /^1[3-9]\d{9}$/;

// ── 生日：年 / 月 / 日 三个下拉 ──────────────────────────────
//
// 原来用 <input type="date">：iOS 弹滚轮、Android 弹日历、桌面弹日期面板，
// 三套交互各写各的，年份还常常要翻很久。拆成三个 select：
//   · 年份从今年倒着排到 1900（出生年通常离今年远，倒序才不用翻）
//   · 日按当月天数给，闰年二月自动 29 天
//   · 今年只给到本月 / 今天，不让用户选出后端会拒绝的未来日期
// 规则本身在 birthday.js 里（test/birthday.test.mjs 有单测）。
const TODAY = new Date();

const birthYear = ref("");
const birthMonth = ref("");
const birthDay = ref("");

const YEARS = yearOptions(TODAY);

const monthList = computed(() => monthOptions(birthYear.value, TODAY));
const dayList = computed(() => dayOptions(birthYear.value, birthMonth.value, TODAY));

// 下拉里只有真实的值：「年 / 月 / 日」是没选时的占位文字，不是一行选项
const yearChoices = YEARS.map((year) => ({ value: String(year), label: String(year) }));
const monthChoices = computed(() =>
  monthList.value.map((month) => ({ value: String(month), label: `${month} 月` })),
);
const dayChoices = computed(() =>
  dayList.value.map((day) => ({ value: String(day), label: `${day} 日` })),
);

function syncBirthday() {
  form.birthday = composeBirthday({
    year: birthYear.value,
    month: birthMonth.value,
    day: birthDay.value,
  });
}

// 年月一换，原来选的「31 日」可能已经不存在了：夹到当月最后一天
function keepDayInMonth() {
  birthDay.value = clampDay(birthDay.value, birthYear.value, birthMonth.value, TODAY);
}

function onYearChange() {
  if (!birthYear.value) {
    // 清空年份 = 整个生日不填，月和日一起收掉，免得留下「没有年却有月」的组合
    birthMonth.value = "";
    birthDay.value = "";
    syncBirthday();
    return;
  }
  if (birthMonth.value && !monthList.value.includes(Number(birthMonth.value))) {
    birthMonth.value = String(monthList.value[monthList.value.length - 1]);
  }
  keepDayInMonth();
  syncBirthday();
}

function onMonthChange() {
  if (!birthMonth.value) {
    birthDay.value = "";
    syncBirthday();
    return;
  }
  keepDayInMonth();
  syncBirthday();
}

function onDayChange() {
  syncBirthday();
}

function syncFrom(me) {
  form.display_name = me?.display_name || me?.username || "";
  form.phone = me?.phone || "";
  form.avatar = me?.avatar || "";
  form.birthday = me?.birthday || "";
  const parts = splitBirthday(form.birthday);
  birthYear.value = parts.year;
  birthMonth.value = parts.month;
  birthDay.value = parts.day;
  form.hobbies = me?.hobbies || "";
  form.gender = me?.gender || "";
  form.area = me?.area || "";
}

// 父组件每次打开资料页都会重新拉一次 `/auth/me`，并且总是换一个新的对象；
// 所以这里盯着对象本身（而不是 id），才能把「在另一台设备上改过的资料」带进来。
// 用户正在输入时父组件不会换对象，不会把字吞掉。
watch(() => props.me, (me) => syncFrom(me), { immediate: true });

const initial = computed(() => (form.display_name || props.me?.username || "?").slice(0, 1));

function flash(text) {
  notice.value = text;
  setTimeout(() => {
    if (notice.value === text) notice.value = "";
  }, 2600);
}

function normalizePhone(value) {
  return String(value || "").replace(/[\s-]/g, "").replace(/^\+86/, "");
}

function phoneInvalid(value) {
  return !!value && !PHONE_PATTERN.test(value);
}

async function saveProfile() {
  error.value = "";
  const name = form.display_name.trim();
  if (!name) {
    error.value = "昵称是必填项";
    return;
  }
  if (phoneInvalid(normalizePhone(form.phone))) {
    error.value = "手机号格式不对：11 位、1 开头";
    return;
  }
  const birthdayPicked = [birthYear.value, birthMonth.value, birthDay.value].filter(Boolean).length;
  if (birthdayPicked !== 0 && birthdayPicked !== 3) {
    // 后端只收完整日期或空串：半个日期要么当场说清楚缺什么，要么就被静默丢掉
    const missing = [
      birthYear.value ? "" : "年",
      birthMonth.value ? "" : "月",
      birthDay.value ? "" : "日",
    ].filter(Boolean);
    error.value = `生日还差「${missing.join("、")}」没选`;
    return;
  }

  saving.value = true;
  try {
    const updated = await api.updateProfile({
      display_name: name,
      phone: normalizePhone(form.phone),
      avatar: form.avatar,
      birthday: form.birthday,
      hobbies: form.hobbies.trim(),
      gender: form.gender,
      area: form.area.trim(),
    });
    emit("updated", updated);
    syncFrom(updated);
    flash("资料已保存");
  } catch (e) {
    error.value = describeError(e);
  } finally {
    saving.value = false;
  }
}

function switchSpace(event) {
  emit("switch-space", Number(event.target.value));
}

function describeError(e) {
  if (e.code === "PhoneAlreadyBound") return "这个手机号已经绑定了另一个账号";
  if (e.code === "InvalidPhone") return "手机号格式不对：11 位、1 开头";
  if (e.code === "InvalidProfile") return e.message;
  return e.message || "保存失败";
}

// ── 头像：选文件 → 自己裁剪 → 320×320 JPEG data URL ─────────────
//
// 以前是「直接取中心方形」压到 320×320：构图全交给运气，人像经常被切掉半个头。
// 现在选完文件先弹裁剪层（AvatarCropper），拖到哪里、放多大由用户定。
// 裁剪和压缩都放在前端做，后端只收一个 256KB 以内的 data URL。

function chooseAvatar() {
  fileInput.value?.click();
}

function onAvatarPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  error.value = "";
  if (!file.type.startsWith("image/")) {
    showToast("请选择图片文件。");
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    showToast("请选择 8 MB 以内的图片。");
    return;
  }
  // object URL 不用把几 MB 的图读成 base64，交给弹层里的 <img> 解码
  cropSrc.value = URL.createObjectURL(file);
}

// 已经存下的头像也能重新框一次（比如上次裁歪了）。它本身只有 320px，
// 放大到 4 倍会糊，所以提示里说清楚。
function adjustAvatar() {
  if (!form.avatar) return;
  error.value = "";
  cropSrc.value = form.avatar;
}

function closeCropper() {
  if (cropSrc.value.startsWith("blob:")) URL.revokeObjectURL(cropSrc.value);
  cropSrc.value = "";
}

function applyCrop(dataUrl) {
  form.avatar = dataUrl;
  closeCropper();
  showToast("头像已调整，保存资料后生效。");
}

function removeAvatar() {
  form.avatar = "";
}

// ── 改密码 ────────────────────────────────────────────────────

const passwordError = ref("");
const passwordNotice = ref("");
async function changePassword() {
  passwordNotice.value = passwordError.value = "";
  if (!password.old || !password.new) {
    passwordError.value = "当前密码和新密码都要填";
    return;
  }
  if (PASSWORD_GROUPS.filter((re) => re.test(password.new)).length < 3) {
    passwordError.value = NEW_PASSWORD_RULE;
    return;
  }
  if (password.new !== password.confirm) {
    passwordError.value = "两次输入的新密码不一致";
    return;
  }

  busy.value = true;
  try {
    // api.changePassword 会把响应里的新 token 对写进 localStorage：
    // 后端改密码时作废了所有旧 refresh token，包括这台设备的。
    await api.changePassword(password.old, password.new);
    password.old = "";
    password.new = "";
    password.confirm = "";
    passwordNotice.value = "密码已更新，其他设备需要重新登录。";
  } catch (e) {
    if (e.code === "InvalidCurrentPassword") passwordError.value = "当前密码不对";
    else if (e.code === "InvalidPassword") passwordError.value = e.message;
    else passwordError.value = e.message || "改密码失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <Transition name="toast">
      <div v-if="toast" role="alert" class="location-toast">{{ toast }}</div>
    </Transition>
  </Teleport>
  <section class="detail-page profile-page">
    <DetailHead title="个人资料" @back="emit('back')"/>
    <JoinSpace v-if="!hasSpace" class="card" :has-space="hasSpace" @joined-space="emit('joined-space', $event)"/>
    <div class="card">
      <div class="section-head">
        <h3>伴侣可见</h3>
        <span class="access" title="登录用户名，不可修改">@{{ me?.username }}</span>
      </div>
      <div class="avatar-row">
        <img v-if="form.avatar" class="avatar" :src="form.avatar" alt="我的头像" />
        <span v-else class="avatar avatar-fallback">{{ initial }}</span>
        <div class="avatar-actions">
          <button class="line tiny" :disabled="saving" @click="chooseAvatar">
            {{ form.avatar ? "换一张" : "上传头像" }}
          </button>
          <button v-if="form.avatar" class="line tiny" :disabled="saving" @click="adjustAvatar">
            调整
          </button>
          <button v-if="form.avatar" class="ghost tiny" :disabled="saving" @click="removeAvatar">
            移除
          </button>
        </div>
        <input ref="fileInput" class="file" type="file" accept="image/*" @change="onAvatarPicked" />
      </div>

      <label>
        <span class="label-line">昵称（必填）<small class="limit">{{ form.display_name.length }}/20</small></span>
        <input v-model="form.display_name" required maxlength="20" placeholder="你的昵称" />
      </label>
      <div class="field">
        <span class="label-line">生日</span>
        <div class="birthday-row">
          <BirthdaySelect
            v-model="birthYear"
            :options="yearChoices"
            placeholder="年"
            label="出生年份"
            @change="onYearChange"
          />
          <BirthdaySelect
            v-model="birthMonth"
            :options="monthChoices"
            placeholder="月"
            label="出生月份"
            :disabled="!birthYear"
            @change="onMonthChange"
          />
          <BirthdaySelect
            v-model="birthDay"
            :options="dayChoices"
            placeholder="日"
            label="出生日"
            :disabled="!birthMonth"
            @change="onDayChange"
          />
        </div>
      </div>

      <label>
        <span class="label-line">爱好<small class="limit">{{ form.hobbies.length }}/100</small></span>
        <textarea v-model="form.hobbies" rows="2" maxlength="100" placeholder="摄影、散步、看展"></textarea>
      </label>
    </div>
    <div class="card">
      <label>
        <span class="label-line">性别</span>
        <select v-model="form.gender">
          <option value="">不填，使用名字</option>
          <option value="female">女 · 她</option>
          <option value="male">男 · 他</option>
        </select>
        <small>仅用于助理称呼，空间资料不显示。</small>
      </label>
      <h3 class="private-fields"><LensIcon name="lock" :size="16"/>联系方式与地区 · 仅自己可见</h3>
      <label>
        <span class="label-line">绑定手机号（正式环境必填）</span>
        <input v-model="form.phone" inputmode="tel" autocomplete="tel" placeholder="11 位手机号" />
        <small>测试期可留空，保存新号码会更换绑定。</small>
      </label>
      <label>
        <span class="label-line">所在城市或区域</span>
        <input v-model="form.area" :disabled="locating" maxlength="40" placeholder="定位不可用时用于附近搜索" />
      </label>
      <div v-if="areaLookupEnabled" class="avatar-actions">
        <button type="button" class="line tiny" :disabled="locating || saving" @click="fillArea">{{ locating ? "正在定位…" : "定位并填入市区" }}</button>
        <small role="status">{{ locationHint || "定位会将坐标发给服务器和百度地图，仅用于查询市区。" }}</small>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <button class="primary" :disabled="saving || locating" @click="saveProfile">
      {{ saving ? "保存中…" : "保存资料" }}
    </button>

    <div v-if="hasSpace" class="card">
      <button class="space-link" @click="emit('open-space')">
        <LensIcon name="us"/><strong>{{ currentSpaceName }}</strong>
        <small>{{ currentCount }} 人</small><LensIcon name="right" :size="16"/>
      </button>
      <small>每个账号限一个空间，换空间前请先退出。</small>
      <label v-if="spaces.length > 1">
        <span class="label-line">切换空间</span>
        <select :value="space?.id" @change="switchSpace">
          <option v-for="one in spaces" :key="one.id" :value="one.id">{{ one.spacename }}</option>
        </select>
      </label>

    </div>
    <details class="card password">
      <summary>修改密码</summary>
      <form @submit.prevent="changePassword">
        <label><span class="label-line">当前密码</span>
          <input v-model="password.old" type="password" autocomplete="current-password" required />
        </label>
        <label><span class="label-line">新密码</span>
          <input v-model="password.new" type="password" autocomplete="new-password" required />
          <small>{{ NEW_PASSWORD_RULE }}</small>
        </label>
        <label><span class="label-line">确认新密码</span>
          <input v-model="password.confirm" type="password" autocomplete="new-password" required />
        </label>
        <p v-if="passwordError" class="error" role="alert">{{ passwordError }}</p>
        <p v-if="passwordNotice" class="notice" role="status">{{ passwordNotice }}</p>
        <small v-else>更新后其他设备需要重新登录。</small>
        <button class="line" :disabled="busy">{{ busy ? "提交中…" : "更新密码" }}</button>
      </form>
    </details>

    <AvatarCropper
      v-if="cropSrc"
      :src="cropSrc"
      @cancel="closeCropper"
      @confirm="applyCrop"
    />
  </section>
</template>

<style scoped>
.location-toast {
  position: fixed; z-index: 3000; left: 50%; bottom: calc(15vh + var(--safe-bottom));
  transform: translateX(-50%); width: max-content; max-width: 86vw;
  border-radius: 16px; background: #222530f5; color: white; padding: 12px 18px;
  font-size: 14px; line-height: 1.55; text-align: center; pointer-events: none;
  box-shadow: 0 6px 24px #15171a26;
}
.toast-enter-active, .toast-leave-active { transition: opacity .2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; }
h3, .space-link { display:flex; align-items:center; gap:8px; font-size:15px; margin:0 }
.space-link { text-align:left; color:inherit; background:none; border:0; padding:0 }
.private-fields { border-top:1px solid var(--line); padding-top:14px }
.space-link strong { flex:1; min-width:0 }
.space-link small { flex:none }
.password summary { cursor:pointer; font-size:15px; font-weight:600 }
.password form { display:grid; gap:12px; margin-top:12px }
.profile-page .card { gap:12px }
.avatar-row .avatar-actions .line { padding:8px 14px }
.avatar-row { display: flex; align-items: center; gap: 14px; }
.avatar {
  flex: none;
  width: 64px;
  height: 64px;
  border-radius: 20px;
  object-fit: cover;
  background: #f1f3f6;
}
.avatar-fallback {
  display: grid;
  place-items: center;
  color: #fff;
  font-size: 24px;
  background: var(--gradient);
}
.avatar-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }

.file { display: none; }

label { display: flex; flex-direction: column; gap: 6px; }
/* 生日那一组不是单个控件，用 div 代替 label（label 里套三个下拉语义不对） */
.field { display: flex; flex-direction: column; gap: 6px; }
.birthday-row { display: flex; gap: 10px; }
select:disabled { color: #c3c8d0; border-bottom-style: dashed; }
.tiny { width: auto; padding: 6px 12px; border-radius: 999px; font-size: 12px; }
.ghost {
  border: none;
  background: none;
  color: var(--muted);
  padding: 6px 4px;
}
.ghost.tiny { font-size: 12px; }

.error { margin: 0; font-size: 13px; color: #d9534f; }
.notice { margin: 0; font-size: 13px; color: #3f8f68; }

</style>
