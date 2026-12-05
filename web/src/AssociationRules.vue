<script setup>
import { computed, nextTick, onMounted, ref, defineAsyncComponent } from 'vue'
import { api, fmt, options, showJobs } from './state.js'
import AssociationGraph from './AssociationGraph.vue'
const SkillScatter = defineAsyncComponent(() => import('./SkillScatter.vue'))

const report = ref(null), error = ref(''), selected = ref(null), size = ref(0), detail = ref(null)
const pairs = computed(() => report.value?.groups.filter(g => g.skills.length === 2) || [])
const larger = computed(() => report.value?.groups.filter(g => g.skills.length > 2) || [])
const view = ref('network'), focus = ref(''), search = ref(''), order = ref('lift'), descending = ref(true)
const pairKey = skills => [...skills].sort().join('|')
const metrics = computed(() => {
  const map = new Map()
  for (const r of report.value?.rules || []) {
    const key = pairKey([r.first,r.second])
    if (!map.has(key)) map.set(key, {support:r.support, lift:r.lift, confidence:0, rules:[]})
    const m = map.get(key)
    m.confidence = Math.max(m.confidence,r.confidence)
    m.rules.push(r)
  }
  return map
})
const clouds = computed(() => pairs.value.filter(g => metrics.value.has(pairKey(g.skills))).map(g=>({...g,...metrics.value.get(pairKey(g.skills)),group:g})))
const metric = (g,k) => k==='support' ? g.jobs / report.value.transactions : g[k] ?? metrics.value.get(pairKey(g.skills))?.[k]
const shown = computed(() => {
  const groups = size.value === 2 ? pairs.value : size.value === 3 ? larger.value : report.value?.groups || []
  return groups.filter(g => (!focus.value || g.skills.includes(focus.value)) && g.skills.some(s => s.toLowerCase().includes(search.value.trim().toLowerCase())))
    .sort((a,b) => {
      const av=metric(a,order.value), bv=metric(b,order.value)
      if (av == null || bv == null) return (av == null) - (bv == null)
      return (descending.value ? bv-av : av-bv) || b.jobs-a.jobs || name(a).localeCompare(name(b))
    })
})
function sortBy(k) {
  descending.value = order.value === k ? !descending.value : true
  order.value=k
}
function focusSkill(skill) {
  focus.value = focus.value === skill ? '' : skill
  search.value = ''; size.value = 0
}
const choices = computed(() => [[0, '全部组合', report.value.groups.length], [2, '两项', pairs.value.length],
  ...(larger.value.length ? [[3, '三项及以上', larger.value.length]] : [])])
const percent = value => (value * 100).toFixed(2) + '%'
const name = group => group.skills.join(' + ')
const support = group => percent(group.jobs / report.value.transactions)
const directions = computed(() => {
  const g = selected.value
  return g?.skills.length === 2 ? report.value.rules.filter(r => g.skills.includes(r.first) && g.skills.includes(r.second)) : []
})
const subsets = computed(() => pairs.value.filter(p => p.skills.every(s => selected.value?.skills.includes(s))))

async function load() {
  error.value = ''
  try {
    report.value = await api('/api/skill-associations?version=' + encodeURIComponent(options.value.version))
    selected.value = shown.value[0]
  } catch (e) { error.value = e.message }
}
onMounted(load)
function select(group, reveal = false) {
  selected.value = group
  if (focus.value && !group.skills.includes(focus.value)) focus.value = ''
  if (reveal) nextTick(() => detail.value?.scrollIntoView({ block: 'nearest' }))
}
function changeSize(value) {
  size.value = value
  if (shown.value.length && !shown.value.includes(selected.value)) selected.value = shown.value[0]
}
function openJobs() {
  // 岗位名单与挖掘作业使用同一快照、招聘类型和独立必需技能。
  showJobs({ version: report.value.version, scope: 'cs', types: report.value.types, skills: selected.value.skills,
    skill_match: 'resolved_all', mode: 'demand' }, name(selected.value) + ' · 同时要求的岗位')
}
</script>

<template>
  <section class="association-page">
    <header class="assoc-title">
      <div><p class="dateline">FP-Growth 挖掘</p><h1>企业技能共现分析</h1>
      </div>
      <dl v-if="report" class="assoc-metrics">
        <div><dt>纳入分析的岗位</dt><dd>{{ fmt(report.transactions) }}</dd></div>
        <div><dt>频繁技能组合</dt><dd>{{ fmt(report.groups.length) }}</dd></div>
      </dl>
    </header>
    <p v-if="error" class="notice">{{ error }} <button class="link" @click="load">重试</button></p>
    <p v-else-if="!report" class="empty">正在读取技能组合…</p>
    <template v-else-if="selected">
      <div class="assoc-workbench">
        <section class="panel assoc-graph">
          <div class="assoc-card-head"><h2>{{ view === 'network' ? '技能共现关系图' : '关联规则分布' }}</h2>
            <div class="view-tabs"><button :aria-pressed="view==='network'" @click="view='network'">关系网络</button><button :aria-pressed="view==='rules'" @click="view='rules'">规则分布</button></div>
          </div>
          <AssociationGraph v-if="view==='network'" :pairs="pairs" :selected="selected.skills" :focus="focus" @focus="focusSkill" @choose="select" />
          <SkillScatter v-else :items="clouds" :selected="selected.skills" rules @choose="select($event.group)" />
          <div class="assoc-graph-foot"><span>{{ view==='network' ? '线宽 · 共现岗位数' : '每点一个技能对，点越大，最高单向置信度越高' }}</span>
            <button v-if="larger.length" class="link" @click="size = 3; select(larger[0], true)">
              查看多项组合（{{ larger.length }}） →
            </button>
          </div>
        </section>
        <article ref="detail" class="assoc-detail" aria-live="polite">
          <div class="overline">选中组合</div>
          <h2>{{ name(selected) }}</h2>
          <div class="assoc-count"><strong>{{ fmt(selected.jobs) }}</strong> 个岗位同时要求</div>
          <p class="assoc-support">来自 <b>{{ fmt(selected.companies) }}</b> 家企业，占样本的 <b>{{ support(selected) }}</b></p>
          <div v-if="directions.length" class="assoc-rates">
            <h3>双向置信度</h3>
            <div v-for="r in directions" :key="r.first" class="assoc-rate">
              <div>要求 <b>{{ r.first }}</b> 时也要求 <b>{{ r.second }}</b><strong>{{ percent(r.confidence) }}</strong></div>
              <div class="assoc-track"><i :style="{ width: percent(r.confidence) }"></i></div>
              <small>{{ fmt(r.jobs) }} / {{ fmt(r.base_jobs) }} 个要求 {{ r.first }} 的岗位</small>
            </div>
            <p class="lift"><b>提升度 {{ directions[0].lift.toFixed(2) }}</b> · 两项共同出现的频率是独立假设下的 {{ directions[0].lift.toFixed(2) }} 倍。</p>
          </div>
          <div v-else class="assoc-rates">
            <h3>技能对与完整组合</h3>
            <div v-for="pair in subsets" :key="name(pair)" class="assoc-rate">
              <div>{{ name(pair) }}<strong>{{ pair.jobs }} 岗</strong></div>
              <div class="assoc-track"><i :style="{ width: percent(selected.jobs / pair.jobs) }"></i></div>
              <small>其中 {{ percent(selected.jobs / pair.jobs) }} 同时要求完整组合</small>
            </div>
          </div>
          <button class="primary assoc-jobs" @click="openJobs">查看 {{ fmt(selected.jobs) }} 个岗位 →</button>
        </article>
      </div>
      <section class="panel assoc-list">
        <div class="assoc-card-head"><h2>频繁技能组合</h2>
          <div class="assoc-switch" role="group" aria-label="组合项数">
            <button v-for="[value, label, count] in choices" :key="value"
              :aria-pressed="size === value" @click="changeSize(value)">{{ label }} <b>{{ count }}</b></button>
          </div>
        </div>
        <div class="assoc-tools"><input type="search" v-model="search" aria-label="搜索组合中的技能" placeholder="搜索技能，如 Docker" />
          <button v-if="focus" class="chip" @click="focus=''">{{ focus }} ×</button></div>
        <div class="table-scroll"><table><thead><tr><th scope="col">技能组合</th>
          <th v-for="[k,title] in [['jobs','共现岗位'],['companies','企业数'],['support','支持度'],['lift','提升度'],['confidence','最高置信度']]" :key="k" scope="col" :aria-sort="order===k ? (descending?'descending':'ascending') : 'none'">
            <button @click="sortBy(k)">{{ title }} {{ order===k ? (descending?'↓':'↑') : '↕' }}</button></th></tr></thead>
          <tbody><tr v-for="g in shown" :key="name(g)" :class="{ chosen: selected === g }">
            <th scope="row"><button :aria-pressed="selected === g" @click="select(g, true)">{{ name(g) }} <span>↗</span></button></th>
            <td>{{ fmt(g.jobs) }}</td><td>{{ fmt(g.companies) }}</td><td>{{ support(g) }}</td><td>{{ metric(g,'lift')?.toFixed(2) ?? '—' }}</td><td>{{ metric(g,'confidence') == null ? '—' : percent(metric(g,'confidence')) }}</td>
          </tr></tbody>
        </table></div>
        <p v-if="!shown.length" class="empty">没有符合条件的组合。</p>
      </section>
    </template>
    <p v-else class="empty">此快照没有达到展示门槛的技能组合。</p>
  </section>
</template>

<style scoped>
.assoc-title, .assoc-card-head, .assoc-graph-foot, .assoc-metrics { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.assoc-title { padding: 4px 0 23px; }
.assoc-card-head p, .assoc-graph-foot { color: var(--dim); }
.assoc-metrics { margin: 0; gap: 30px; }
.assoc-metrics div { padding-left: 16px; border-left: 2px solid #bdccd3; }
.assoc-metrics dt { color: var(--dim); font-size: 13px; }
.assoc-metrics dd { margin: 2px 0 0; font: 700 clamp(28px,3vw,43px)/1.1 Georgia,serif; color: var(--blue); }
.assoc-workbench { display: grid; grid-template-columns: minmax(0,1.6fr) minmax(330px,1fr); gap: 18px; align-items: stretch; }
.assoc-graph { display: flex; flex-direction: column; min-width: 0; }
.assoc-card-head { padding: 18px 22px 12px; align-items: flex-start; flex-wrap: wrap; }
.assoc-card-head p, .assoc-graph-foot, .lift { font-size: 13px; }
.assoc-card-head p { margin-top: 3px; }
.line-key { display: inline-flex; gap: 7px; align-items: center; color: #825035; font-size: 12px; white-space: nowrap; }
.line-key i { width: 25px; height: 4px; border-radius: 2px; background: #b75c34; }
.association-network { flex: 1 0 auto; min-height: 295px; margin: 0 12px; }
.assoc-graph-foot { padding: 10px 20px; border-top: 1px solid var(--line); flex-wrap: wrap; }
.assoc-detail { padding: 18px 22px; background: #eef3f5; border-top: 3px solid var(--blue); scroll-margin: 12px; }
.assoc-detail h2 { margin-top: 4px; overflow-wrap: anywhere; }
.assoc-count { margin-top: 10px; }
.assoc-count strong { font: 700 40px/1.1 Georgia,serif; color: var(--blue); margin-right: 5px; }
.assoc-support { font-size: 14px; margin-top: 3px; }
.assoc-rates { margin: 14px 0; border-top: 1px solid #c0d0d8; padding-top: 10px; }
.assoc-rates h3 { font-size: 15px; }
.assoc-rate { margin-top: 9px; }
.assoc-rate > div:first-child { display: block; font-size: 13px; }
.assoc-rate strong { float: right; margin-left: 6px; }
.assoc-track { margin: 4px 0 1px; height: 6px; background: #d4dfe4; border-radius: 4px; overflow: hidden; }
.assoc-track i { display: block; height: 100%; background: #426d8d; }
.assoc-rate small { font-size: 12px; }
.lift { margin-top: 10px; color: var(--dim); }
.assoc-jobs { padding: 7px 12px; }
.assoc-list { margin-top: 20px; }
.assoc-switch { display: inline-flex; padding: 3px; background: #eef2f4; border-radius: 4px; }
.assoc-switch button { border-radius: 3px; padding: 4px 9px; font-size: 13px; }
.assoc-switch [aria-pressed=true] { background: var(--blue); color: white; }
.assoc-switch b { font-weight: 500; margin-left: 2px; }
.assoc-list table { width: 100%; border-collapse: collapse; }
.assoc-list table :is(th,td) { padding: 8px 22px; text-align: right; }
.assoc-list table th:first-child { text-align: left; }
.assoc-list tbody th button { color: var(--blue); font-weight: 600; }
.assoc-list tbody th span { margin-left: 4px; color: #638099; }
.assoc-list tbody .chosen { background: #edf2f5; box-shadow: inset 3px 0 var(--accent); }
@media (max-width: 850px) {
  .assoc-workbench { grid-template-columns: minmax(0,1fr); }
  .association-network { height: 320px; }
}
@media (max-width: 600px) {
  .assoc-title { align-items: flex-start; flex-direction: column; padding-bottom: 15px; }
  .assoc-metrics { gap: 25px; }
  .assoc-card-head, .assoc-detail, .assoc-graph-foot { padding: 12px; }
  .assoc-card-head { gap: 6px; }
  .association-network { height: 284px; min-height: 0; margin: 0; }
  .assoc-workbench { gap: 12px; }
  .assoc-list table :is(th,td) { padding: 8px 5px; font-size: 12px; }
  .assoc-list table :is(th,td):first-child { padding-left: 10px; }
  .assoc-list td, .assoc-list thead th { white-space: nowrap; }
}
</style>
