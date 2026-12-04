<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { SankeyChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import { educationLabel, fmt, options, pct, recruitColors } from './state.js'

echarts.use([SankeyChart, CanvasRenderer])
const props = defineProps({ dimensions: Array, area: String })
const root = ref(null), active = ref(null)
let chart, resize

// 每个岗位只属于一条流带，带宽表示岗位数。
const flows = computed(() => {
  const grouped = new Map()
  for (const { recruit_type, education, jobs } of props.dimensions) {
    const source = options.value.types[recruit_type], target = educationLabel(education)
    const key = source + '/' + target
    const band = grouped.get(key) || { source, target, value: 0 }
    band.value += jobs
    grouped.set(key, band)
  }
  return [...grouped.values()].sort((a, b) => b.value - a.value)
})
const current = computed(() => active.value || flows.value[0])
const sourceTotal = computed(() => flows.value.reduce((n, d) => n + (d.source === current.value?.source ? d.value : 0), 0))
function draw() {
  if (!chart || !root.value.clientWidth) return
  const nodes = [...new Set(flows.value.flatMap(d => [d.source, d.target]))]
  chart.setOption({
    animation: false,
    series: [{
      type: 'sankey', left: 48, right: 67, top: 12, bottom: 12, nodeWidth: 10, nodeGap: 14,
      draggable: false, emphasis: { focus: 'adjacency' },
      levels: [
        { depth: 0, label: { position: 'left' } },
        { depth: 1, label: { position: 'right' }, itemStyle: { color: '#78968e' } },
      ],
      label: { color: '#273c50', fontSize: 13 },
      lineStyle: { color: 'source', opacity: 0.43, curveness: 0.5 },
      data: nodes.map(name => ({ name, itemStyle: { color: recruitColors[name] || (name === '其他' ? '#b7bec3' : '#78968e') } })),
      links: flows.value,
    }],
  }, true)
}
function inspect(event) {
  if (event.dataType === 'edge') active.value = event.data
}
watch(flows, () => {
  active.value = null
  draw()
}, { flush: 'post' })
onMounted(() => {
  chart = echarts.init(root.value)
  chart.on('mouseover', inspect)
  chart.on('click', inspect)
  resize = new ResizeObserver(() => { if (root.value.clientWidth) chart.resize() })
  resize.observe(root.value)
  draw()
})
onBeforeUnmount(() => {
  resize.disconnect()
  chart.dispose()
})
</script>
<template>
  <section class="education-flow" aria-label="招聘类型与学历要求流向图">
    <header><h3>{{ area }} · 招聘类型与学历要求</h3><p>每条流带连接一类招聘和一项学历要求，带宽表示岗位数。</p></header>
    <div v-show="flows.length" ref="root" class="flow-canvas" role="img" aria-label="左侧为招聘类型，右侧为学历要求"></div>
    <p v-if="!current" class="empty">当前范围暂无岗位</p>
    <template v-else>
      <div class="flow-value"><b>{{ current.source }} → {{ current.target }}</b>
        <span>{{ fmt(current.value) }} 岗 · 占{{ current.source }}岗位的 {{ pct(current.value, sourceTotal) }}</span>
      </div>
      <details class="flow-details"><summary>查看各组合岗位数</summary>
        <table><thead><tr><th>招聘类型</th><th>学历要求</th><th>岗位数</th></tr></thead><tbody>
          <tr v-for="band in flows" :key="band.source + band.target">
            <td>{{ band.source }}</td><td>{{ band.target }}</td><td>{{ fmt(band.value) }}</td>
          </tr>
        </tbody></table>
      </details>
    </template>
  </section>
</template>
