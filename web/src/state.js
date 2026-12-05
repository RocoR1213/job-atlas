import { computed, reactive, ref, watch } from 'vue'

// 招聘类型在全国、城市和方案筛选中沿用同一组颜色。
export const recruitColors = { 社招: '#284c83', 校招: '#d67445', 实习: '#76a8bc' }
// 学历图表采用统一口径，保留明确学历和明确不限的岗位。
export function educationLabel(value) {
  if (value === '明确不限') return '学历不限'
  return ['大专', '本科', '研究生', '硕士', '博士'].includes(value) ? value : '其他'
}
export const tabs = { market: '城市岗位地图', ai: 'AI需求专题', associations: '技能共现', personal: '技能补足' }
// 主导航随地址切换，兼容此前的技能关联入口。
const route = ref(location.hash.slice(1))
export const page = computed(() => route.value === 'personal/associations' ? 'associations'
  : Object.hasOwn(tabs, route.value) ? route.value : 'market')
window.addEventListener('hashchange', () => { route.value = location.hash.slice(1) })
export function go(name) { location.hash = name; route.value = name }

export const options = ref(null)
export const filters = reactive({ regions: [], directions: [], types: [], scope: '' })
export const profile = reactive({ degree: null, year: null, experience: null, student: null, fresh: null, days: null, months: null, known: null })
export const context = reactive({ market: null, aiSkills: null, personalSkill: '', profileOpen: false })
export const drawer = ref(null)
export const fmt = value => Number(value ?? 0).toLocaleString('zh-CN')
export const pct = (n, d) => d ? (100 * n / d).toFixed(1) + '%' : '—'
export const regionNames = computed(() => {
  const names = {}
  for (const r of options.value?.regions || []) {
    names[r.province_code] = r.province_name
    if (r.city_code) names[r.city_code] = r.city_name
  }
  return names
})
const previousMarket = ref(null)
export function marketFilters(){
  const saved=previousMarket.value
  return saved && saved.carried===JSON.stringify(filters) ? saved.before : filters
}
export function carryFromMarket(tab,changes){
  const before=JSON.parse(JSON.stringify(marketFilters()))
  Object.assign(filters,changes)
  previousMarket.value={before,carried:JSON.stringify(filters)}
  go(tab)
}
export function changeFilters(tab,source,key,value){
  if(tab==='market')Object.assign(filters,{regions:source.regions||[],directions:source.directions||[],types:source.types||[],scope:source.scope||''})
  previousMarket.value=null
  filters[key]=value
}
export function base(tab) {
  const chosen=tab==='market'?marketFilters():filters
  return { version: options.value.version, date: options.value.date, ...chosen,
    scope: chosen.scope || (tab === 'market' ? 'all' : 'cs') }
}
export const sampleNames = { campus: '2027 届校招', intern: '在读实习生', social: '社招 · 3 年经验' }
export function sampleProfile(type = 'campus', target = profile) {
  const intern = type === 'intern', social = type === 'social'
  Object.assign(target, { degree:'本科', year:social ? null : 2027, fresh:type === 'campus', student:!social,
    experience:social ? 3 : 0, months:intern ? 6 : null, days:intern ? 5 : null, known:['Python','算法与数据结构'] })
}
export function profileSummary(p) {
  return [p.degree, p.year && p.year + ' 届', p.student == null ? '' : p.student ? '在读' : '已毕业',
    p.fresh == null ? '' : p.fresh ? '应届' : '非应届',
    p.experience == null ? '' : p.experience ? p.experience + ' 年经验' : '无工作经验',
    p.months == null ? '' : (options.value?.max_availability ? '最多可实习 ' : '可实习 ') + p.months + ' 个月', p.days == null ? '' : (options.value?.max_availability ? '每周最多可到岗 ' : '每周可到岗 ') + p.days + ' 天',
    ...(p.known || []), ...(p.known?.length === 0 ? ['从零开始'] : [])].filter(Boolean).join(' · ')
}
export function onMap(query, title) {
  context.market = { query: JSON.parse(JSON.stringify(query)), title }
  go('market')
}
export function showJobs(query, title) { drawer.value = { query, title } }
export function showJob(id) { drawer.value = { id, title:'岗位详情' } }
export async function api(path, body, signal) {
  const r = await fetch(path, body == null ? {signal} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), signal })
  if (!r.ok) {
    const problem = await r.json().catch(() => ({}))
    throw Error(typeof problem.detail === 'string' ? problem.detail : '查询失败（HTTP '+r.status+'）')
  }
  return r.json()
}
// 查询条件变化时取消旧请求，图表与下钻按钮始终对应同一次响应。
export function useQuery(path, input, searchScope) {
  const data = ref(null), error = ref(''), loading = ref(false)
  let previousScope
  watch(() => JSON.stringify(input.value), (key, _, cleanup) => {
    // 推荐页翻页和切预算直接发起查询，连续修改求职条件仍合并请求。
    const scope = searchScope && JSON.stringify(searchScope.value)
    const delay = searchScope && scope === previousScope ? 0 : 120
    previousScope = scope
    if (!key || key === 'null') { data.value=null; error.value=''; loading.value=false; return }
    const controller = new AbortController()
    error.value=''; loading.value=true
    const timer=setTimeout(async () => {
      try {
        const result=await api(path,JSON.parse(key),controller.signal)
        if (!controller.signal.aborted) data.value=result
      } catch(e) { if (!controller.signal.aborted) { data.value=null; error.value=e.message } }
      finally { if (!controller.signal.aborted) loading.value=false }
    },delay)
    cleanup(() => {clearTimeout(timer);controller.abort()})
  },{immediate:true})
  return {data,error,loading}
}
