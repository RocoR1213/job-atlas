<script setup>
import ChoiceGroup from './ChoiceGroup.vue'
import { computed, ref, watch } from 'vue'
import Picker from './Picker.vue'
import Profile from './Profile.vue'
import {
  options,
  base,
  page,
  profile,
  filters,
  context,
  sampleProfile,
  useQuery,
  fmt,
  showJobs,
  onMap,
} from './state.js'
const budget = ref(2),
  required = ref(''),
  plans = ref([]),
  left = ref([]),
  right = ref([]),
  number = ref(1),
  note = ref('')
const searchScope = computed(() =>
  page.value === 'personal' && options.value ? { ...base('personal'), profile } : null,
)
const input = computed(() =>
  searchScope.value && {
    ...searchScope.value,
    budget: budget.value,
    required: required.value || null,
    plans: plans.value,
    page: number.value,
    size: 5,
  },
)
const { data, error, loading } = useQuery('/api/recommendations', input, searchScope)
const candidates = computed(
  () =>
    data.value?.candidate_skills || options.value.skills.filter((s) => !profile.known?.includes(s)),
)
const known = computed(() => Array.isArray(profile.known))
const groups = {
  covered: '已符合技能要求',
  missing: '仍缺技能',
  other: '其他',
  excluded: '门槛不符',
  basic: '符合基本条件',
}
const comp = { left: '仅左侧方案', shared: '两种方案共有', right: '仅右侧方案' }
function apply() {
  const x = [left.value, right.value].filter((p) => p.length)
  if (
    x.some(
      (p) =>
        p.length > budget.value ||
        (required.value && !p.includes(required.value)) ||
        p.some((s) => !candidates.value.includes(s)),
    )
  ) {
    note.value = '请按当前预算选择可补学技能，每个方案都须包含指定先学的技能。'
    return
  }
  if (x.length === 2 && [...x[0]].sort().join('|') === [...x[1]].sort().join('|')) {
    note.value = '请选择两个不同的方案。'
    return
  }
  plans.value = x.map((p) => [...p])
  note.value = ''
}
function choose(p) {
  if (!left.value.length) left.value = [...p]
  else right.value = [...p]
  apply()
}
function demo() {
  sampleProfile()
  filters.types = ['campus']
  filters.scope = 'cs'
}
function clearCompare() {
  plans.value = []
  left.value = []
  right.value = []
  note.value = ''
  number.value = 1
}
watch(
  () => JSON.stringify([filters, profile, budget.value, required.value]),
  () => {
    clearCompare()
    if (profile.known?.includes(required.value)) required.value = ''
  },
  { flush: 'sync' },
)
watch(
  () => [page.value, context.personalSkill],
  () => {
    if (page.value === 'personal' && context.personalSkill) {
      left.value = [context.personalSkill]
      context.personalSkill = ''
    }
  },
  { immediate: true },
)
</script>
<template>
  <section class="personal-page">
    <div class="page-title">
      <div>
        <p class="dateline">我的求职计划</p>
        <h1>岗位技能补足推荐</h1>
      </div>
      <button v-if="known" class="outline" @click="context.profileOpen = true">
        编辑求职条件 ↗
      </button>
    </div>
    <slot />
    <div v-if="error" class="notice">{{ error }}</div>
    <div v-if="!known" class="start-plan">
      <div>
        <h2>从你已经会的技能开始</h2>
        <p>选好学历和技能，就能比较补学一项或两项后，哪些岗位的公开要求可以满足。</p>
        <div class="actions">
          <button class="primary" @click="context.profileOpen = true">填写我的条件</button
          ><button class="outline" @click="profile.known = []">从零开始</button>
        </div>
      </div>
      <aside>
        <h3>体验校招样例</h3>
        <p>2027 届本科 · 已会 Python、算法与数据结构</p>
        <button class="link" @click="demo">使用 2027 届校招样例 →</button>
      </aside>
    </div>
    <div v-if="!known && data" class="basic-result">
      <span>{{ fmt(data.groups.basic) }} 个岗位符合已填写的基本条件</span
      ><button class="link" @click="showJobs(data.group_queries.basic, '符合基本条件')">
        查看岗位 →
      </button>
    </div>
    <template v-if="known"
      ><div class="profile-strip">
        <div>
          <b>我的求职条件</b
          ><span>{{
            [profile.degree, profile.year ? profile.year + ' 届' : '', ...(profile.known || [])]
              .filter(Boolean)
              .join('　·　') || (known ? '从零开始' : '尚未填写已会技能')
          }}</span>
        </div>
        <button class="link" @click="demo">使用 2027 届校招样例</button>
      </div>
      <div class="modebar">
        <ChoiceGroup v-model="budget" label="学习预算" :items="[[1,'学一项'],[2,'最多学两项']]" />
        <Picker v-model="required" single label="指定先学" empty="不限技能" :items="candidates" />
      </div>
      <div class="plan-lead" v-if="data">
        <div>
          <span>{{ required ? '指定先学 ' + required : '当前学习预算' }}</span>
          <h2>{{ data.best_skills?.join(' ＋ ') || '暂无补学建议' }}</h2>
          <p>
            已比较 {{ fmt(data.plan_count) }} 个方案，来自
            {{ fmt(data.scored) }} 个能判断技能条件的岗位。
          </p>
        </div>
        <div>
          <strong>{{ data.best != null ? '+' + fmt(data.best) : '—' }}</strong
          ><span>最多新增岗位</span>
        </div>
      </div>
      <div v-if="data?.best_breakdown" class="gain-breakdown">
        <b>新增岗位构成</b>
        <span v-for="(n, i) in data.best_breakdown.singles" :key="data.best_skills[i]">
          只学 {{ data.best_skills[i] }} <strong>+{{ fmt(n) }}</strong>
        </span>
        <span>重复覆盖 <strong>−{{ fmt(data.best_breakdown.overlap) }}</strong></span>
        <button v-if="data.best_breakdown.joint" class="link"
          @click="showJobs(data.best_breakdown.query, '两项缺一不可')">
          两项缺一不可 <strong>+{{ fmt(data.best_breakdown.joint) }}</strong> ↗
        </button>
        <span v-else>两项缺一不可 <strong>0</strong></span>
      </div>
      <div class="personal-layout">
        <div class="panel">
          <div class="panel-head">
            <div>
              <div class="overline">按新增岗位数排列</div>
              <h2>补学建议</h2>
            </div>
            <span v-if="data?.tied > 1" class="unit">{{ data.tied }} 个方案并列最高</span>
          </div>
          <div v-if="data" class="inner">
            <ul class="suggestions">
              <li v-for="(s, i) in data.suggestions" :key="s.skills.join('/')">
                <em>{{ String((number - 1) * 5 + i + 1).padStart(2, '0') }}</em>
                <div>
                  <b>{{ s.skills.join(' ＋ ') }}</b
                  ><small>{{ s.companies }} 家企业</small>
                </div>
                <button
                  class="gain"
                  @click="showJobs(s.query, s.skills.join(' ＋ ') + ' · 新增岗位')"
                >
                  +{{ fmt(s.gain) }} 岗</button
                ><button class="link" @click="choose(s.skills)">试算</button>
              </li>
            </ul>
            <p class="empty" v-if="!data.suggestions.length">
              {{
                !known
                  ? '填写已会技能或选择从零开始，即可计算补学建议。'
                  : data.best === 0
                    ? '按当前条件，补学这些技能暂时没有新增岗位。'
                    : data.base
                      ? '当前范围没有可计分岗位或候选技能。'
                      : '当前筛选无岗位，请调整地区或招聘类型。'
              }}
            </p>
            <div v-if="data.total_suggestions > 5" class="pager">
              <button :disabled="number === 1" @click="number--">上一页</button
              ><span>{{ number }} / {{ Math.ceil(data.total_suggestions / 5) }}</span
              ><button :disabled="number * 5 >= data.total_suggestions" @click="number++">
                下一页
              </button>
            </div>
          </div>
          <p v-else class="empty">{{ loading ? '正在计算补学收益…' : '' }}</p>
        </div>
        <div class="panel">
          <div class="panel-head">
            <div>
              <div class="overline">当前求职条件</div>
              <h2>岗位覆盖情况</h2>
            </div>
          </div>
          <div v-if="data" class="inner group-rows">
            <div
              v-for="k in ['covered', 'missing', 'excluded', 'other']"
            >
              <button @click="showJobs(data.group_queries[k], groups[k])">
                {{ groups[k] }} <b>{{ fmt(data.groups[k]) }} →</b></button
              ><button
                v-if="k === 'covered' || k === 'basic'"
                class="link"
                @click="onMap(data.group_queries[k], groups[k])"
              >
                地图 ↗
              </button>
            </div>
          </div>
        </div>
      </div>
      <section class="panel below" id="plan-comparison">
        <div class="heading">
          <div>
            <div class="overline">
              自选技能<span v-if="data?.best != null"> · 当前最高新增 {{ data.best }} 岗</span>
            </div>
            <h2>学习方案比较</h2>
          </div>
          <button class="soft" :disabled="!known" @click="apply">计算并比较</button>
        </div>
        <div class="plan-picks">
          <Picker
            v-model="left"
            label="左侧方案"
            empty="选择技能"
            :items="candidates"
            :max="budget"
          /><Picker
            v-model="right"
            label="右侧方案"
            empty="选择技能"
            :items="candidates"
            :max="budget"
          />
        </div>
        <p v-if="note" class="notice">{{ note }}</p>
        <div v-if="data?.selected?.length" class="plan-results">
          <article v-for="s in data.selected">
            <h3>{{ s.skills.join(' ＋ ') }}</h3>
            <strong>{{ s.gain }} <small>个新增岗位</small></strong>
            <p>距最高值 {{ s.gap }} 岗 · {{ s.companies }} 家企业</p>
            <div class="actions">
              <button class="link" @click="showJobs(s.query, s.skills.join(' ＋ '))">
                新增名单 →</button
              ><button class="link" @click="onMap(s.query, s.skills.join(' ＋ ') + ' · 新增岗位')">
                地区分布 ↗
              </button>
            </div>
            <div v-for="a in s.singles" class="decomp">
              只学 {{ a.skill }} 可新增 {{ a.gain }} 岗
              <button
                class="link"
                @click="showJobs(a.extra_query, '比单学 ' + a.skill + ' 多出的岗位')"
              >
                多出 {{ a.extra }} 岗 →
              </button>
            </div>
            <button
              v-if="s.joint_query"
              class="link"
              @click="showJobs(s.joint_query, '两项缺一不可')"
            >
              两项缺一不可 · {{ s.joint }} 岗 →
            </button>
          </article>
        </div>
        <div v-if="data?.comparison" class="overlap">
          <h3>新增岗位的重合与差异</h3>
          <div class="overlap-bar" aria-label="新增岗位并集的组成">
            <i
              v-for="(label, k) in comp" :key="k"
              :class="k"
              :style="{ flex: data.comparison[k].count }"
            ></i>
          </div>
        </div>
        <div v-if="data?.comparison" class="compare-groups">
          <div v-for="(label, key) in comp" :key="key">
            <b><i class="swatch" :class="key"></i>{{ label }}</b
            ><strong>{{ data.comparison[key].count }} <small>岗</small></strong>
            <div class="actions">
              <button class="link" @click="showJobs(data.comparison[key].query, label)">查看名单 →</button
              ><button
                class="link"
                @click="
                  onMap(data.comparison[key].query, label + ' · ' + plans.map((p) => p.join('＋')).join(' / '))
                "
              >
                在地图查看 ↗
              </button>
            </div>
          </div>
        </div>
      </section>
    </template>
    <Profile v-if="context.profileOpen" />
  </section>
</template>
<style scoped>
.gain-breakdown { display: flex; flex-wrap: wrap; align-items: baseline; gap: .5rem 1.5rem;
  padding: .8rem 1rem; background: var(--paper); border-bottom: 1px solid var(--line); font-size: .9rem; }
.gain-breakdown strong { font-variant-numeric: tabular-nums; }
</style>
