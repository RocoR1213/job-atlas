// 在同一个发布版检查四个业务页面，图表和岗位名单均与本次接口响应比对。
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const host = process.env.ATLAS_URL || 'http://127.0.0.1:28055'
const browser = await chromium.launch(process.env.CHROME_PATH
  ? { executablePath: process.env.CHROME_PATH } : { channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
const errors = []
page.on('pageerror', e => errors.push(e.message))
page.on('response', r => { if (r.status() >= 400) errors.push(r.status() + ' ' + r.url()) })
const button = name => page.getByRole('button', { name, exact: true })
const response = endpoint => page.waitForResponse(r => new URL(r.url()).pathname === '/api/' + endpoint)
const number = value => Number(value.replaceAll(',', '').replace('−', '-'))

async function open(tab) {
  // 清空上个场景的筛选条件，避免把跨页联动带入独立测试。
  await page.goto('about:blank')
  await page.goto(host + '/#' + tab)
}

async function market() {
  const pending = response('market')
  await open('market')
  const { total, dimensions } = await (await pending).json()
  assert.equal(dimensions.reduce((n, r) => n + r.jobs, 0), total.jobs)
  await page.locator('.sea-inset canvas').waitFor()
  await button('学历流向').click()
  await page.locator('.flow-canvas canvas').waitFor()
  await page.getByText('查看各组合岗位数', { exact: true }).click()
  const counts = await page.locator('.flow-details tbody tr td:last-child').allTextContents()
  assert.equal(counts.reduce((sum, value) => sum + number(value), 0), total.jobs)
  await button('数据表').click()
  await page.locator('.region-table tbody tr').first().waitFor()
  console.log('城市地图与学历流向', total.jobs)
}

async function ai() {
  await open('ai')
  await button('数据校招').click()
  await page.locator('.evidence .quote button').first().click()
  await page.locator('.drawer .quote blockquote').first().waitFor()
  await page.getByText('查看取证信息', { exact: true }).click()
  assert.ok((await page.locator('.drawer .mono').first().innerText()).trim())
  console.log('AI 需求与招聘原句')
}

async function associations() {
  const pending = response('skill-associations')
  await open('associations')
  const report = await (await pending).json()
  await page.locator('.association-network canvas').waitFor()
  const metrics = await page.locator('.assoc-metrics dd').allTextContents()
  assert.deepEqual(metrics.map(number), [report.transactions, report.groups.length])
  const jobs = number(await page.locator('.assoc-count strong').innerText())
  const listing = response('jobs')
  await page.locator('.assoc-jobs').click()
  assert.equal((await (await listing).json()).total, jobs)
  console.log('企业技能共现', report.transactions, report.groups.length, report.rules.length)
}

async function personal() {
  await open('personal')
  for (const name of ['2027 届校招', '在读实习生']) {
    await button(name).first().click()
    const chart = page.locator('.gain-breakdown[aria-busy="false"]')
    await chart.waitFor()
    const steps = await chart.locator('.step > b').allTextContents()
    const gain = number(await chart.locator('header b').innerText())
    assert.equal(steps.reduce((sum, v) => sum + number(v), 0), gain)
    console.log(name, '新增岗位', gain)
  }
}

try {
  await market()
  await ai()
  await associations()
  await personal()
  await page.setViewportSize({ width: 390, height: 844 })
  for (const [tab, ready] of Object.entries({
    market: '.index-mix .ring', ai: '.e-summary', personal: '.sample-set', associations: '.assoc-detail',
  })) {
    await open(tab)
    await page.locator(ready).first().waitFor()
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), tab + ' 页面横向溢出')
  }
  assert.deepEqual(errors, [])
  console.log('窄屏布局通过')
} finally {
  await browser.close()
}
