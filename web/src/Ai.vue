<script setup>
import Picker from './Picker.vue'
import ChoiceGroup from './ChoiceGroup.vue'
import { ref, computed, watch } from 'vue'
import {
  options,
  filters,
  base,
  page,
  context,
  fmt,
  pct,
  useQuery,
  showJobs,
  showJob,
  onMap,
  go,
} from './state.js'
const level = ref('明确要求'),
  tool = ref(''),
  selected = ref(null),
  ePage = ref(1)
const levels = ['明确要求', '优先或加分', '职责中使用', '其他']
const input = computed(() =>
  page.value === 'ai' && options.value
    ? {
        ...base('ai'),
        ...context.aiSkills,
        ai_level: level.value,
        tool: tool.value || null,
        size: 4,
      }
    : null,
)
const { data, error, loading } = useQuery('/api/ai', input)
const cell = computed(() =>
  data.value?.cells.find(
    (c) =>
      selected.value &&
      c.direction === selected.value.direction &&
      c.recruit_type === selected.value.recruit_type,
  ),
)
const detailQ = computed(() =>
  page.value === 'ai' && data.value && (cell.value || ePage.value > 1)
    ? { ...(cell.value?.query || data.value.query), size: 4, page: ePage.value }
    : null,
)
const { data: subset, error: subError } = useQuery('/api/ai', detailQ)
const detail = computed(() => (detailQ.value ? subset.value : data.value))
const directions = computed(() => [...new Set(data.value?.cells.map((x) => x.direction) || [])])
const types = computed(() =>
  filters.types.length ? filters.types : Object.keys(options.value.types),
)
const denominator = (c) => (level.value === '其他' ? c.base : c.with_text)
const color = (c) =>
  !denominator(c)
    ? '#e7e9eb'
    : c.jobs === 0
      ? '#f7f3e9'
      : c.jobs / denominator(c) > 0.05
        ? '#94b7d4'
        : c.jobs / denominator(c) > 0.015
          ? '#b7ccdf'
          : '#dce7f0'
function choose(c) {
  selected.value = c ? { direction: c.direction, recruit_type: c.recruit_type } : null
  ePage.value = 1
}
function find(d, t) {
  return data.value.cells.find((c) => c.direction === d && c.recruit_type === t)
}
function trial(e) {
  const q = detail.value.query
  filters.directions = q.directions
  filters.types = q.types
  filters.scope = q.scope
  context.personalSkill =
    ['举例', '通用能力'].includes(e.role) || !options.value.skills.includes(e.tool)
      ? 'AI编程助手'
      : e.tool
  go('personal')
}
watch(
  () => JSON.stringify([filters, level.value]),
  () => {
    ePage.value = 1
    selected.value = null
  },
)
watch(tool, () => {
  ePage.value = 1
})
</script>
<template>
  <section class="ai-page">
    <header class="report-title">
      <div>
        <p class="dateline">专题研究 / {{ options.date }}</p>
        <h1>招聘市场中的 AI 技能需求</h1>
      </div>
      <div class="report-stat" v-if="data">
        <strong>{{ pct(data.total.jobs, denominator(data.total)) }}</strong>
        <p>
          {{ level }} · {{ fmt(data.total.jobs) }} / {{ fmt(denominator(data.total)) }} 个{{
            level === '其他' ? '可见' : '有正文'
          }}岗位
        </p>
      </div>
    </header>
    <slot />
    <div class="modebar">
      <ChoiceGroup v-model="level" label="原文分类" :items="levels.map(l => [l, l])" />
      <Picker v-model="tool" single label="AI 工具" empty="全部工具" :items="options.tools" />
      <button
        v-if="context.aiSkills?.skills?.length"
        class="chip"
        @click="context.aiSkills = null"
      >
        {{ context.aiSkills.skills.join('、') }} ×
      </button>
    </div>
    <div v-if="error || subError" class="notice">{{ error || subError }}</div>
    <div class="ai-layout">
      <div class="panel ai-grid">
        <div class="panel-head">
          <div>
            <div class="overline">
              {{ filters.regions.length ? '所选地区' : '全国' }} · {{ level }}
            </div>
            <h2>{{ filters.regions.length ? '招聘类型分布' : '方向与招聘类型' }}</h2>
          </div>
          <span class="unit">{{ level === '其他' ? '其他 / 可见岗位' : '命中 / 有正文' }}</span>
        </div>
        <div
          v-if="data"
          class="matrix"
          :style="{
            gridTemplateColumns: 'minmax(64px,.7fr) repeat(' + types.length + ',minmax(76px,1fr))',
          }"
        >
          <b>方向</b><b v-for="t in types">{{ options.types[t] }}</b>
          <template v-for="d in directions" :key="d || 'city'"
            ><strong>{{ d || '全部所选方向' }}</strong
            ><button
              v-for="t in types"
              :style="{ background: color(find(d, t)) }"
              :class="{ chosen: cell?.direction === d && cell?.recruit_type === t }"
              @click="choose(find(d, t))"
              :aria-label="(d || '所选地区') + options.types[t]"
            >
              <b>{{ pct(find(d, t).jobs, denominator(find(d, t))) }}</b
              ><small>{{ fmt(find(d, t).jobs) }} / {{ fmt(denominator(find(d, t))) }}</small>
            </button></template
          >
        </div>
        <p v-else class="empty">{{ loading ? '正在查询分布…' : '暂无数据' }}</p>
        <div class="card-foot">
          <span>每格按岗位去重，多方向岗位可出现在多行。灰色表示分母为零。</span>
        </div>
      </div>
      <section class="panel evidence">
        <div class="panel-head">
          <div>
            <div class="overline">
              {{
                cell
                  ? (cell.direction || '所选地区') + ' · ' + options.types[cell.recruit_type]
                  : '当前筛选范围'
              }}
            </div>
            <h2>企业招聘原文</h2>
          </div>
          <button
            v-if="cell"
            class="link"
            @click="choose(null)"
          >
            全部范围
          </button>
        </div>
        <div v-if="detail" class="inner">
          <div class="e-summary">
            <b>{{ fmt(detail.total.jobs) }} 岗 · {{ fmt(detail.total.companies) }} 家企业</b
            ><small>本组共 {{ fmt(denominator(detail.total)) }} 个{{ level === '其他' ? '可见' : '有正文' }}岗位</small>

          </div>
          <div class="actions">
            <button class="link" @click="showJobs(detail.query, level + ' · 岗位名单')">
              查看岗位 →</button
            ><button
              class="link"
              @click="onMap(detail.query, level + (tool ? ' · ' + tool : '') + ' · 岗位分布')"
            >
              在地图查看 ↗
            </button>
          </div>
          <article
            v-for="e in detail.evidence"
            :key="[e.id, e.start, e.tool].join('-')"
            class="quote"
          >
            <div class="quote-meta">{{ e.company_name }} · {{ e.role }} · {{ e.tool }}</div>
            <blockquote>{{ e.quote }}</blockquote>
            <div class="actions">
              <button class="link" @click="showJob(e.id)">{{ e.title || '岗位详情' }} ↗</button
              ><button
                v-if="level === '明确要求' && e.role !== '备选'"
                class="link"
                @click="trial(e)"
              >
                试学这项技能
              </button>
            </div>
          </article>
          <details v-if="detail.tools.length" class="tool-info">
            <summary>查看工具与提及方式</summary>
            <div v-if="detail.tools.length" class="tool-bars">
              <button v-for="x in detail.tools.slice(0, 6)" @click="tool = x.tool">
                <span
                  >{{ x.tool }} <small>{{ x.role }}</small></span
                ><b>{{ x.jobs }} 岗</b>
              </button>
            </div>
          </details>
          <p v-if="!detail.evidence.length" class="empty">
            {{ detail.total.jobs ? '当前分类暂无可展示的招聘原句。' : '当前筛选没有命中岗位。' }}
          </p>
          <div v-if="detail.evidence.length === 4 || ePage > 1" class="pager">
            <button :disabled="ePage <= 1" @click="ePage--">上一页</button
            ><span>原句 · 第 {{ ePage }} 页</span
            ><button :disabled="detail.evidence.length < 4" @click="ePage++">下一页</button>
          </div>
        </div>
        <p v-else class="empty">正在读取原句…</p>
      </section>
    </div>
  </section>
</template>
