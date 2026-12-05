<script setup>
import SouthSeaInset from './SouthSeaInset.vue'
import { shallowRef, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import * as ec from 'echarts/core'
import { MapChart } from 'echarts/charts'
import { TooltipComponent, VisualMapComponent } from 'echarts/components'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'
import { projectGeometry } from './nationalProjection.js'
import { options, fmt } from './state.js'
ec.use([LabelLayout, MapChart, TooltipComponent, VisualMapComponent, CanvasRenderer])
const props = defineProps({
  rows: Array,
  total: Object,
  province: String,
  percent: Boolean,
  denominatorLabel: String,
  selected: String,
  active: Boolean,
  mode: String,
})
const emit = defineEmits(['region'])
const root = ref(null),
  issue = ref(''),
  zoom = ref(1)
const national = shallowRef(null)
const colors = ['#f7f2df', '#bdd7df', '#76a9c8', '#447aab', '#244477']
const labels = ref([])
let chart,
  resize,
  seq = 0
const files = new Map()
async function json(url) {
  if (!files.has(url))
    files.set(
      url,
      fetch(url).then((r) => {
        if (!r.ok) throw Error('边界载入失败')
        return r.json()
      }),
    )
  return files.get(url)
}
async function draw() {
  if (!chart || !props.active) return
  const id = ++seq,
    code = props.province || '100000'
  const key = 'atlas-' + code
  issue.value = ''
  try {
    if (code === '100000') national.value = await json(options.value.boundaries.find(b => b.code === code).url)
    if (!ec.getMap(key)) {
      const frozen = options.value.boundaries.find((b) => b.code === code)
      let geo
      if (frozen) geo = code === '100000' ? national.value : await json(frozen.url)
      else if (['110000', '120000', '310000', '500000', '710000', '810000', '820000'].includes(code)) {
        const national = await json(options.value.boundaries[0].url)
        geo = {
          type: 'FeatureCollection',
          features: national.features.filter((f) => String(f.properties.adcode) === code),
        }
      } else if ((await json('/boundaries/manifest.json')).some((a) => a.code === code))
        geo = await json('/boundaries/' + code + '.json')
      else throw Error('该地区可从城市榜查看岗位')
      // 通过行政区代码连接真实边界与统计表，重名地区分别着色。
      ec.registerMap(key, {
        ...geo,
        features: geo.features.map((f) => ({
          ...f,
          geometry: code === '100000' ? projectGeometry(f.geometry, String(f.properties.adcode)) : f.geometry,
          properties: { ...f.properties, regionName: f.properties.name, name: String(f.properties.adcode) },
        })),
      })
    }
    if (id !== seq || !props.active) return
    const rows = new Map((props.rows || []).map((r) => [r.code, r]))
    // 台湾省在本快照只有省级地点，下钻时沿用完整省界与省级合计。
    if (code === '710000' && props.total?.base) rows.set(code, { ...props.total, code })
    const positive = [...rows.values()]
      .filter((r) => r.jobs > 0 && r.decidable)
      .map((r) => r.jobs)
      .sort((a, b) => a - b)
    // 普通岗位数按此层级的四分位着色，方案对比采用相同的固定阈值。
    const ends = props.percent
      ? [5, 20, 50, 100]
      : props.mode === 'gain'
        ? [1, 9, 99, Infinity]
        : [
            ...new Set(
              [0.25, 0.5, 0.75, 1]
                .map((q) => positive[Math.max(0, Math.ceil(q * positive.length) - 1)])
                .filter(Boolean),
            ),
          ]
    const max = [0, ...ends]
    labels.value = max.map((n, i) => {
      if (i === 0) return props.percent ? '0%' : '0'
      if (props.percent) return '>' + max[i - 1] + '–' + n + '%'
      const low = max[i - 1] + 1
      return n === Infinity ? fmt(low) + '+' : low === n ? fmt(n) : fmt(low) + '–' + fmt(n)
    })
    const named = new Set(
      [...rows.values()]
        .sort((a, b) => b.jobs - a.jobs)
        .slice(0, 6)
        .map((r) => r.code),
    )
    const features = ec.getMap(key).geoJSON.features
    const data = features.map((f) => {
      // 海上断续线属于底图，始终使用独立线色，不参与岗位计数。
      if (f.properties.name === '100000_JD') return {
        name: f.properties.name, selected: false, select: { disabled: true },
        tooltip: { show: false }, emphasis: { disabled: true }, label: { show: false },
        itemStyle: { areaColor: '#526677', borderColor: '#526677', borderWidth: 0.8 },
      }
      const r = rows.get(f.properties.name),
        value = r ? (props.percent ? (100 * r.jobs) / (r.denominator || 1) : r.jobs) : 0
      const color = r && (r.decidable || (props.mode === 'demand' && r.denominator))
        ? colors[max.findIndex((n) => value <= n)]
        : '#e5e8eb'
      return {
        name: f.properties.name,
        region: r,
        regionName: f.properties.regionName,
        value,
        label: {
          show: named.has(f.properties.name) || props.selected === f.properties.name,
          color: color === colors[4] || color === colors[3] ? '#fff' : '#213449',
          textBorderColor: color === colors[4] || color === colors[3] ? '#324d68' : '#faf9f4',
          textBorderWidth: 2, offset: f.properties.name === '310000' ? [-6, 2] : [0, 0],
        },
        selected: props.selected === f.properties.name,
        itemStyle: { areaColor: color },
      }
    })
    const names = new Map(
      options.value.regions.flatMap((r) => [
        [r.province_code, r.province_name],
        [r.city_code, r.city_name],
      ]),
    )
    const valuePercent = r => (100 * r.jobs / (r.denominator || 1)).toFixed(1) + '%'
    const short = (s) =>
      (s || '').replace(/壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区|省|市/g, '')
    chart.setOption(
      {
        animation: false,
        tooltip: {
          trigger: 'item',
          renderMode: 'richText',
          backgroundColor: '#fff',
          padding: 12,
          formatter: (p) => {
            const r = p.data?.region
            return [
              p.data?.regionName || names.get(p.name),
              r && (r.decidable || (props.mode === 'demand' && r.denominator))
                ? fmt(r.jobs) + ' 个岗位  ·  ' + fmt(r.companies) + ' 家企业'
                  : '其他',
              props.percent && r ? props.denominatorLabel + ' ' + fmt(r.denominator) + ' · ' + valuePercent(r) : '',
            ]
              .filter(Boolean)
              .join('\n')
          },
        },
        series: [
          {
            type: 'map',
            map: key,
            roam: 'move',
            scaleLimit: { min: 0.85, max: 4 },
            zoom: zoom.value,
            ...(props.province
              ? { aspectScale: 0.88, layoutCenter: ['50%', '51%'],
                  layoutSize: Math.min(root.value.clientWidth * 0.94, root.value.clientHeight * 1.06) }
              : { aspectScale: 1, preserveAspect: 'contain',
                  left: 12, right: 12, top: 10, bottom: root.value.clientWidth < 620 ? 58 : 10 }),
            selectedMode: 'single',
            itemStyle: props.province ? { borderColor: '#fff', borderWidth: 1 }
              : { borderColor: '#657988', borderWidth: 0.6 },
            data,
            labelLayout: { hideOverlap: true },
            label: {
              show: false,
              color: '#294e48',
              fontSize: 10,
              formatter: (p) => (p.name === '100000_JD' ? '' : short(names.get(p.name))),
            },
            emphasis: {
              label: { color: '#123c35' },
              itemStyle: { areaColor: '#f7bf62', borderColor: '#917847' },
            },
            select: {
              label: { show: true, color: '#201d27', backgroundColor: '#fff3db', padding: 3 },
              itemStyle: { areaColor: '#edaa69', borderColor: '#a84a24', borderWidth: 2 },
            },
          },
        ],
      },
      true,
    )
    chart.resize()
  } catch (e) {
    if (id === seq) {
      issue.value = e.message
      chart.clear()
    }
  }
}
function magnify(amount) {
  zoom.value = Math.min(4, Math.max(0.85, zoom.value + amount))
  chart.setOption({ series: [{ zoom: zoom.value }] })
}
watch(
  () => props.province,
  () => {
    zoom.value = 1
  },
)
watch(
  () => [props.rows, props.total, props.province, props.percent, props.selected, props.active, props.mode],
  () => nextTick(draw),
)
onMounted(() => {
  chart = ec.init(root.value)
  chart.on('georoam', () => { zoom.value = chart.getOption().series[0].zoom })
  chart.on('click', (p) => {
    if (props.province !== '710000' && /^\d{6}$/.test(p.name)) emit('region', p.name)
  })
  // 全屏或窄屏切换后，按新画布尺寸重新计算地图比例。
  resize = new ResizeObserver(() => {
    if (props.active && root.value.clientWidth && root.value.clientHeight &&
        (chart.getWidth() !== root.value.clientWidth || chart.getHeight() !== root.value.clientHeight)) {
      chart.resize()
      draw()
    }
  })
  resize.observe(root.value)
  draw()
})
onBeforeUnmount(() => {
  seq++
  resize.disconnect()
  chart.dispose()
})
</script>
<template>
  <div class="map-surface" :class="{ national: !province }">
    <div class="map-plot">
      <div class="map-chart" ref="root" role="img" aria-label="按行政区去重的岗位分布地图"></div>
      <SouthSeaInset v-if="!province && national" :geo="national" />
    </div>
    <div v-if="issue" class="map-msg">{{ issue }}</div>
    <div class="zoom">
      <button aria-label="重置地图视图" title="重置视图" @click="zoom = 1; draw()">↺</button>
      <button aria-label="放大地图" @click="magnify(0.25)">＋</button
      ><button aria-label="缩小地图" @click="magnify(-0.25)">−</button>
    </div>
    <div class="map-key">
      <span v-for="(l, i) in labels" :key="l"
        ><i :style="{ background: colors[i] }"></i>{{ l }}</span
      ><span><i style="background: #e5e8eb"></i>其他</span>
    </div>
    <div v-if="province === '710000'" class="geo-source">本快照的台湾省岗位仅有省级地点，图中显示全省合计。</div>
  </div>
</template>
