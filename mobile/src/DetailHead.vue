<script setup>
import LensIcon from "./LensIcon.vue";

defineProps({ title: String, disabled: Boolean });
defineEmits(["back"]);
</script>

<template>
  <div class="page-head">
    <div class="title-row">
      <button type="button" class="back" aria-label="返回" :disabled="disabled" @click="$emit('back')">
        <LensIcon name="back"/>
      </button>
      <h2>{{ title }}</h2>
      <slot name="aside"/>
    </div>
    <slot/>
  </div>
</template>
