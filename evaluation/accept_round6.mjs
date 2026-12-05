// 默认只走浏览器交互，显式传入 --capture 才保存真实窗口截图。
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(new URL('../web/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const root = fileURLToPath(new URL('../', import.meta.url))
const capture = process.argv.includes('--capture')
const host = process.env.ATLAS_URL || (capture ? 'http://127.0.0.1:8055' : 'http://127.0.0.1:28055')
const context = await chromium.launchPersistentContext(process.env.ATLAS_BROWSER_PROFILE || '', {
  viewport: capture ? null : { width: 1440, height: 900 }, locale: 'zh-CN',
  executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: !capture, args: capture ? ['--window-position=0,0', '--window-size=1600,1360', '--disable-features=Translate,TranslateBubbleUI', '--disable-translate', '--force-device-scale-factor=1', '--lang=zh-CN'] : []
})
const p = context.pages()[0] || await context.newPage()
if (capture) {
  // 截图窗口直接读取服务器本次发布的页面和脚本。
  const network = await context.newCDPSession(p)
  await network.send('Network.enable')
  await network.send('Network.setCacheDisabled', { cacheDisabled: true })
}
p.setDefaultTimeout(30000)
const errors = []
p.on('pageerror', e => errors.push(e.message))
p.on('response', r => { if (r.status() >= 400) errors.push(r.status() + ' ' + r.url()) })

const button = name => p.getByRole('button', { name, exact: true })
function waitText(s, t) {
  return p.waitForFunction(([s, t]) => document.querySelector(s)?.textContent.includes(t), [s, t])
}
async function choose(label, items) {
  const control = button(label)
  await control.click()
  const menu = control.locator('..').locator('.menu')
  await menu.getByRole('button', { name: '清空' }).click()
  for (const item of items) {
    const search = menu.getByRole('textbox')
    if (await search.count()) await search.fill(item)
    await menu.getByLabel(item, { exact: true }).check()
  }
  await menu.getByRole('button', { name: '完成' }).click()
}
async function chooseOne(label, value) {
  const control = button(label)
  await control.click()
  const menu = control.locator('..').locator('.menu')
  const search = menu.getByRole('textbox')
  if (await search.count() && value !== '不限技能') await search.fill(value)
  await menu.getByRole('button', {name:value, exact:true}).click()
}
async function shot(name, round = 6) {
  if (!capture) return
  const album = typeof round === 'number' ? '第' + round + '轮' : round
  const dir = path.join(root, '报告材料', album, '系统截图')
  await mkdir(dir, { recursive: true })
  await p.bringToFront()
  // 从服务器独立的 X11 显示器取景，等字体、绘图和页面滚动稳定。
  await p.evaluate(() => document.fonts.ready)
  await p.waitForTimeout(700)
  const height = round === 7 ? (name.startsWith('03') ? 1260 : 1040) : ({ '01': 1360, '02': 1190, '03': 1250, '04': 1320, '05': 1280, '06': 1360, '07': 1360, '08': 1020, '09': 1160 })[name.slice(0, 2)]
  execFileSync('scrot', ['-o', '-a', '0,0,1600,' + height, path.join(dir, name + '.png')])
}
async function maps() {
  const response = p.waitForResponse(r => r.url().endsWith('/api/market'))
  await p.goto(host)
  const data = await (await response).json()
  assert.equal(data.dimensions.reduce((n, r) => n + r.jobs, 0), data.total.jobs)
  await waitText('.headline-number strong', '314,996')
  await p.locator('.map-key span:nth-child(5)').waitFor()
  assert.equal(await p.locator('.small-bars.skills > div').count(), 6)
  await p.locator('.index-mix .ring').waitFor()
  await p.locator('.sea-inset canvas').waitFor()
  await shot('01-全国招聘地图与城市排名')
  await button('学历流向').click()
  await p.locator('.flow-canvas canvas').waitFor()
  await shot('02-招聘类型与学历流向')
  await p.getByText('查看各组合岗位数', { exact: true }).click()
  const bands = await p.locator('.flow-details tbody tr td:last-child').allTextContents()
  assert.equal(bands.reduce((sum, v) => sum + Number(v.replaceAll(',', '')), 0), data.total.jobs)
  await button('数据表').click()
  await p.locator('.region-table tbody tr').first().waitFor()
  await button('地图').click()
  await p.locator('.index-list button').filter({ hasText: '深圳市' }).click()
  await waitText('.crumb', '广东省')
  await waitText('.city-focus', '深圳市')
  await button('打开岗位名单 →').click()
  await p.locator('.job-list button').first().click()
  await p.locator('.facts').waitFor()
  await button('关闭岗位窗口').click()
  await choose('对比城市', ['成都市', '重庆市'])
  await waitText('.compare-bars', '成都市')
  await waitText('.compare-bars', '重庆市')
  const cities = await p.locator('.compare-bars h3').allTextContents()
  assert.ok(cities.every(t => /[1-9][\d,]* 岗/.test(t)))
  await button('返回广东省').click()
  await button('返回全国').click()
  await waitText('.headline-number strong', '314,996')
  await p.getByRole('group', {name:'地图指标'}).getByText('占全国岗位', {exact:true}).click()
  await waitText('.map-key', '100%')
  console.log('地图与对比', data.total.jobs, data.total.companies, cities.join(' / '))
}
async function ai() {
  await p.goto(host + '/#ai')
  await button('数据校招').click()
  await chooseOne('AI 工具', 'Copilot')
  await waitText('.e-summary', '5 岗')
  await waitText('.e-summary', '601')
  await p.locator('.quote blockquote').first().waitFor()
  await shot('03-AI需求专题与岗位原句')
  await p.locator('.evidence .quote button').first().click()
  await p.locator('.drawer .quote blockquote').first().waitFor()
  await p.getByText('查看取证信息', { exact: true }).click()
  assert.ok((await p.locator('.drawer .mono').innerText()).trim())
  await button('关闭岗位窗口').click()
  await button('全部范围').click()
  await waitText('.evidence .overline', '当前筛选范围')
  console.log('AI 原句', '数据校招 / Copilot', '5 / 601')
}
async function plans() {
  await p.goto(host + '/#personal')
  await p.locator('.start-plan').waitFor()
  await p.getByRole('button', { name: '2027 届校招', exact:true }).click()
  await waitText('.plan-lead strong', '+174')
  await chooseOne('指定先学', 'SQL')
  await waitText('.plan-lead', 'Linux')
  await waitText('.plan-lead strong', '+147')
  await shot('05-指定SQL的补学推荐')
  await chooseOne('指定先学', '不限技能')
  await choose('左侧方案', ['SQL', '数据库基本原理'])
  await choose('右侧方案', ['SQL', 'Hadoop'])
  await button('计算并比较').click()
  await waitText('.compare-groups', '59')
  const counts = await p.locator('.compare-groups > div').allTextContents()
  assert.deepEqual(counts.map(t => Number(t.match(/\d+/)[0])), [2, 59, 2])
  await p.locator('.overlap-bar').waitFor()
  if (capture) await p.locator('.compare-groups').evaluate(el => el.scrollIntoView({block:'end'}))
  await shot('06-两种方案的共有与独有岗位')
  console.log('补学方案', '+174 / 指定 SQL +147', '共有 59 / 各自独有 2')
}
async function associations() {
  await p.goto(host + '/#personal')
  await p.locator('.start-plan, .plan-lead').first().waitFor()
  await p.getByRole('navigation', { name: '主导航' }).getByRole('link', { name: '技能共现' }).click()
  await waitText('.assoc-metrics', '7,243')
  assert.equal(await p.locator('.assoc-list tbody tr').count(), 43)
  await button('PyTorch + Python ↗').click()
  await waitText('.assoc-detail', '60.55%')
  await waitText('.assoc-detail', '20.63%')
  await p.locator('.association-network canvas').waitFor()
  await shot('04-技能共现关系与双向置信度')
  const copy = await p.locator('.association-page').innerText()
  for (const removed of ['从同一岗位的必需技能中', '每组至少覆盖', '每个岗位计一次']) assert.ok(!copy.includes(removed))
  // 从列表切换到其他组合，再点中心技能回到其最高频的技能对。
  await p.locator('.assoc-list tbody button').filter({ hasText: 'C++ + Python ↗' }).first().click()
  await waitText('.assoc-detail h2', 'C++ + Python')
  const graph = p.locator('.association-network canvas')
  const bounds = await graph.boundingBox()
  await graph.click({ position: { x: bounds.width / 2, y: bounds.height / 2 } })
  await waitText('.assoc-detail h2', 'PyTorch + Python')
  await button('查看多项组合（5） →').click()
  await waitText('.assoc-detail h2', 'C++ + Linux + Python')
  assert.equal(await p.locator('.assoc-list tbody tr').count(), 5)
  const nextList = p.waitForResponse(r => r.url().endsWith('/api/jobs') && r.request().method() === 'POST')
  await button('查看 97 个岗位 →').click()
  const listing = await nextList
  assert.deepEqual(listing.request().postDataJSON().types.sort(), ['campus', 'intern', 'social'])
  assert.equal((await listing.json()).total, 97)
  await waitText('.drawer .summary', '97')
  await p.locator('.job-list button').first().click()
  await p.locator('.drawer .quote blockquote').first().waitFor()
  await button('关闭岗位窗口').click()
  await p.setViewportSize({ width: 390, height: 844 })
  await p.reload()
  await button('PyTorch + Python ↗').click()
  await waitText('.assoc-detail', '287')
  assert.equal(await p.locator('nav a[aria-current="page"]').innerText(), '技能共现')
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= 391))
  await p.setViewportSize({ width: 1440, height: 900 })
  // 从匹配地图进入个人条件，表单只在技能补足页打开。
  await p.getByRole('link', { name: '城市岗位地图', exact: true }).click()
  await button('个人匹配').click()
  await p.getByRole('link', { name: '在技能补足页调整条件 ↗' }).click()
  await p.getByRole('button', { name: '关闭', exact: true }).waitFor()
  assert.equal(new URL(p.url()).hash, '#personal')
  await button('关闭').click()
  console.log('技能共现', '三类招聘 7,243 岗 / 43 个组合，三项组合 97 岗名单与原句、手机直达')
}
async function examples() {
  await p.goto(host + '/#market')
  await p.reload()
  await waitText('.headline-number strong', '314,996')
  await p.locator('.index-list button').filter({ hasText: '深圳市' }).waitFor()
  await p.locator('.map-key span:nth-child(5)').waitFor()
  await p.locator('.sea-inset canvas').waitFor()
  await shot('01-全国招聘地图与城市排名')
  await button('学历流向').click()
  await p.locator('.flow-canvas canvas').waitFor()
  await shot('02-招聘类型与学历流向')
  await button('地图').click()
  await p.getByRole('group',{name:'统计范围'}).getByText('计算机相关',{exact:true}).click()
  await p.getByRole('group',{name:'招聘类型'}).getByText('校招',{exact:true}).click()
  await choose('工作地点',['成都市','重庆市'])
  await waitText('.headline-number strong','776')
  await shot('07-成渝校招跨城去重')
  await p.goto(host + '/#ai')
  await p.reload()
  await choose('工作地点',['宿迁市'])
  await waitText('.e-summary','1 岗')
  await waitText('.e-summary','7')
  await p.locator('.evidence blockquote').first().waitFor()
  await shot('08-宿迁AI需求与招聘原句')
  await p.goto(host + '/#associations')
  await button('查看多项组合（5） →').click()
  await button('查看 97 个岗位 →').click()
  await waitText('.drawer .summary','97')
  await p.locator('.job-list button').first().click()
  await p.locator('.drawer .quote blockquote').first().waitFor()
  await shot('09-三项共现岗位与原句')
  await button('关闭岗位窗口').click()
}
async function associationPhoto() {
  await p.goto(host + '/#associations')
  await waitText('.assoc-metrics', '7,243')
  await button('PyTorch + Python ↗').click()
  await waitText('.assoc-detail', '60.55%')
  await waitText('.assoc-detail', '20.63%')
  await p.locator('.association-network canvas').waitFor()
  await shot('04-技能共现关系与双向置信度')
}

async function skillPhotos(album, gain, transactions) {
  await p.goto(host + '/#personal')
  await p.getByRole('button', { name: '2027 届校招', exact:true }).first().click()
  await waitText('.plan-lead strong', '+' + gain)
  // 现行岗位池在界面上只提供两个统计范围。
  if (album === '岗位池升级') {
    assert.deepEqual(await p.locator('.scope .choice-options label').allTextContents(), ['全行业', '计算机相关'])
  }
  await shot('05-校招技能补足', album)
  await p.goto(host + '/#associations')
  await waitText('.assoc-metrics', transactions.toLocaleString('en-US'))
  await p.locator('.association-network canvas').waitFor()
  await shot('04-企业技能共现', album)
}
const revisionPhotos = () => skillPhotos('答辩后优化', 178, 7729)
const poolPhotos = () => skillPhotos('岗位池升级', 186, 8128)

async function executors() {
  const history = process.env.ATLAS_HISTORY || 'http://master:18080'
  for (const [id, worker, name] of [
    ['application_1795677919544_0004', 'worker-0001', '01-单执行器任务分布'],
    ['application_1795677919544_0005', 'worker-0002', '02-双执行器任务分布']
  ]) {
    await p.goto(history + '/history/' + id + '/executors/')
    await p.getByText(new RegExp(worker)).first().waitFor()
    await shot(name, 7)
  }
}

async function clockedJobs() {
  const history = process.env.ATLAS_HISTORY || 'http://master:18080'
  await p.goto(history + '/history/application_1795713429794_0001/jobs/')
  await p.getByText('measure-enumerate-3', {exact:true}).first().waitFor()
  await p.getByText('measure-signed-1', {exact:true}).first().waitFor()
  await shot('03-三种计数实现的实测作业', 7)
}

async function mobile() {
  await p.setViewportSize({ width: 390, height: 844 })
  for (const [tab, ready] of [['market', '.index-mix .ring'], ['ai', '.e-summary'], ['personal', '.start-plan, .plan-lead'], ['associations', '.assoc-detail']]) {
    await p.goto(host + '/#' + tab)
    await p.locator(ready).first().waitFor()
    const width = await p.evaluate(() => document.documentElement.scrollWidth)
    assert.ok(width <= 391, tab + ' 超出窄屏，内容宽度为 ' + width)
  }
  console.log('390 像素宽度', '四页均无整页横向溢出')
}
try {
  const checks = { maps, ai, plans, associations, mobile, examples, associationPhoto, revisionPhotos, poolPhotos, executors, clockedJobs }
  const requested = process.argv.slice(2).filter(arg => arg !== '--capture')
  const defaults = capture ? ['poolPhotos'] : ['maps', 'ai', 'poolPhotos', 'mobile']
  for (const name of requested.length ? requested : defaults) {
    // 旧场景重放第一次答辩的数据，新截图直接打开当前服务。
    const version = name === 'revisionPhotos' ? 'e238eba66ce6187eac5c-skills-v2'
      : ['examples', 'associationPhoto', 'plans', 'associations'].includes(name) ? 'e238eba66ce6187eac5c-r5-v1' : null
    const replayOptions = route => route.continue({ url: route.request().url() + '?version=' + version })
    if (version) await p.route('**/api/options', replayOptions)
    await p.goto('about:blank')
    await checks[name]()
    if (version) await p.unroute('**/api/options', replayOptions)
  }
  assert.deepEqual(errors, [])
} finally {
  await context.close()
}
