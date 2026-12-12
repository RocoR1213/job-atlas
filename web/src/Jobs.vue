<script setup>
import QuoteText from './QuoteText.vue'
import ChoiceGroup from './ChoiceGroup.vue'
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { drawer, options, api, useQuery, fmt } from './state.js'
const number = ref(1),
  id = ref(drawer.value.id || ''),
  detail = ref(null),
  err = ref(''),
  box = ref(null)
const input = computed(() =>
  drawer.value?.query && !id.value ? { ...drawer.value.query, page: number.value, size: 12 } : null,
)
const { data, error, loading } = useQuery('/api/jobs', input)
// 切换岗位或页码后从抽屉顶部阅读。
watch([id, number], () => { if (box.value) box.value.scrollTop = 0 }, { flush: 'post' })
function close() {
  drawer.value = null
}
function back() {
  if (drawer.value.query) id.value = ''
  else close()
}
const hasBody = computed(() => detail.value?.job.description || detail.value?.job.requirements)
const kind = ref('全部')
// 模型补回岗可从同一证据列表回到其角色标题或工作原句。
const evidence = computed(() => {
  const job = detail.value?.job
  if (!job) return []
  return job.pool_evidence
    ? [{ ...job.pool_evidence, kind: '入池依据', relation: '模型识别' }, ...job.evidence]
    : job.evidence
})
const kinds = computed(() => [...new Set(evidence.value.map(e => e.kind))])
const visible = computed(() =>
  evidence.value.filter(e => kind.value === '全部' || e.kind === kind.value),
)
watch(
  id,
  async (val, _, cleanup) => {
    detail.value = null
    err.value = ''
    kind.value = '全部'
    if (!val) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    try {
      detail.value = await api(
        '/api/jobs/' +
          encodeURIComponent(val) +
          '?version=' +
          encodeURIComponent(drawer.value.query?.version || options.value.version),
        null,
        controller.signal,
      )
    } catch (e) {
      if (!controller.signal.aborted) err.value = e.message
    }
  },
  { immediate: true },
)
function key(e) {
  if (e.key === 'Escape') close()
}
function plain(s) {
  return (s || '').replace(/<br\s*\/?\s*>|<\/p>/gi, '\n').replace(/<[^>]*>/g, '')
}
onMounted(() => {
  box.value.focus()
  document.addEventListener('keydown', key)
  document.body.classList.add('locked')
})
onUnmounted(() => {
  document.removeEventListener('keydown', key)
  document.body.classList.remove('locked')
})
</script>
<template>
  <div class="overlay slide" @click.self="close">
    <aside class="drawer" tabindex="-1" role="dialog" aria-label="岗位查询" ref="box">
      <div class="heading">
        <div>
          <div class="overline">{{ id ? '岗位详情' : '岗位名单' }}</div>
          <h2>{{ id ? detail?.job.title || '读取岗位…' : drawer.title }}</h2>
        </div>
        <button class="close" aria-label="关闭岗位窗口" @click="close">×</button>
      </div>
      <p v-if="error || err" class="notice">{{ error || err }}</p>
      <div v-if="!id">
        <div v-if="data" :inert="loading" :aria-busy="loading">
          <p class="summary">
            共 <b>{{ fmt(data.total) }}</b> 个岗位
          </p>
          <div class="job-list">
            <button v-for="j in data.items" @click="id = j.id">
              <strong>{{ j.title || '未注明岗位名' }}</strong
              ><span
                >{{ j.company_name }} · {{ options.types[j.recruit_type] }} ·
                {{ j.cities.join('、') || '地点未注明' }} · {{ j.directions.join(' / ') || '方向未定' }}<small v-if="j.origin === '模型识别'" class="origin-tag">模型识别</small></span
              >
            </button>
          </div>
          <p v-if="!data.total" class="empty">当前分组没有岗位。</p>
          <div class="pager">
            <button :disabled="number === 1" @click="number--">上一页</button
            ><span>{{ number }} / {{ Math.max(1, Math.ceil(data.total / 12)) }}</span
            ><button :disabled="number * 12 >= data.total" @click="number++">下一页</button>
          </div>
        </div>
        <p v-else class="empty">正在读取名单…</p>
      </div>
      <div v-else-if="detail">
        <p class="summary">
          {{ detail.job.company_name }} · {{ options.types[detail.job.recruit_type] }} ·
          {{
            detail.locations
              .map((x) => x.raw_place)
              .filter((v, i, a) => v && a.indexOf(v) === i)
              .join('、') || '地点未注明'
          }}
        </p>
        <div class="facts">
          <div><small>岗位方向</small>{{ detail.job.directions.join('、') || '未注明' }}</div>
          <div>
            <small>学历</small>{{ ['冲突','待核实','未注明'].includes(detail.job.degree_status) ? '其他' : detail.job.degree_status }}
            {{ detail.job.degree_status === '冲突' ? '' : detail.job.degree_values.join('、') }}
          </div>
          <div>
            <small>必需技能组</small
            >{{
              detail.job.hard_groups.map((g) => g.join(' 或 ')).join('；') || '其他'
            }}
          </div>
          <div><small>优先技能</small>{{ detail.job.preferred_skills.join('、') || '未列出' }}</div>
        </div>
        <div class="heading">
          <h3>招聘原句</h3>
          <ChoiceGroup v-if="kinds.length > 1" v-model="kind" hide-label label="证据类型"
            :items="['全部', ...kinds].map(k => [k, k])" />
        </div>
        <article class="quote" v-for="e in visible">
          <div class="quote-meta">{{ e.kind }} · {{ e.relation }}</div>
          <blockquote><QuoteText :text="e.quote" :terms="e.values" /></blockquote>
          <small
            >摘自{{
              e.field === 'requirements'
                ? '任职要求'
                : e.field === 'description'
                  ? '岗位职责'
                  : e.field === 'title' ? '岗位标题' : '招聘原文'
            }}</small
          >
        </article>
        <p v-if="!visible.length" class="empty">当前类型没有可回查的原句。</p>
        <details>
          <summary>{{ hasBody ? '招聘正文与来源' : '招聘来源' }}（{{ detail.sources.length }}）</summary>
          <template v-if="hasBody">
            <h4>岗位职责</h4>
            <p class="raw">{{ plain(detail.job.description) || '—' }}</p>
            <h4>任职要求</h4>
            <p class="raw">{{ plain(detail.job.requirements) || '—' }}</p>
          </template>
          <div v-for="s in detail.sources">
            <span
              >{{ s.company_name || detail.job.company_name }} ·
              {{ options.types[s.recruit_type] }}</span
            >
            <a v-if="/^https?:\/\//i.test(s.url)" :href="s.url" target="_blank" rel="noreferrer"
              >原招聘页面 ↗</a
            >
          </div>
        </details>
        <details>
          <summary>查看取证信息</summary>
          <p class="mono">{{ id }}</p>
          <small v-for="e in visible" class="trace-line"
            >{{ e.kind }} · {{ e.field }} [{{ e.start }}, {{ e.end }})</small
          >
        </details>
        <button v-if="drawer.query" class="soft" @click="back">← 返回岗位名单</button>
      </div>
    </aside>
  </div>
</template>
