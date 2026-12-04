import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { preview } from 'vite'

const root = fileURLToPath(new URL('.', import.meta.url))
const lock = await readFile(new URL('./package-lock.json', import.meta.url))
const packages = JSON.parse(lock).packages
// 从构建后的首页找到实际脚本地址，验证浏览器可读取页面和 Vue 入口。
const server = await preview({ root, preview: { host: '127.0.0.1', port: 0 }, logLevel: 'error' })
try {
  const port = server.httpServer.address().port
  const url = 'http://127.0.0.1:' + port
  const page = await fetch(url)
  const html = await page.text()
  const asset = html.match(/<script[^>]+src="([^"]+)"/)[1]
  const js = await fetch(new URL(asset, url))
  if (!page.ok || !js.ok || !(await js.text()).includes('中国计算机招聘需求地图')) {
    throw new Error('前端入口检查失败')
  }
  console.log(JSON.stringify({
    checked_at: new Date().toISOString(), command: 'node web/check.mjs', port,
    node: process.version,
    packages: Object.fromEntries(['vue', 'vite', '@vitejs/plugin-vue'].map(
      name => [name, packages['node_modules/' + name].version])),
    lock_sha256: createHash('sha256').update(lock).digest('hex'),
    responses: [{ path: '/', status: page.status }, { path: asset, status: js.status }],
  }, null, 2))
} finally {
  await server.close()
}
