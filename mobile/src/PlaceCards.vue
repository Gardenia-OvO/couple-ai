<script setup>
import { computed, ref, shallowRef } from "vue";
import { routeChoices } from "./places.js";

const props = defineProps({ places: { type: Array, required: true } });
const choosing = shallowRef(null);
const expanded = ref(false);
const visible = computed(() => props.places.slice(0, expanded.value ? 12 : 3)
  .map(place => ({ ...place, routes: routeChoices(place) })));
</script>

<template>
  <section class="places" aria-label="地图候选">
    <header>地图候选 · {{ places.length }} 处 <span>百度地图</span></header>
    <article v-for="(place, i) in visible" :key="i">
      <strong>{{ place.name }}</strong>
      <p>{{ place.address || "暂无地址" }}</p>
      <footer>
        <span>{{ place.distance ? "直线约 " + place.distance : "" }}</span>
        <span v-if="place.price">人均约 ¥{{ place.price }}</span>
        <button v-if="place.routes.length" :aria-expanded="choosing === place" type="button"
                @click="choosing = choosing === place ? null : place">驾车路线 {{ choosing === place ? '▴' : '▾' }}</button>
        <small v-else>暂无坐标</small>
      </footer>
      <nav v-if="choosing === place" aria-label="选择导航地图">
        <a v-for="route in place.routes" :key="route.label" :href="route.url"
           target="_blank" rel="noopener noreferrer" @click="choosing = null">{{ route.label }}</a>
      </nav>
    </article>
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
header span, footer button, small { margin-left: auto; }
header, p, small { color: var(--muted); }
article { border: 1px solid var(--line-strong); border-radius: 14px; padding: 12px; }
strong { font-size: 15px; }
p { margin: 5px 0; font-size: 13px; line-height: 1.5; }
a, button { color: inherit; font-weight: 600; font-size: 13px; padding: 10px 4px; }
button { background: transparent; border: 0; cursor: pointer; }
</style>
