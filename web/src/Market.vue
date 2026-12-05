<script setup>
import ChoiceGroup from './ChoiceGroup.vue'
import { ref, computed, watch, defineAsyncComponent } from 'vue'
import RecruitMix from './RecruitMix.vue'
import DemandCharts from './DemandCharts.vue'
const EducationFlow = defineAsyncComponent(() => import('./EducationFlow.vue'))
const GeoMap = defineAsyncComponent(() => import('./GeoMap.vue'))
import Picker from './Picker.vue'
import {
  options,
  base,
  educationLabel,
  profile,
  profileSummary,
  regionNames,
  recruitColors,
  page,
  context,
  useQuery,
  fmt,
  pct,
  showJobs,
  carryFromMarket,
} from './state.js'
const mode = ref('demand'),
  skills = ref([]),
  all = ref('all'),
  percent = ref(false),
  province = ref(''),
  city = ref(''),
  compare = ref([]),
  rankCount = ref(7),
  dimension = ref('recruit_type')
const view = ref('map'),
  search = ref(''),
  workspace = ref(null)
const focus = computed(() => context.market)
watch(
  focus,
  (v) => {
    province.value = ''
    city.value = ''
    if (v) {
      mode.value = v.query.mode
      percent.value = false
    } else mode.value = 'demand'
  },
  { immediate: true, flush: 'sync' },
)
const input = computed(() =>
  page.value === 'market' && options.value
    ? {
        ...(focus.value?.query || {
          ...base('market'),
          mode: mode.value,
          ...(mode.value === 'match'
            ? { profile }
            : { skills: skills.value, skill_match: all.value }),
        }),
        level: province.value ? 'city' : 'province',
        area: province.value || focus.value?.query.area || null,
        compare_cities: city.value ? [city.value] : compare.value,
      }
    : null,
)
const { data, error, loading } = useQuery('/api/market', input)
const title = computed(
  () =>
    focus.value?.title ||
    (mode.value === 'match'
      ? profile.known === null
        ? '符合基本条件的岗位'
        : '符合已识别要求的岗位'
      : '招聘岗位分布'),
)
const ranks = computed(() =>
  [...(data.value?.city_ranking || [])].sort((a, b) =>
    percent.value
      ? b.jobs / b.denominator - a.jobs / a.denominator || b.jobs - a.jobs
      : b.jobs - a.jobs,
  ),
)
const selected = computed(() =>
  city.value ? ranks.value.find((r) => r.code === city.value) : null,
)
const target = computed(() => city.value ? selected.value?.query : data.value?.query)
const targetName = computed(
  () => selected.value?.name || regionNames.value[province.value] || '当前范围',
)
const shareLabel = computed(() => data.value?.share === 'local' ? '占当地全行业岗位'
  : data.value?.share === 'base' ? '占当地筛选范围' : province.value || input.value?.regions?.length || input.value?.area ? '占当前范围岗位' : '占全国岗位')
const denominatorLabel = computed(() => data.value?.share === 'local' ? '当地全行业岗位'
  : data.value?.share === 'base' ? '当地筛选范围岗位' : shareLabel.value.slice(1))
const cityMix = computed(() => selected.value ? { dimensions: data.value.city_mix.filter(r => r.code === city.value),
  total: { jobs: selected.value.jobs }, query: selected.value.query } : data.value)
const cityChoices = computed(() => [
  ...new Map(
    options.value.regions
      .filter((r) => r.city_code)
      .map((r) => [r.city_code, { v: r.city_code, t: r.city_name }]),
  ).values(),
])
const compareInput = computed(() =>
  input.value && (province.value || city.value) && compare.value.length
    ? { ...input.value, compare_cities: compare.value, area: focus.value?.query.area || null, level: 'province' }
    : null,
)
const { data: crossCity } = useQuery('/api/market', compareInput)
const comparison = computed(() => (compareInput.value ? crossCity.value : data.value))
const bars = computed(() =>
  (comparison.value?.city_context || []).map(({ code, cs, all_jobs }) => {
    const bins = {}
    for (const r of comparison.value?.city_mix || [])
      if (r.code === code) {
        const name =
          dimension.value === 'recruit_type' ? options.value.types[r.recruit_type] : educationLabel(r.degree)
        bins[name] = (bins[name] || 0) + r.jobs
      }
    return { code, cs, all_jobs, bins, total: Object.values(bins).reduce((s, n) => s + n, 0) }
  }),
)
const matching = computed(() => ranks.value.filter((r) => r.name.includes(search.value.trim())))
const geography = computed(
  () =>
    regionNames.value[province.value] ||
    (input.value?.regions || []).map((c) => regionNames.value[c]).join('、') ||
    '全国',
)
const regionOrder = computed(() =>
  [...(data.value?.regions || [])].sort((a, b) =>
    percent.value ? b.jobs / b.denominator - a.jobs / a.denominator : b.jobs - a.jobs,
  ),
)
const value = (r) => (percent.value ? pct(r.jobs, r.denominator) : fmt(r.jobs))
function selectCity(code) {
  const parent = options.value.regions.find((r) => r.city_code === code)?.province_code
  province.value = parent || province.value
  city.value = code
  view.value = 'map'
}
function showNation() {
  province.value = ''
  city.value = ''
}
const cityHasProvince = computed(() => city.value && city.value !== province.value)
const parentName = computed(() => cityHasProvince.value ? regionNames.value[province.value] : '全国')
function backRegion() {
  if (cityHasProvince.value) city.value = ''
  else showNation()
}
function fullscreen() {
  if (document.fullscreenElement) document.exitFullscreen()
  else workspace.value?.requestFullscreen()
}
const binLabels = computed(() =>
  [...new Set(bars.value.flatMap((b) => Object.keys(b.bins)))].sort(),
)
function binColor(k) {
  if (dimension.value === 'recruit_type') return recruitColors[k]
  return ['#284c83', '#d67445', '#76a8bc', '#8c80aa', '#a6b5c4', '#c3b18f', '#699384', '#a35f7b'][
    binLabels.value.indexOf(k) % 8
  ]
}
function selectMode(v) {
  context.market = null
  mode.value = v
  city.value = ''
  if (v !== 'demand') percent.value = false
}
function selectRegion(code) {
  if (!province.value) {
    province.value = code
    city.value = ''
  } else city.value = code
}
function toPage(p) {
  const q = focus.value?.query || base('market')
  const regions =
    city.value || province.value
      ? [city.value || province.value]
      : compare.value.length
        ? [...compare.value]
        : q.regions
  if (p === 'ai')
    context.aiSkills = { skills: q.skills || skills.value, skill_match: q.skill_match || all.value }
  carryFromMarket(p, { regions, scope: q.scope, types: q.types, directions: q.directions })
}
function reset() {
  context.market = null
  mode.value = 'demand'
  province.value = ''
  city.value = ''
}
</script>
<template>
  <section class="market-page">
    <header class="atlas-title">
      <div>
        <p class="dateline">招聘研究 / {{ options.date }}</p>
        <h1>中国招聘需求地图</h1>
      </div>
      <div class="headline-number">
        <span
          >{{ geography }} ·
          {{
            mode === 'demand' ? '招聘岗位' : mode === 'gain' ? '补学后新增岗位' : '匹配岗位'
          }}</span
        >
        <strong>{{ data ? fmt(data.total.jobs) : '…' }}</strong><small v-if="data"
          >{{ fmt(data.total.companies) }} 家企业 ·
          {{ fmt(ranks.filter((r) => r.jobs).length) }} 座城市</small
        >
      </div>
    </header>
    <slot :drill-label="regionNames[city || province]" :reset-region="showNation" />
    <div class="market-navigation">
      <div class="section-tabs">
        <button :class="{ on: mode === 'demand' }" @click="selectMode('demand')">招聘需求</button
        ><button :class="{ on: mode === 'match' }" @click="selectMode('match')">个人匹配</button
        ><b v-if="mode === 'gain'">补学新增</b>
      </div>
      <Picker
        v-if="mode === 'demand' && !focus"
        label="企业要求技能"
        empty="不限"
        v-model="skills"
        :items="options.skills"
      />
      <ChoiceGroup v-if="skills.length > 1 && !focus" v-model="all" hide-label label="技能关系"
        :items="[['all','同时要求'],['any','任一要求']]" />
      <span v-if="mode === 'match'" class="match-summary">{{ profileSummary(focus?.query.profile || profile) || '尚未限定个人条件' }}</span>
      <a v-if="mode === 'match'" class="link end" href="#personal" @click="context.profileOpen = true">在技能补足页调整条件 ↗</a>
      <a v-else class="link end" href="#personal">比较补学方案 ↗</a>
    </div>
    <button v-if="focus" class="chip" @click="reset">{{ focus.title }} ×</button>
    <p v-if="error" class="notice">{{ error }}</p>
    <div class="explorer" ref="workspace">
      <section class="map-frame">
        <header class="chart-head">
          <div class="crumb" role="navigation" aria-label="地图层级">
            <button v-if="province" type="button" class="map-back"
              :aria-label="'返回' + parentName"
              @click="backRegion"><span aria-hidden="true">←</span> 返回{{ parentName }}</button>
            <button v-if="cityHasProvince" type="button" class="national-link" @click="showNation">全国</button>
            <span v-if="cityHasProvince">› {{ regionNames[province] }} ›</span>
            <span aria-current="location">{{ regionNames[city || province] || '全国' }}</span>
          </div>
          <div class="chart-title">
            <h2>{{ title }}</h2>
            <button @click="fullscreen" class="full-btn" aria-label="切换全屏">⛶ 全屏</button>
          </div>
          <div class="chart-controls">
            <div class="view-tabs">
              <button
                v-for="[v, label] in [
                  ['map', '地图'],
                  ['flow', '学历流向'],
                  ['table', '数据表'],
                ]"
                :aria-pressed="view === v"
                @click="view = v"
              >
                {{ label }}
              </button>
            </div>
            <ChoiceGroup v-if="view !== 'flow'" v-model="percent" hide-label label="地图指标"
              :items="[[false,'岗位数量'],[true,shareLabel]]" />
          </div>
        </header>
        <div v-if="view === 'map'" class="map-wrap" :inert="loading" :aria-busy="loading">
          <GeoMap
            :rows="data?.regions"
            :total="data?.total"
            :denominator-label="denominatorLabel" :province="province"
            :percent="percent"
            :selected="city"
            :mode="mode"
            :active="page === 'market'"
            @region="selectRegion"
          /><span v-if="loading" class="map-busy">查询中…</span>
        </div>
        <div v-else-if="view === 'flow'">
          <EducationFlow v-if="data?.total.jobs" :area="geography" :dimensions="data.dimensions" />
          <p v-else class="empty">{{ loading ? '正在查询岗位…' : '当前范围暂无岗位' }}</p>
        </div>
        <div v-else class="region-table" :inert="loading" :aria-busy="loading">
          <table>
            <thead>
              <tr>
                <th>地区</th>
                <th>岗位</th>
                <th>企业</th>
                <th>{{ denominatorLabel }}</th>
                <th>占比</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in regionOrder">
                <td>
                  <button class="link" @click="showJobs(r.query, r.name + '岗位')">
                    {{ r.name }}
                  </button>
                </td>
                <td>{{ fmt(r.jobs) }}</td>
                <td>{{ fmt(r.companies) }}</td>
                <td>{{ fmt(r.denominator) }}</td>
                <td>{{ pct(r.jobs, r.denominator) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="map-caption">
          <span v-if="data && view !== 'flow'"
            >{{ fmt(data.unmapped) }} 个岗位缺少当前层级的可用地点。多城岗位在各城分别计数。</span
          ><button v-if="target" :disabled="loading" class="link" @click="showJobs(target, targetName + '岗位')">
            查看岗位 →
          </button>
        </div>
      </section>
      <aside class="city-index" :inert="loading" :aria-busy="loading">
        <header>
          <span class="dateline">城市索引</span>
          <h2>城市岗位排名</h2>
        </header>
        <input
          type="search"
          aria-label="搜索榜单城市"
          v-model="search"
          placeholder="搜索当前范围的城市"
        />
        <div class="index-list">
          <button
            v-for="(r, i) in matching.slice(0, search ? 1000 : rankCount)"
            :key="r.code"
            :class="{ selected: city === r.code }"
            @click="selectCity(r.code)"
          >
            <em>{{ String(ranks.indexOf(r) + 1).padStart(2, '0') }}</em
            ><span>{{ r.name }}</span
            ><i
              ><b
                :style="{
                  width:
                    100 *
                      (percent
                        ? r.jobs / r.denominator / (ranks[0].jobs / ranks[0].denominator || 1)
                        : r.jobs / (ranks[0].jobs || 1)) +
                    '%',
                }"
              ></b></i
            ><strong>{{ value(r) }}</strong>
          </button>
        </div>
        <button
          class="link"
          v-if="!search && ranks.length > 7"
          @click="rankCount = rankCount === 7 ? 1000 : 7"
        >
          {{ rankCount === 7 ? '查看全部 ' + ranks.length + ' 座城市' : '收起榜单' }}
        </button>
        <p v-if="data && !matching.length">没有符合条件的城市。</p>
        <div v-if="selected" class="city-focus">
          <h3>{{ selected.name }}</h3>
          <p>{{ fmt(selected.jobs) }} 个岗位 · {{ fmt(selected.companies) }} 家企业</p>
          <button class="link" @click="showJobs(selected.query, selected.name + '岗位')">
            打开岗位名单 →</button
          ><button
            v-if="!compare.includes(city) && compare.length < 2"
            class="link"
            @click="compare = [...compare, city]"
          >
            加入对比 ＋
          </button>
        </div>
        <div v-if="data" class="index-mix"><RecruitMix :data="cityMix" :area="selected?.name || geography" /></div>
      </aside>
    </div>
    <section v-if="data" class="analysis-section" :inert="loading" :aria-busy="loading">
      <div class="section-line">
        <h2>{{ geography }}的岗位需求结构</h2>
        <span>{{ fmt(data.total.jobs) }} 个岗位</span>
      </div>
      <DemandCharts :data="data" />
    </section>
    <section class="comparison-section">
      <div class="section-line">
        <h2>比较城市</h2>
        <Picker label="对比城市" empty="选择城市" v-model="compare" :items="cityChoices" :max="2" />
      </div>
      <template v-if="bars.length">
        <ChoiceGroup v-model="dimension" hide-label label="构成维度"
          :items="[['recruit_type','招聘类型构成'],['degree','学历构成']]" />
        <div class="compare-bars">
          <div v-for="b in bars">
            <h3>{{ regionNames[b.code] }} · {{ fmt(b.total) }} 岗</h3>
            <div class="stack">
              <i
                v-for="(n, k) in b.bins"
                :style="{ width: (100 * n) / (b.total || 1) + '%', background: binColor(k) }"
              ></i>
            </div>
            <div v-if="b.total" class="stack-legend">
              <small v-for="(n, k) in b.bins" :key="k">
                <i :style="{ background: binColor(k) }"></i>{{ k }} {{ pct(n, b.total) }}
              </small>
            </div>
            <small v-else>当前范围无样本</small>
            <p class="city-share">
              计算机岗位占当地同招聘类型的 {{ pct(b.cs, b.all_jobs) }}（{{ fmt(b.cs) }} /
              {{ fmt(b.all_jobs) }}）
            </p>
          </div>
        </div></template
      >
      <div class="actions">
        <button class="link" @click="toPage('ai')">{{ city || province || input?.regions?.length || compare.length ? '查看当地 AI需求专题' : '按当前筛选查看 AI需求专题' }} ↗</button
        ><button class="link" @click="toPage('personal')">用我的条件找岗位 ↗</button>
      </div>
    </section>
  </section>
</template>
