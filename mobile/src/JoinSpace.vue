<script setup>
import { ref } from "vue";
import { api } from "./api.js";

const props = defineProps({ hasSpace: Boolean });
const emit = defineEmits(["joined-space"]);
const inviteCode = ref("");
const joining = ref(false);
const joinError = ref("");

function describeJoinError(e) {
  if (e.code === "InvalidInviteCode") return e.message || "邀请码无效，请对方重新邀请";
  if (e.code === "SpaceFull") return "这个空间已经有两个人了，加不进去";
  if (e.code === "AlreadyInFullSpace") {
    return "一个账号只能属于一个情侣空间。先去「空间资料」退出当前空间，再加入别的";
  }
  return e.message || "加入失败";
}

async function joinWithCode() {
  joinError.value = "";
  if (!inviteCode.value.trim() || joining.value) return;
  if (props.hasSpace) {
    joinError.value = "已有情侣空间，先在「空间资料」退出再加入别的";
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
</script>

<template>
  <form @submit.prevent="joinWithCode">
    <h3>加入双人空间</h3>
    <label>
      <span class="label-line">邀请码</span>
      <input v-model="inviteCode" autocomplete="off" placeholder="输入对方的 8 位邀请码"
        :disabled="joining" required @input="joinError = ''" />
    </label>
    <small>每个账号只能加入一个空间。</small>
    <p v-if="joinError" class="error" role="alert">{{ joinError }}</p>
    <button class="primary" :disabled="joining || hasSpace || !inviteCode.trim()">
      {{ joining ? "加入中…" : "加入空间" }}
    </button>
    <slot :joining="joining" />
  </form>
</template>

<style scoped>
h3 { margin:0; font-size:19px }
</style>
