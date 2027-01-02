<script setup>
import LensIcon from "./LensIcon.vue";
import { computed, ref, shallowRef } from "vue";
import { Capacitor, registerPlugin } from "@capacitor/core";
import { routeChoices } from "./places.js";

const props = defineProps({ places: { type: Array, required: true }, canRemind: Boolean });
defineEmits(["depart", "check-dining"]);
const choosing = shallowRef(null);
const expanded = ref(false);
const maps = registerPlugin("MapRoutes");
const routeError = ref("");
async function navigate(event, route) {
  choosing.value = null;
  if (Capacitor.getPlatform() !== "android") return;
  event.preventDefault();
  routeError.value = "";
  try {
    await maps.open({ uri: route.uri });
  } catch (e) {
    routeError.value = e.message || "无法打开地图，请检查手机设置。";
  }
}
const visible = computed(() => props.places.slice(0, expanded.value ? 12 : 3)
  .map(place => ({ ...place, routes: routeChoices(place) })));
</script>

<template>
  <section class="places" aria-label="地图候选">
    <header><LensIcon name="place" :size="15"/>{{ places.length }} 个地点<span>百度地图</span></header>
    <p v-if="places.some(p => p.verifyIngredients)">已按店名和分类初筛，食材及过敏风险请向商家核实。</p>
    <article v-for="(place, i) in visible" :key="i">
      <div class="place-title"><strong>{{ place.name }}</strong><span v-if="place.price">约 ¥{{ place.price }}/人</span></div>
      <p>{{ place.address || "暂无地址" }}</p>
      <footer>
        <span>{{ place.distance ? "直线约 " + place.distance : "" }}</span>
        <button v-if="canRemind" type="button" @click="$emit('depart', place)">提醒出发</button>
        <button v-if="place.routes.length" :aria-expanded="choosing === place" type="button"
                @click="choosing = choosing === place ? null : place">驾车路线 {{ choosing === place ? '▴' : '▾' }}</button>
        <small v-else>暂无坐标</small>
      </footer>
      <nav v-if="choosing === place" aria-label="选择导航地图">
        <a v-for="route in place.routes" :key="route.label" :href="route.url"
           target="_blank" rel="noopener noreferrer" @click="navigate($event, route)">{{ route.label }}</a>
      </nav>
    </article>
    <button type="button" @click="$emit('check-dining')" class="check-time"><LensIcon name="clock" :size="16"/>检查约饭时段</button>
    <p v-if="routeError" role="alert">{{ routeError }}</p>
    <button v-if="places.length > 3" type="button" :aria-expanded="expanded"
            @click="expanded = !expanded">
      {{ expanded ? "收起" : "查看其余 " + (places.length - 3) + " 处" }}
    </button>
  </section>
</template>

<style scoped>
.places { margin: 14px 0 4px; display: grid; gap: 8px; white-space: normal; }
nav { display: flex; justify-content: space-between; border-top: 1px solid var(--line-strong); }
header, footer { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 12px; }
header span, footer button:first-of-type, small { margin-left: auto; }
header, p, small { color: var(--muted); }
article { border-top:1px solid var(--line); padding-top:10px }
.place-title { display:flex; align-items:baseline; justify-content:space-between; gap:5px; flex-wrap:wrap }
.place-title span { color:var(--accent-a); font-size:13px }
.check-time { display:flex; justify-content:center; align-items:center; gap:6px; background:#fff7; box-shadow:var(--edge); border-radius:14px }
nav { flex-wrap:wrap }
header { border:0; padding:0 }

strong { font-size: 15px; }
p { margin: 5px 0; font-size: 13px; line-height: 1.5; }
a, button { color: inherit; font-weight: 600; font-size: 13px; padding: 10px 4px; }
button { background: transparent; border: 0; cursor: pointer; }
</style>
