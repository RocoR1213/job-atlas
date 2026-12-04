import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 本地开发与预览共用同源 API 路径，云端由 FastAPI 提供构建文件。
const proxy = { '/api': process.env.JOB_ATLAS_API || 'http://127.0.0.1:8055' }
export default defineConfig({ plugins:[vue()], server:{proxy}, preview:{proxy} })
