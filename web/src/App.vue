<script setup>
import ChoiceGroup from './ChoiceGroup.vue'
import { ref, computed, onMounted, watch, defineAsyncComponent } from 'vue'
import Market from './Market.vue'
import Ai from './Ai.vue'
import Personal from './Personal.vue'
import Jobs from './Jobs.vue'
import Picker from './Picker.vue'
import {
  api,
  tabs,
  page,
  options,
  base,
  filters,
  context,
  drawer,
  marketFilters,
  changeFilters,
} from './state.js'
const chips = computed(() =>
  ['regions', 'directions', 'types'].flatMap((key) =>
    (shown.value[key] || []).map((v) => ({
      key,
      v,
      label:
        key === 'regions'
          ? places.value.find((r) => r.v === v)?.t || v
          : key === 'types'
            ? options.value.types[v]
            : v,
    })),
  ),
)
function toggleType(type) {
  const chosen = shown.value.types || []
  const next = chosen.includes(type) ? chosen.filter(t => t !== type) : [...chosen, type]
  update('types', next)
}
function clearFilters(resetRegion) {
  for (const k of ['regions', 'directions', 'types']) update(k, [])
  update('scope', '')
  resetRegion?.()
}
const Associations = defineAsyncComponent(() => import('./AssociationRules.vue'))
const views = { market: Market, ai: Ai, associations: Associations, personal: Personal }
const scopeLabels = { all: '全行业', cs: '计算机相关', cs_suspected: '含疑似计算机岗' }
const scopeChoices = computed(() => (options.value?.scopes || []).map(key => [key, scopeLabels[key]]))
const error = ref('')
async function load() {
  error.value = ''
  try {
    options.value = await api('/api/options')
  } catch (e) {
    error.value = e.message
  }
}
onMounted(load)
watch(
  page,
  () => {
    drawer.value = null
    document.title = tabs[page.value] + ' · Job Atlas'
    window.scrollTo(0, 0)
  },
  { immediate: true },
)
const places = computed(() => {
  const seen = new Set(),
    list = []
  for (const r of options.value?.regions || [])
    for (const [code, name] of [
      [r.province_code, r.province_name],
      [r.city_code, r.city_name],
    ]) {
      if (code && !seen.has(code)) {
        seen.add(code)
        list.push({ v: code, t: name })
      }
    }
  return list
})
const shown = computed(() =>
  page.value === 'market' ? context.market?.query || marketFilters() : filters,
)
const scopeChanged = computed(() => shown.value.scope && shown.value.scope !== (page.value === 'market' ? 'all' : 'cs'))
function update(k, v) {
  changeFilters(page.value, shown.value, k, v)
  if (page.value === 'market') context.market = null
}
</script>
<template>
  <header class="top">
    <div class="shell topin">
      <a class="brand" href="#market" aria-label="Job Atlas 首页"
        ><span class="brandmark"><i></i><i></i><i></i></span><strong>Job Atlas</strong
        ><span class="brand-cn">招聘图谱</span></a
      >
      <nav aria-label="主导航">
        <a
          v-for="(t, k) in tabs"
          :href="'#' + k"
          :aria-current="page === k ? 'page' : undefined"
          :class="{ active: page === k }"
          >{{ t }}</a
        >
      </nav>
      <div class="snap">
        <i></i>快照 <b>{{ options?.date || '…' }}</b>
      </div>
    </div>
  </header>
  <main class="shell content">
    <div v-if="error" class="notice">{{ error }} <button @click="load">重试</button></div>
    <KeepAlive v-if="options"
      ><component :is="views[page]" v-slot="{ drillLabel, resetRegion }"
        ><div class="filter-block">
          <div class="filterbar">
            <Picker
              label="工作地点"
              empty="全国"
              :model-value="shown.regions || []"
              :items="places"
              @update:model-value="update('regions', $event)"
            /><Picker
              label="岗位方向"
              empty="全部方向"
              :model-value="shown.directions || []"
              :items="options.directions"
              @update:model-value="update('directions', $event)"
            />
            <fieldset class="choices recruit-choices">
              <legend>招聘类型</legend>
              <div class="choice-options multi">
                <button type="button" :aria-pressed="!shown.types?.length" @click="update('types', [])">不限</button>
                <label v-for="(name, type) in options.types" :key="type">
                  <input type="checkbox" :checked="shown.types?.includes(type)" @change="toggleType(type)" />
                  <span>{{ name }}</span>
                </label>
              </div>
            </fieldset>
            <ChoiceGroup label="统计范围" class="scope"
              :model-value="shown.scope || (page === 'market' ? 'all' : 'cs')"
              :items="scopeChoices"
              @update:model-value="update('scope', $event)" />
          </div>
          <div v-if="chips.length || scopeChanged || drillLabel" class="active-filters">
            <button
              v-for="c in chips"
              :key="c.key + c.v"
              @click="
                update(
                  c.key,
                  shown[c.key].filter((x) => x !== c.v),
                )
              "
            >
              {{ c.label }} ×</button
            ><button v-if="scopeChanged" @click="update('scope', '')">{{ scopeLabels[shown.scope] }} ×</button><button v-if="drillLabel" @click="resetRegion">地图 · {{ drillLabel }} ×</button>
            <button class="link" @click="clearFilters(resetRegion)">重置筛选</button>
          </div>
        </div></component
      ></KeepAlive
    >
    <p v-else-if="!error" class="empty">正在读取招聘快照…</p>
  </main>
  <footer class="shell footer">
    <b>Job Atlas</b><span>公开招聘信息 · JobRadar 快照 {{ options?.date }}</span>
  </footer>
  <Jobs v-if="drawer" />
</template>
