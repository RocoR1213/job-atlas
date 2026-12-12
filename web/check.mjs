import { fileURLToPath } from 'node:url'
import { preview } from 'vite'

const root = fileURLToPath(new URL('.', import.meta.url))
// 从构建后的首页找到实际脚本地址，验证浏览器可读取页面和 Vue 入口。
const server = await preview({ root, preview: { host: '127.0.0.1', port: 0 }, logLevel: 'error' })
try {
  const port = server.httpServer.address().port
  const url = 'http://127.0.0.1:' + port
  const page = await fetch(url)
  const html = await page.text()
  const asset = html.match(/<script[^>]+src="([^"]+)"/)[1]
  const js = await fetch(new URL(asset, url))
  if (!page.ok || !js.ok || !html.includes('id="app"') || !js.headers.get('content-type')?.includes('javascript')) {
    throw new Error('前端入口检查失败')
  }
  console.log('首页和构建脚本可访问', asset)
} finally {
  await server.close()
}
