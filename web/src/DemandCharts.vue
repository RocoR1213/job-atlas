<script setup>
import { computed } from 'vue'
import { educationLabel, fmt, pct } from './state.js'
const props = defineProps({ data: Object })
const degrees = computed(() => {
  const counts = new Map()
  for (const { education, jobs } of props.data.dimensions) {
    const name = educationLabel(education)
    counts.set(name, (counts.get(name) || 0) + jobs)
  }
  return [...counts].sort((a, b) => b[1] - a[1])
})
</script>
<template>
  <section class="distribution" aria-label="岗位需求结构">
    <article>
      <h3>岗位的学历门槛</h3>
      <p>最低学历及其他原文表述</p>
      <div class="small-bars">
        <div v-for="[label, n] in degrees" :key="label">
          <span>{{ label }}</span
          ><i><b :style="{ width: (100 * n) / degrees[0][1] + '%' }"></b></i
          ><strong>{{ pct(n, data.total.jobs) }}</strong>
        </div>
      </div>
      <p v-if="!degrees.length">当前范围暂无岗位</p>
    </article>
    <article>
      <h3>高频必需技能</h3>
      <p>按要求该项技能的岗位数排列 · 前六项</p>
      <div class="small-bars skills">
        <div v-for="r in data.top_skills" :key="r.skill">
          <span>{{ r.skill }}</span
          ><i><b :style="{ width: (100 * r.jobs) / data.top_skills[0].jobs + '%' }"></b></i
          ><strong>{{ fmt(r.jobs) }}</strong>
        </div>
      </div>
      <p v-if="!data.top_skills.length">没有可确认的独立必需技能。</p>
    </article>
  </section>
</template>
