<!-- 头像裁剪弹层：拖动 / 双指 / 滚轮 / 滑杆选区域，确定后吐出 320×320 JPEG。

     为什么自己写而不是装个库：
       · 只要「方形裁剪 + 缩放 + 平移」，cropperjs 那种全套（旋转、翻转、比例锁）
         用不上，却会多几百 KB；
       · 头像最终只显示 64px，320×320 已经过量，不需要在原图上做无损编辑。

     预览和出图必须是同一份像素，所以先把原图归一化画进一块 canvas
     （长边压到 1600 以内），屏幕上看的是这块 canvas，出图也从它上面取。
     好处：预览框里看到的，就是存下去的那块；顺带把几 MB 的原图压到内存友好。
     手机上照片常带 EXIF 旋转，`<img>` 解码 + drawImage 在现在的浏览器里会按
     方向摆正，所以不自己去读 EXIF。

     出图不做「原图中心裁方形」那种自动裁剪，用户拖到哪里就是哪里。
     几何计算在 crop.js 里（test/crop.test.mjs 有单测）。 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";

import {
  MAX_ZOOM,
  MIN_ZOOM,
  clampOffset as clampOffsetTo,
  clampZoom,
  cropRect,
  displaySize,
  zoomFromPinch,
  zoomFromWheel,
} from "./crop.js";

const props = defineProps({
  /* 图片来源：File 的 object URL，或者已经存下的 data URL（重新调整旧头像用） */
  src: { type: String, required: true },
});
const emit = defineEmits(["cancel", "confirm"]);

const STAGE = 280;     // 裁剪框的基准边长（CSS px；窄屏上会缩，实际值在 onMounted 里量）
const OUTPUT = 320;    // 存下来的头像边长
const MAX_SIDE = 1600; // 归一化后的长边上限

const frame = ref(null);
const canvas = ref(null);
const ready = ref(false);
const error = ref("");
const zoom = ref(MIN_ZOOM);
const offset = reactive({ x: 0, y: 0 });
const stage = ref(STAGE);

// 归一化后的图有多大（像素）
const source = reactive({ width: 0, height: 0 });

// 正在按下的手指。这里刻意不用响应式：每次移动都改它，没必要触发重渲染
const pointers = new Map();
let dragStart = null;
let pinchStart = null;

const display = computed(() => displaySize(source, stage.value, zoom.value));

const canvasStyle = computed(() => ({
  width: `${display.value.width}px`,
  height: `${display.value.height}px`,
  left: `${(stage.value - display.value.width) / 2 + offset.x}px`,
  top: `${(stage.value - display.value.height) / 2 + offset.y}px`,
}));

const canZoomOut = computed(() => zoom.value > MIN_ZOOM + 0.001);
const canZoomIn = computed(() => zoom.value < MAX_ZOOM - 0.001);

/* 把图挪回可显示范围：四条边都不许露到方框里面去 */
function clampOffset() {
  const next = clampOffsetTo(source, stage.value, zoom.value, offset);
  offset.x = next.x;
  offset.y = next.y;
}

watch(zoom, clampOffset);

function loadImage() {
  error.value = "";
  ready.value = false;
  const raw = new Image();
  raw.onerror = () => {
    error.value = "这张图读不出来，换一张试试";
  };
  raw.onload = () => {
    const naturalW = raw.naturalWidth || raw.width;
    const naturalH = raw.naturalHeight || raw.height;
    const el = canvas.value;
    if (!naturalW || !naturalH || !el) {
      error.value = "这张图读不出来，换一张试试";
      return;
    }
    const shrink = Math.min(1, MAX_SIDE / Math.max(naturalW, naturalH));
    const width = Math.max(1, Math.round(naturalW * shrink));
    const height = Math.max(1, Math.round(naturalH * shrink));
    el.width = width;
    el.height = height;
    const context = el.getContext("2d");
    context.imageSmoothingQuality = "high";
    context.drawImage(raw, 0, 0, width, height);

    source.width = width;
    source.height = height;
    zoom.value = MIN_ZOOM;
    offset.x = 0;
    offset.y = 0;
    ready.value = true;
  };
  raw.src = props.src;
}

/* ── 缩放 ─────────────────────────────────────────────── */

function setZoom(value) {
  zoom.value = clampZoom(value);
}

function zoomIn() {
  setZoom(zoom.value * 1.25);
}

function zoomOut() {
  setZoom(zoom.value / 1.25);
}

function resetView() {
  zoom.value = MIN_ZOOM;
  offset.x = 0;
  offset.y = 0;
}

/* ── 拖动 / 双指 ──────────────────────────────────────── */

function pointerList() {
  return [...pointers.values()];
}

function pinchGeometry() {
  const [a, b] = pointerList();
  return {
    dist: Math.hypot(a.x - b.x, a.y - b.y) || 1,
    midX: (a.x + b.x) / 2,
    midY: (a.y + b.y) / 2,
  };
}

function onPointerDown(event) {
  if (!ready.value) return;
  try {
    frame.value?.setPointerCapture(event.pointerId);
  } catch {
    // 个别浏览器对「已经释放的 pointer」会抛，捕获不成功也不影响拖动
  }
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

  if (pointers.size === 1) {
    dragStart = { x: event.clientX, y: event.clientY, ox: offset.x, oy: offset.y };
    pinchStart = null;
  } else if (pointers.size === 2) {
    // 从单指切到双指：以此刻为基准，别把之前拖的距离算进缩放里
    const geometry = pinchGeometry();
    dragStart = null;
    pinchStart = { ...geometry, zoom: zoom.value, ox: offset.x, oy: offset.y };
  }
}

function onPointerMove(event) {
  if (!pointers.has(event.pointerId)) return;
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

  if (pointers.size === 1 && dragStart) {
    offset.x = dragStart.ox + (event.clientX - dragStart.x);
    offset.y = dragStart.oy + (event.clientY - dragStart.y);
    clampOffset();
    return;
  }

  if (pointers.size === 2 && pinchStart) {
    const geometry = pinchGeometry();
    // 先定缩放，再按双指中点的位移去平移——手指一边张一边挪时手感才跟得上
    setZoom(zoomFromPinch(pinchStart.zoom, pinchStart.dist, geometry.dist));
    clampOffset();
    offset.x = pinchStart.ox + (geometry.midX - pinchStart.midX);
    offset.y = pinchStart.oy + (geometry.midY - pinchStart.midY);
    clampOffset();
  }
}

function onPointerUp(event) {
  pointers.delete(event.pointerId);
  try {
    frame.value?.releasePointerCapture?.(event.pointerId);
  } catch {
    // 同上：没捕获成功时释放会抛，忽略
  }

  if (pointers.size === 1) {
    // 双指松开一根：剩下的那根接着拖，不要跳
    const [remaining] = pointerList();
    dragStart = { x: remaining.x, y: remaining.y, ox: offset.x, oy: offset.y };
    pinchStart = null;
  } else if (pointers.size === 0) {
    dragStart = null;
    pinchStart = null;
  }
}

function onWheel(event) {
  if (!ready.value) return;
  // 触控板捏合会以 ctrl + wheel 的形式过来，和滚轮滚共用一条：都是缩放
  setZoom(zoomFromWheel(zoom.value, event.deltaY));
}

/* ── 出图 ─────────────────────────────────────────────── */

function confirm() {
  if (!ready.value) return;
  const rect = cropRect(source, stage.value, zoom.value, offset);

  const out = document.createElement("canvas");
  out.width = OUTPUT;
  out.height = OUTPUT;
  const context = out.getContext("2d");
  // 透明 PNG 压成 JPEG 会变成黑底，先垫一层白
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, OUTPUT, OUTPUT);
  context.imageSmoothingQuality = "high";
  context.drawImage(canvas.value, rect.x, rect.y, rect.size, rect.size, 0, 0, OUTPUT, OUTPUT);
  emit("confirm", out.toDataURL("image/jpeg", 0.85));
}

function onKeydown(event) {
  if (event.key === "Escape") emit("cancel");
}

onMounted(() => {
  // 窄屏上 CSS 会把方框缩到视口以内：量出真实宽度，顺便把高度补成正方形。
  // 几何计算用 stage（真实像素），不能写死 280。
  const el = frame.value;
  const measured = el?.clientWidth || 0;
  if (el && measured > 0) {
    el.style.height = `${measured}px`;
    stage.value = measured;
  }
  loadImage();
  document.addEventListener("keydown", onKeydown);
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <Teleport to="body">
    <div class="crop-mask">
      <div class="crop-sheet" role="dialog" aria-modal="true" aria-label="调整头像">
        <div class="crop-head">
          <h3>调整头像</h3>
          <p>拖动调整位置，双指或滚轮缩放。</p>
        </div>

        <div
          ref="frame"
          class="crop-frame"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerUp"
          @wheel.prevent="onWheel"
        >
          <canvas v-show="ready" ref="canvas" class="crop-canvas" :style="canvasStyle"></canvas>
          <span class="crop-grid" aria-hidden="true"></span>
          <p v-if="error" class="crop-tip crop-tip--error">{{ error }}</p>
          <p v-else-if="!ready" class="crop-tip">正在读取图片…</p>
        </div>

        <div class="crop-zoom">
          <button class="zoom" :disabled="!canZoomOut" aria-label="缩小" @click="zoomOut">−</button>
          <input
            class="crop-range"
            type="range"
            aria-label="缩放"
            :min="MIN_ZOOM"
            :max="MAX_ZOOM"
            step="0.01"
            :value="zoom"
            @input="setZoom(Number($event.target.value))"
          />
          <button class="zoom" :disabled="!canZoomIn" aria-label="放大" @click="zoomIn">+</button>
          <button class="reset" :disabled="!ready" @click="resetView">还原</button>
        </div>

        <div class="crop-actions">
          <button class="line" @click="emit('cancel')">取消</button>
          <button class="primary" :disabled="!ready" @click="confirm">用这张</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.crop-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: grid;
  place-items: center;
  padding: 18px;
  background: rgba(17, 19, 22, .52);
  backdrop-filter: blur(2px);
  overscroll-behavior: contain;
}

.crop-sheet {
  width: 100%;
  max-width: 340px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 16px 16px;
  border-radius: 18px;
  background: linear-gradient(155deg,#fffcf4,#ecf7f2);
  color: var(--ink, #15171a);
  box-shadow: 0 18px 48px rgba(15, 18, 24, .22);
}

.crop-head h3 { margin: 0 0 4px; font-size: 16px; font-weight: 600; }
.crop-head p { margin: 0; font-size: 12px; line-height: 1.65; color: var(--muted, #7b838f); }

.crop-frame {
  position: relative;
  /* 280 是基准；弹层比这更窄时（小屏手机）跟着缩，别顶出去。
     高度不交给 aspect-ratio：老 WebView 不认它，方框会塌成 0；onMounted
     里量到实际宽度后会把它补成正方形。 */
  width: 280px;
  max-width: 100%;
  height: 280px;
  margin: 0 auto;
  overflow: hidden;
  border-radius: 16px;
  background: #f1f3f6;
  touch-action: none;   /* 交给 pointer 事件，别让浏览器拿去滚页面 */
  cursor: grab;
  user-select: none;
}
.crop-frame:active { cursor: grabbing; }

.crop-canvas {
  position: absolute;
  display: block;
  max-width: none;   /* 别让通用样式把绝对定位的图压回容器宽度 */
  pointer-events: none;
}

/* 三分线：给个构图参考，不挡交互 */
.crop-grid {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background:
    linear-gradient(to right, rgba(255, 255, 255, .55) 1px, transparent 1px) 33.333% 0 / 33.333% 100% no-repeat,
    linear-gradient(to right, rgba(255, 255, 255, .55) 1px, transparent 1px) 66.666% 0 / 33.333% 100% no-repeat,
    linear-gradient(to bottom, rgba(255, 255, 255, .55) 1px, transparent 1px) 0 33.333% / 100% 33.333% no-repeat,
    linear-gradient(to bottom, rgba(255, 255, 255, .55) 1px, transparent 1px) 0 66.666% / 100% 33.333% no-repeat;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .7);
}

.crop-tip {
  position: absolute;
  inset: 0;
  margin: 0;
  display: grid;
  place-items: center;
  padding: 20px;
  text-align: center;
  font-size: 13px;
  color: var(--muted, #7b838f);
}
.crop-tip--error { color: #d9534f; }

.crop-zoom { display: flex; align-items: center; gap: 10px; }
.zoom {
  flex: none;
  width: 30px;
  height: 30px;
  border: 1px solid var(--line-strong, #d3d7de);
  border-radius: 10px;
  background: transparent;
  color: var(--ink, #15171a);
  font-size: 16px;
  line-height: 1;
}
.zoom:disabled { opacity: .35; }
.reset {
  flex: none;
  margin-left: auto;
  padding: 5px 10px;
  border: none;
  background: none;
  color: var(--muted, #7b838f);
  font-size: 12px;
}
.reset:disabled { opacity: .35; }

.crop-range {
  flex: 1;
  min-width: 0;
  accent-color: var(--accent-a, #004c4a);
}

.crop-actions { display: flex; gap: 10px; }
.crop-actions button {
  flex: 1;
  padding: 11px;
  border-radius: 12px;
  font: inherit;
  font-size: 14px;
}
.line {
  border: 1px solid var(--line-strong, #d3d7de);
  background: transparent;
  color: var(--ink, #15171a);
}
.primary {
  border: none;
  background: var(--gradient, linear-gradient(100deg, #004c4a, #11716a));
  color: #fff;
}
.primary:disabled { opacity: .45; }
</style>
