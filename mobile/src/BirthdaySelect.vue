<!-- 年月日下拉：自己画菜单，因为原生 <select> 的弹层方向由系统决定——
     字段靠近屏幕底部时它会往上翻，而这个表单要的是「永远在下方」。

     另外列表里只放真实的值（2026、2025 … / 1 月 … / 1 日 …），
     「年 / 月 / 日」只作为没选时的占位文字，不占列表里的一行。
     再点一次当前值就是取消选择——所以既不需要「清空」选项，也不需要提示文字。 -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";

const props = defineProps({
  modelValue: { type: String, default: "" },
  /* [{ value, label }] */
  options: { type: Array, default: () => [] },
  placeholder: { type: String, default: "请选择" },
  disabled: { type: Boolean, default: false },
  /* 读屏用的名字，比如「出生年份」 */
  label: { type: String, default: "" },
});
const emit = defineEmits(["update:modelValue", "change"]);

const trigger = ref(null);
const menu = ref(null);
const open = ref(false);
const menuStyle = ref({});

const selectedLabel = computed(
  () => props.options.find((option) => option.value === props.modelValue)?.label || "",
);
const display = computed(() => selectedLabel.value || props.placeholder);
const hasValue = computed(() => !!props.modelValue);

/**
 * 菜单永远在触发器下方（不上翻）：高度取「下方还剩多少空间」和 240 的较小值，
 * 空间不够就在菜单内部滚动。fixed 定位 + Teleport 到 body，这样不会被
 * 资料页那个 overflow-y:auto 的滚动容器裁掉。
 */
function position() {
  const rect = trigger.value?.getBoundingClientRect();
  if (!rect) return;
  const below = window.innerHeight - rect.bottom - 14;
  menuStyle.value = {
    left: `${Math.round(rect.left)}px`,
    top: `${Math.round(rect.bottom + 6)}px`,
    width: `${Math.round(Math.max(rect.width, 132))}px`,
    maxHeight: `${Math.max(120, Math.min(240, below))}px`,
  };
}

async function toggle() {
  if (props.disabled) return;
  open.value = !open.value;
  if (!open.value) return;
  position();
  await nextTick();
  scrollToSelected();
}

function close() {
  open.value = false;
}

function scrollToSelected() {
  const menuEl = menu.value;
  if (!menuEl) return;
  const active = menuEl.querySelector('[data-active="true"]');
  if (!active) {
    menuEl.scrollTop = 0;
    return;
  }
  const menuRect = menuEl.getBoundingClientRect();
  const itemRect = active.getBoundingClientRect();
  menuEl.scrollTop += itemRect.top - menuRect.top - (menuRect.height - itemRect.height) / 2;
}

/* 再点一次当前值 = 取消选择 */
function pick(value) {
  const next = value === props.modelValue ? "" : value;
  emit("update:modelValue", next);
  emit("change", next);
  close();
}

function onDocumentPointerDown(event) {
  if (!open.value) return;
  const target = event.target;
  if (menu.value?.contains(target) || trigger.value?.contains(target)) return;
  close();
}

function onScroll(event) {
  // 菜单内部的滚动（把当前值滚到中间）不算——否则一打开就自己关掉
  if (menu.value && event.target instanceof Node && menu.value.contains(event.target)) return;
  close();
}

function onKeydown(event) {
  if (event.key === "Escape" && open.value) close();
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocumentPointerDown, true);
  document.addEventListener("keydown", onKeydown);
  window.addEventListener("scroll", onScroll, true);
  window.addEventListener("resize", close);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocumentPointerDown, true);
  document.removeEventListener("keydown", onKeydown);
  window.removeEventListener("scroll", onScroll, true);
  window.removeEventListener("resize", close);
});
</script>

<template>
  <div class="bd-select" :class="{ 'is-open': open }">
    <button
      ref="trigger"
      type="button"
      class="bd-trigger"
      :class="{ 'is-empty': !hasValue }"
      :disabled="disabled"
      :aria-label="label || placeholder"
      :aria-expanded="open"
      aria-haspopup="listbox"
      @click="toggle"
    >
      <span class="bd-value">{{ display }}</span>
      <span class="bd-caret" aria-hidden="true">⌄</span>
    </button>

    <Teleport to="body">
      <div v-if="open" ref="menu" class="bd-menu" :style="menuStyle" role="listbox">
        <button
          v-for="option in options"
          :key="option.value"
          type="button"
          class="bd-item"
          role="option"
          :aria-selected="option.value === modelValue"
          :data-active="option.value === modelValue ? 'true' : 'false'"
          @click="pick(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.bd-select {
  position: relative;
  flex: 1;
  min-width: 0;
}

.bd-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 10px 2px;
  border: none;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 16px;
  text-align: left;
}
.bd-trigger.is-empty { color: var(--muted); }
.bd-trigger:disabled { color: #c3c8d0; border-bottom-style: dashed; }
.bd-value { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bd-caret { flex: none; font-size: 12px; color: var(--muted); }

.bd-menu {
  position: fixed;
  z-index: 80;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 12px 32px rgba(15, 18, 24, .16);
}

.bd-item {
  display: block;
  width: 100%;
  padding: 9px 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 14px;
  text-align: left;
}
.bd-item:hover { background: #e5f1ea; }
.bd-item[aria-selected="true"] { background: var(--gradient); color: white; font-weight: 600; }
</style>
