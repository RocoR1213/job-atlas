<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { use, init } from 'echarts/core'
import { ScatterChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'
use([LabelLayout, ScatterChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer])

const props = defineProps({ items: Array, rules: Boolean, selected: Array })
const emit = defineEmits(['choose'])
const el = ref(null)
let chart, resize
const pct = n => (n * 100).toFixed(2) + '%'
const points = computed(() => props.items.map(item => ({
  name:item.skills.join(' + '), item,
  value:props.rules ? [item.support * 100, item.lift] : [item.gain, item.companies],
})))
function draw() {
  if (!chart || !el.value.clientWidth) return
  const rules = props.rules
  const top = points.value
  // 推荐图标出未被其他展示方案同时超过的点；规则图用对数轴保留低提升度组合。
  const notable = rules ? [top[0], [...top].sort((a,b) => b.value[1]-a.value[1])[0], [...top].sort((a,b) => a.value[1]-b.value[1])[0]]
    : top.filter(p => !top.some(other => other !== p && other.value[0] >= p.value[0] && other.value[1] >= p.value[1] && (other.value[0]>p.value[0] || other.value[1]>p.value[1]))).slice(0,3)
  // 右端标签向内收，低提升度标签放在点的右侧，避开上方密集区。
  const rightmost = rules ? Math.max(...top.map(p => p.value[0])) : null
  const lowest = rules ? notable[2] : null
  chart.resize()
  chart.setOption({
    animation:false, grid:{left:64,right:rules ? 76 : 48,top:41,bottom:51},
    tooltip:{trigger:'item',renderMode:'richText',confine:true,formatter:({data:p}) => {
      const v = p.item
      return rules ? [p.name, '支持度 '+pct(v.support)+' · 提升度 '+v.lift.toFixed(2), ...v.rules.map(r=>r.first+' → '+r.second+'  '+pct(r.confidence))].join('\n')
        : p.name+'\n新增 '+v.gain+' 岗 · '+v.companies+' 家企业'
    }},
    xAxis:{type:'value',name:rules?'支持度（%）':'新增岗位数',nameLocation:'middle',nameGap:29,scale:!rules,minInterval:rules?0:1},
    yAxis:{type:rules?'log':'value',name:rules?'提升度（对数刻度）':'覆盖企业数',scale:true,splitLine:{lineStyle:{color:'#dfe5e7'}}},
    series:[{type:'scatter',data:top.map(p=>({...p,
      symbolSize:rules?9+12*Math.sqrt(p.item.confidence):14,
      itemStyle:{color: props.selected?.join('|')===p.item.skills.join('|')?'#b75c34':rules && p.item.lift<1?'#788492':'#32678a',opacity:.84},
      label:{show:notable.includes(p),formatter:p.name,position:p === lowest ? 'right' : 'top',
        align:p.value[0] === rightmost ? 'right' : p === lowest ? 'left' : 'center',
        distance:rules ? 9 : 5,fontSize:11,color:'#263f54'},
    })),labelLayout:{hideOverlap:true,moveOverlap:rules ? 'shiftY' : 'shiftX'},emphasis:{scale:1.3},
    ...(rules ? {markLine:{silent:true,symbol:'none',lineStyle:{color:'#9a593b',type:'dashed'},label:{position:'insideEndTop',formatter:'独立基准 1'},data:[{yAxis:1}]}} : {})}]
  }, true)

}
onMounted(() => {
  chart=init(el.value)
  chart.on('click',e=>{ if(e.data?.item) emit('choose',e.data.item) })
  resize=new ResizeObserver(draw); resize.observe(el.value); draw()
})
watch(()=>[props.items,props.selected],draw,{flush:'post'})
onBeforeUnmount(()=>{resize?.disconnect();chart?.dispose()})
</script>
<template><div class="skill-scatter" ref="el" role="img" :aria-label="rules?'技能组合的支持度与提升度，点大小表示最高单向置信度':'推荐方案新增岗位数与覆盖企业数'"></div></template>
<style scoped>.skill-scatter{height:clamp(275px,35vh,380px);width:100%;min-width:0}</style>
