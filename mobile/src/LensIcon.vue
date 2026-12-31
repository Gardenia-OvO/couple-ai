<script setup>
defineProps({ name: String, size: { type: Number, default: 21 } });
const shape = {
  movie:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 4v16M17 4v16M3 10h4m10 0h4M3 15h4m10 0h4"/>',
  hill:'<path d="M2 19 10 5l5 9 3-5 4 10ZM7 10l3 2 2-2"/>',
  gift:'<rect x="3" y="8" width="18" height="5" rx="1"/><path d="M5 13v8h14v-8M12 8v13M12 8C2 8 5-2 10 4Zm0 0c10 0 7-10 2-4Z"/>',
  expand:'<path d="M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6"/>',
  shrink:'<path d="M10 4v6H4m10-6v6h6m-6 10v-6h6M4 14h6v6"/>',
  bell:'<path d="M18.5 9a6.5 6.5 0 1 0-13 0c0 4-1.1 5.4-2.1 7-.6 1-.1 1.8 1.2 1.8h14.8c1.3 0 1.8-.8 1.2-1.8-1-1.6-2.1-3-2.1-7ZM10 20.5q2 2.3 4 0M12 2.5V1.4"/>',
  today:'<rect x="3" y="4.5" width="18" height="16.5" rx="5"/><path d="M8 2.5v4m8-4v4M3 10h18m-13 5h3"/>',
  chat:'<path d="M20.8 11a8.7 8.7 0 0 1-9 9 12 12 0 0 1-3.3-.5l-4.2 1.2.9-4.4a8.7 8.7 0 0 1 6.5-14M12 9.5q0 2-2 2 2 0 2 2 0-2 2-2-2 0-2-2Zm5.5-8q.35 3.8 4.1 4.3-3.8.4-4.1 4.1Q17 6.2 13.3 5.8q3.8-.4 4.2-4.3Z"/>',
  us:'<circle cx="8.3" cy="13.4" r="6.4"/><circle cx="15.7" cy="10.6" r="6.4"/>',
  book:'<path d="M12 6.1Q7 2.8 2 4.6v14.1q6-1.5 10 1.5 4-3 10-1.5V4.6Q17 2.8 12 6.1Zm0 0v14M17.5 4v6"/>',
  lock:'<rect x="5.2" y="10" width="13.6" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4.3v2.6"/>',
  plus:'<path d="M5 12h14M12 5v14"/>',
  back:'<path d="m14.5 5-7 7 7 7"/>',
  right:'<path d="m9.5 5 7 7-7 7"/>',
  arrow:'<path d="M3.5 12h17m-7-7 7 7-7 7"/>',
  send:'<path d="M12 20V4m-7 7 7-7 7 7"/>',
  check:'<path d="m4.5 12 5.2 5.2L19.6 7"/>',
  clock:'<circle cx="12" cy="12" r="9.2"/><path d="M12 7v5l3.7 2.2"/>',
  spark:'<path d="M10 4q.7 8.7 8.8 9Q11 14 10 22q-1-8-9-9 8-.7 9-9Zm8-3q.4 4.5 4.5 5-4.1.5-4.5 5-.5-4.5-4.5-5Q17.6 5.5 18 1Z"/>',
  bag:'<path d="M3.5 8h17l.8 11q0 2-2 2H4.7q-2 0-2-2ZM8 10V7a4 4 0 1 1 8 0v3"/>',
  gym:'<path d="m7.7 16.3 8.6-8.6M2 13l9 9M13 2l9 9M4.8 10.1l9 9m-3.6-14.3 9 9M2.5 16.5l5 5m9-19 5 5"/>',
  moon:'<path d="M20.8 14A9.3 9.3 0 0 1 10 3a9.1 9.1 0 1 0 10.8 11ZM17 2v6m-3-3h6"/>',
  place:'<path d="M19.6 10q0 5-7.6 12Q4.4 15 4.4 10A7.6 7.6 0 1 1 19.6 10Z"/><circle cx="12" cy="10" r="2.6"/>',
  dinner:'<path d="M4 2v6a4 4 0 0 0 8 0V2m-4 0v20M20 2v20m0-8h-4q-.7-7 4-12Z"/>',
  history:'<path d="M3 6v5h5m-5 0a9 9 0 1 1 2.4 7.2M12 7v5l3.5 2"/>',
  close:'<path d="m5.5 5.5 13 13m0-13-13 13"/>',
  leaf:'<path d="M5 18C1 9 9 5 21 3c-1 11-6 19-16 15Zm-2 3 12-12"/>',
  cup:'<path d="M3 9h14v5a7 7 0 0 1-14 0Zm14 0h2a3 3 0 0 1 0 6h-2M7 2v3m5-2v2"/>'
};
</script>

<template>
  <svg :width="size" :height="size" aria-hidden="true" fill="none" stroke="currentColor"
    viewBox="0 0 24 24" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
    v-html="shape[name]" />
</template>
