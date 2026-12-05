<script setup>
import { computed } from 'vue'
const props = defineProps({ items: Array, selected: String })
defineEmits(['select'])
const roles = { '点名':['#284e79','原句直接点名工具'], '举例':['#77a2bb','作为工具示例'], '任选':['#ba6944','多项工具任选'], '备选':['#937aa0','作为备选方案'], '通用能力':['#668a79','描述通用 AI 编程能力'], '多种方式':['#a59c83','同一岗位有多种提及方式'] }
const ranked = computed(() => {
  const byTool = new Map()
  for (const item of props.items) {
    if (!byTool.has(item.tool)) byTool.set(item.tool, { tool:item.tool, count:0, parts:[] })
    const row = byTool.get(item.tool)
    row.count += item.jobs
    row.parts.push(item)
  }
  return [...byTool.values()].sort((a,b) => b.count - a.count || a.tool.localeCompare(b.tool)).slice(0,8)
})
const present = computed(() => Object.keys(roles).filter(r => ranked.value.some(x => x.parts.some(v => v.role === r))))
</script>
<template>
<section v-if="ranked.length" class="role-chart">
  <header><h2>工具与提及方式</h2><span>岗位数</span></header>
  <div class="role-legend"><span v-for="r in present" :key="r" :title="roles[r][1]"><i :style="{background:roles[r][0]}"></i>{{ r }}</span></div>
  <button v-for="row in ranked" :key="row.tool" :aria-pressed="row.tool === selected" @click="$emit('select',row.tool)">
    <span>{{ row.tool }}</span><span class="role-track"><i v-for="v in row.parts" :key="v.role" :title="v.role+' · '+v.jobs+' 岗'" :style="{width:100*v.jobs/ranked[0].count+'%',background:roles[v.role]?.[0]}"></i></span><b>{{ row.count }}</b>
  </button>
</section>
</template>
<style scoped>
.role-chart {margin:22px 0 8px;border-top:2px solid var(--ink);padding-top:12px}.role-chart header,.role-legend{display:flex;align-items:center;justify-content:space-between}.role-chart header span,.role-legend{font-size:12px}.role-legend{justify-content:flex-start;gap:12px;flex-wrap:wrap;margin:10px 0}.role-legend i,.heat-key i{display:inline-block;width:9px;height:9px;margin-right:4px}.role-chart button{display:grid;grid-template-columns:minmax(92px,1fr) 2fr 36px;width:100%;align-items:center;gap:10px;text-align:left;padding:6px 2px;background:transparent;border:0}.role-chart button[aria-pressed=true],.role-chart button:hover{background:#e9eff2}.role-chart b{text-align:right}.role-track{display:flex;height:14px;background:#edf0ef}.role-track i{display:block}
</style>
