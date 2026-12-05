<script setup>
import { computed } from 'vue'
import { fmt, pct, options, recruitColors, showJobs } from './state.js'
const props = defineProps({ data: Object, area: String })
const types = computed(() => {
  const counts = new Map()
  for (const { recruit_type, jobs } of props.data.dimensions)
    counts.set(recruit_type, (counts.get(recruit_type) || 0) + jobs)
  return [...counts].sort((a, b) => b[1] - a[1])
})
const ring = computed(() => {
  let pos = 0
  const stops = types.value.map(([k, n]) => {
    const start = pos
    pos += (100 * n) / props.data.total.jobs
    return recruitColors[options.value.types[k]] + ' ' + start + '% ' + pos + '%'
  })
  return stops.length ? 'conic-gradient(' + stops.join(',') + ')' : '#e6ebf0'
})
</script>
<template>
  <article>
    <h3>{{ area }} · 招聘类型</h3>
    <div class="ring-layout">
      <div class="ring" role="img" aria-label="招聘类型占比" :style="{ background: ring }">
        <div>
          <b>{{ types.length }}</b
          ><span>类招聘</span>
        </div>
      </div>
      <div class="ring-labels">
        <button
          v-for="[k, n] in types"
          :key="k"
          @click="showJobs({ ...data.query, types: [k] }, options.types[k] + '岗位')"
        >
          <i :style="{ background: recruitColors[options.types[k]] }"></i>{{ options.types[k] || k }}
          <strong>{{ pct(n, data.total.jobs) }}</strong>
        </button>
      </div>
    </div>
  </article>
</template>
