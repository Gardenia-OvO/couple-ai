<!-- 个人资料：昵称、头像、手机号、生日、爱好、所在城市 + 改密码。

     字段分成「必填」和「可选」两组，界面上用徽标标出来：
       必填：昵称、手机号（正式环境；测试期可暂不绑定）、密码（改密码时）
       可选：头像、生日、爱好、所在城市 / 区域

     手机号和所在城市只在本人资料里出现。空间资料页把昵称/头像/生日/爱好给伴侣看，
     但不会带手机号和城市——手机号是账号凭证，城市是定位被拒绝时的兜底。 -->
<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from "vue";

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
const emit = defineEmits(["updated", "back", "joined-space", "switch-space", "open-space"]);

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

function cancelLookup() {
  lookupVersion++;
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
    const coords = await currentCoords(deviceLocation, { timeoutMs: 30000 });
    if (version !== lookupVersion) return;
    if (!coords) {
      locationHint.value = "未取得位置，请检查权限或手动填写。";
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

const inviteCode = ref("");
const joining = ref(false);
const joinError = ref("");

// 当前空间满员（2/2）时：不能加入别人的空间，邀请码也失去意义。
const currentFull = computed(() => props.members.length >= 2);
const currentCount = computed(() => `${props.members.length}/2`);
const currentSpaceName = computed(() => props.space?.spacename || "还没有空间");

// 和后端 register/changePassword 用的是同一条规则：四类字符至少占三类。
const PASSWORD_GROUPS = [/[A-Za-z]/, /[A-Z]/, /[a-z]/, /[0-9]/];
const NEW_PASSWORD_RULE = "密码至少需要包含英文字符、大写英文字母、小写英文字母、数字中的三项";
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

function describeJoinError(e) {
  if (e.code === "InvalidInviteCode") return "邀请码不对，或者已经被换掉了";
  if (e.code === "SpaceFull") return "这个空间已经有两个人了，加不进去";
  if (e.code === "AlreadyInFullSpace") {
    return "你已经在一个满员空间里。先去「空间资料」退出当前空间，再加入别的";
  }
  return e.message || "加入失败";
}

async function joinWithCode() {
  joinError.value = "";
  if (!inviteCode.value.trim() || joining.value) return;
  if (currentFull.value) {
    joinError.value = "当前空间已经有两个人了，先在「空间资料」退出再加入别的";
    return;
  }
  joining.value = true;
  try {
    const joined = await api.joinSpace(inviteCode.value.trim());
    inviteCode.value = "";
    emit("joined-space", joined);
  } catch (e) {
    joinError.value = describeJoinError(e);
  } finally {
    joining.value = false;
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
    error.value = "请选一张图片";
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    error.value = "图片太大了，选 8MB 以内的";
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
  flash("头像已更新，记得点「保存资料」");
}

function removeAvatar() {
  form.avatar = "";
}

// ── 改密码 ────────────────────────────────────────────────────

async function changePassword() {
  error.value = "";
  if (!password.old || !password.new) {
    error.value = "当前密码和新密码都要填";
    return;
  }
  if (PASSWORD_GROUPS.filter((re) => re.test(password.new)).length < 3) {
    error.value = NEW_PASSWORD_RULE;
    return;
  }
  if (password.new !== password.confirm) {
    error.value = "两次输入的新密码不一致";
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
    flash("密码已更新，其他设备需要重新登录");
  } catch (e) {
    if (e.code === "InvalidCurrentPassword") error.value = "当前密码不对";
    else if (e.code === "InvalidPassword") error.value = e.message;
    else error.value = e.message || "改密码失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="profile-page">
    <div class="page-head">
      <button class="back" @click="emit('back')">← 返回</button>
      <h2>个人资料</h2>
      <p>这些信息只属于你。伴侣在空间资料里能看到昵称、头像、生日和爱好，但看不到手机号和所在城市。</p>
    </div>

    <div class="card">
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
          <span class="hint">可选 · 选好图后自己框：拖动挪位置，双指缩放</span>
        </div>
        <input ref="fileInput" class="file" type="file" accept="image/*" @change="onAvatarPicked" />
      </div>

      <label>
        <span class="label-line">
          登录用户名
          <em class="badge fixed">不可修改</em>
        </span>
        <input :value="me?.username || ''" disabled />
        <small>注册后就是登录名；正式环境里它和手机号绑定。</small>
      </label>

      <label>
        <span class="label-line">
          昵称
          <em class="badge required">必填</em>
        </span>
        <input v-model="form.display_name" maxlength="20" placeholder="想让 Ta 看到的名字" />
        <small>1–20 个字符，会显示在对话气泡和空间资料里。</small>
      </label>

      <label>
        <span class="label-line">
          手机号
          <em class="badge required">正式环境必填</em>
          <em class="badge optional">测试期可留空</em>
        </span>
        <input
          v-model="form.phone"
          inputmode="tel"
          autocomplete="tel"
          placeholder="11 位手机号"
        />
        <small>
          账号的用户名和手机号绑定。绑定发生在注册时；这里可以换绑。
          当前测试阶段留空也能保存。
        </small>
      </label>

      <div class="field">
        <span class="label-line">
          生日
          <em class="badge optional">可选</em>
        </span>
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
        <span class="label-line">
          性别
          <em class="badge optional">可选</em>
        </span>
        <select v-model="form.gender">
          <option value="">不填</option>
          <option value="female">女</option>
          <option value="male">男</option>
        </select>
        <small>助手对你说「你」，对另一半说「她」或「他」。不填就用名字，不会按名字猜。</small>
      </label>

      <label>
        <span class="label-line">
          爱好
          <em class="badge optional">可选</em>
        </span>
        <textarea
          v-model="form.hobbies"
          rows="2"
          maxlength="100"
          placeholder="比如：摄影、散步、看展"
        ></textarea>
        <small>最多 100 个字符。</small>
      </label>

      <label>
        <span class="label-line">
          所在城市 / 区域
          <em class="badge optional">可选</em>
        </span>
        <input
          v-model="form.area" :disabled="locating"
          maxlength="40"
          placeholder="例如：杭州市西湖区"
        />
        <small>
          问附近去哪时，手机会先要定位。定位被拒绝或拿不到时，用这里兜底。
          不会出现在空间资料里。
        </small>
      </label>

      <div v-if="areaLookupEnabled" class="avatar-actions">
        <button type="button" class="line tiny" :disabled="locating || saving" @click="fillArea">{{ locating ? "正在定位…" : "定位并填入市区" }}</button>
        <small role="status">{{ locationHint || "点击后将坐标发至后端和百度地图，仅用于查询市区。" }}</small>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
      <p v-if="notice" class="notice">{{ notice }}</p>

      <button class="primary" :disabled="saving || locating" @click="saveProfile">
        {{ saving ? "保存中…" : "保存资料" }}
      </button>
    </div>

    <div class="card">
      <div class="section-head">
        <h3>情侣空间</h3>
        <span class="hint">{{ currentCount }} 人</span>
      </div>

      <p class="space-line">
        当前：<strong>{{ currentSpaceName }}</strong>
      </p>

      <label v-if="spaces.length > 1">
        <span class="label-line">切换空间</span>
        <select :value="space?.id" :disabled="joining" @change="switchSpace">
          <option v-for="one in spaces" :key="one.id" :value="one.id">{{ one.spacename }}</option>
        </select>
      </label>

      <label>
        <span class="label-line">
          加入 Ta 的空间
          <em class="badge optional">填邀请码</em>
        </span>
        <input
          v-model="inviteCode"
          autocomplete="off"
          placeholder="8 位，比如 AB3K9P2M"
          :disabled="joining || currentFull"
          @keyup.enter="joinWithCode"
        />
        <small v-if="currentFull" class="warn">
          当前空间已经有两个人。要加入别的空间，必须先去「空间资料」退出当前空间。
        </small>
        <small v-else>一个空间只坐两个人；加入后可以直接在下面切换。</small>
      </label>

      <button
        class="primary"
        :disabled="joining || currentFull || !inviteCode.trim()"
        @click="joinWithCode"
      >
        {{ joining ? "加入中…" : "加入空间" }}
      </button>
      <button v-if="currentFull" class="line" @click="emit('open-space')">
        去空间资料退出当前空间
      </button>
      <p v-if="joinError" class="error">{{ joinError }}</p>
    </div>

    <div class="card">
      <div class="section-head">
        <h3>修改密码</h3>
        <span class="hint">三个字段都必填</span>
      </div>

      <label>
        <span class="label-line">
          当前密码
          <em class="badge required">必填</em>
        </span>
        <input v-model="password.old" type="password" autocomplete="current-password" />
      </label>
      <label>
        <span class="label-line">
          新密码
          <em class="badge required">必填</em>
        </span>
        <input v-model="password.new" type="password" autocomplete="new-password" />
        <small>{{ NEW_PASSWORD_RULE }}</small>
      </label>
      <label>
        <span class="label-line">
          确认新密码
          <em class="badge required">必填</em>
        </span>
        <input v-model="password.confirm" type="password" autocomplete="new-password" />
      </label>

      <button class="line" :disabled="busy" @click="changePassword">
        {{ busy ? "提交中…" : "更新密码" }}
      </button>
      <small class="hint">改完密码后，其他设备上的登录会失效。</small>
    </div>

    <AvatarCropper
      v-if="cropSrc"
      :src="cropSrc"
      @cancel="closeCropper"
      @confirm="applyCrop"
    />
  </section>
</template>

<style scoped>
.profile-page {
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
.space-line { margin: 0; font-size: 13px; color: var(--muted); }
.space-line strong { color: var(--ink); font-weight: 600; }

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
.avatar-actions .hint { flex-basis: 100%; }
.file { display: none; }

label { display: flex; flex-direction: column; gap: 6px; }
/* 生日那一组不是单个控件，用 div 代替 label（label 里套三个下拉语义不对） */
.field { display: flex; flex-direction: column; gap: 6px; }
.birthday-row { display: flex; gap: 10px; }
select {
  width: 100%;
  padding: 10px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 16px;
}
select:focus { outline: none; border-bottom-color: var(--accent-a); }
select:disabled { color: #c3c8d0; border-bottom-style: dashed; }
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
.badge.fixed { color: var(--muted); border: 1px solid var(--line); }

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
input:disabled { color: var(--muted); border-bottom-style: dashed; }
input::placeholder,
textarea::placeholder { color: #b8bec7; }
small { font-size: 11px; color: var(--muted); line-height: 1.6; }

.primary,
.line {
  width: 100%;
  padding: 13px;
  border-radius: 12px;
  font-weight: 500;
  letter-spacing: .04em;
}
.primary {
  border: none;
  background: var(--gradient);
  color: #fff;
}
.line {
  border: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
}
.primary:disabled,
.line:disabled { opacity: .4; }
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
.hint { margin: 0; font-size: 11px; color: var(--muted); line-height: 1.6; }
</style>
