<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([GraphChart, TooltipComponent, CanvasRenderer])
const props = defineProps({ pairs: Array, selected: Array, focus: String })
const emit = defineEmits(['choose','focus'])
const box = ref(null)
let chart, observer

// 以共现岗位数加权选出中心技能，外围相连的技能尽量相邻排列。
const layout = computed(() => {
  const adjacent = new Map()
  for (const pair of props.pairs) {
    for (const skill of pair.skills) {
      if (!adjacent.has(skill)) adjacent.set(skill, [])
      adjacent.get(skill).push(pair)
    }
  }
  const weight = skill => adjacent.get(skill).reduce((sum, p) => sum + p.jobs, 0)
  const names = [...adjacent.keys()].sort((a, b) => weight(b) - weight(a))
  const [center, ...outer] = names
  const ring = [], remaining = new Set(outer)
  function visit(skill) {
    if (!remaining.delete(skill)) return
    ring.push(skill)
    for (const pair of adjacent.get(skill)) visit(pair.skills.find(s => s !== skill))
  }
  for (const name of [...outer].sort((a, b) => adjacent.get(a).length - adjacent.get(b).length)) visit(name)
  return { center, ring, adjacent }
})

const labelWidth = name => Math.max(46, 20 + Array.from(name).reduce((n, c) => n + (c.charCodeAt(0) > 127 ? 14 : 9), 0))

// 较密的技能环在上下两边均匀排布，窄屏增加两侧的行数以留出标签空间。
function ringLayout(names, width) {
  const half = Math.max(...names.map(labelWidth)) / 2 + 8
  const rx = width / 2 - half
  const columns = Math.max(2, Math.min(Math.floor(names.length / 2), 1 + Math.floor(1.64 * rx / (2 * half))))
  const right = Math.ceil((names.length - 2 * columns) / 2), left = names.length - 2 * columns - right
  return {
    height: (right + 1) * 44 + 80,
    point(i, ry) {
      if (i < columns || (i >= columns + right && i < 2 * columns + right)) {
        const top = i < columns
        const t = top ? i / (columns - 1) : 1 - (i - columns - right) / (columns - 1)
        return [rx * 0.82 * (2 * t - 1), (top ? -ry : ry) * (1 - 0.06 * (2 * t - 1) ** 2)]
      }
      const east = i < columns + right
      const t = east ? (i - columns + 1) / (right + 1) : 1 - (i - 2 * columns - right + 1) / (left + 1)
      return [(east ? rx : -rx) * (0.82 + 0.18 * Math.sin(t * Math.PI)), ry * (2 * t - 1) * 0.94]
    }
  }
}

function draw() {
  const el = box.value
  if (!el?.clientWidth || !el.clientHeight || !props.pairs.length) return
  const { center, ring } = layout.value
  const width = el.clientWidth
  const dense = ring.length > 10 ? ringLayout(ring, width) : null
  el.style.minHeight = dense ? dense.height + 'px' : ''
  if (!chart) {
    chart = init(el, null, { renderer: 'canvas' })
    chart.on('click', e => {
      if (e.dataType === 'edge') emit('choose',e.data.pair)
      if (e.dataType === 'node') emit('focus',e.name)
    })
  }
  chart.resize()
  const height = el.clientHeight
  // 给外围弧线预留上下空间，同时保留相邻节点的行距。
  const rx = width / 2 - 53, ry = height / 2 - 40
  const nodes = [center, ...ring].map((name, i) => {
    const angle = (i - 1) * 2 * Math.PI / ring.length - Math.PI / 2
    const active = props.focus ? props.focus===name : props.selected.includes(name)
    const [x, y] = !i ? [0, 0] : dense ? dense.point(i - 1, ry) : [rx * Math.cos(angle), ry * Math.sin(angle)]
    return { name, x, y, symbolSize: [labelWidth(name), active ? 36 : 32],
      itemStyle: { color: active ? '#244c72' : '#eef3f5', borderColor: active ? '#244c72' : '#94a9b7', borderWidth: 1.5 },
      label: { color: active ? '#ffffff' : '#27445d', fontWeight: 600 } }
  })
  const maxJobs = Math.max(...props.pairs.map(g => g.jobs))
  const links = props.pairs.map(pair => {
    const active = props.focus ? pair.skills.includes(props.focus) : pair.skills.every(s => props.selected.includes(s))
    return { source: pair.skills[0], target: pair.skills[1], pair,
      lineStyle: { curveness: pair.skills.includes(center) ? 0 : 0.24, width: 1 + 5 * pair.jobs / maxJobs, color: active ? '#b75c34' : '#a5b8c3', opacity: active ? 1 : props.focus ? 0.23 : 0.72 } }
  })
  // 按画布实际尺寸设置坐标范围，窄屏上保留节点标签的宽度。
  const xs = nodes.map(n => n.x), ys = nodes.map(n => n.y)
  chart.setOption({
    animation: false,
    tooltip: { renderMode: 'richText', confine: true, formatter: e => e.dataType === 'edge'
      ? e.data.pair.skills.join(' + ') + '\n' + e.data.pair.jobs + ' 个岗位 · ' + e.data.pair.companies + ' 家企业'
      : e.name + ' · ' + layout.value.adjacent.get(e.name).length + ' 个技能对' },
    series: [{ type: 'graph', layout: 'none', symbol: 'roundRect', roam: false,
      left: width / 2 + Math.min(...xs), right: width / 2 - Math.max(...xs),
      top: height / 2 + Math.min(...ys), bottom: height / 2 - Math.max(...ys),
      label: { show: true, position: 'inside', fontSize: 13 },
      emphasis: { focus: 'adjacency' }, edgeSymbol: ['none', 'none'],
      data: nodes, links }]
  }, true)
}
watch(() => [props.pairs, props.selected, props.focus], draw, { flush: 'post' })
onMounted(() => {
  observer = new ResizeObserver(draw)
  observer.observe(box.value)
  draw()
})
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose() })
</script>

<template>
  <div ref="box" class="association-network" role="img"
    aria-label="技能共现关系图。线越粗，共同要求两项技能的岗位越多。下方组合列表可查看相同数据。" />
</template>
