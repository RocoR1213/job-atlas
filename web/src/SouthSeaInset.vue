<script setup>
import { ref, watchEffect } from 'vue'
const props = defineProps({ geo: Object })
const canvas = ref(null)

// 附图使用同一份原始边界。画框裁出南海，也保留海南岛和台湾岛南部作参照。
watchEffect(() => {
  if (!canvas.value || !props.geo) return
  const ctx = canvas.value.getContext('2d')
  const west = 104.5, north = 25.5
  const sy = 12, sx = sy * Math.cos(15 * Math.PI / 180)
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.clearRect(0, 0, canvas.value.width, canvas.value.height)
  ctx.setTransform(sx, 0, 0, -sy, -west * sx, north * sy)
  for (const { properties, geometry } of props.geo.features) {
    const boundary = properties.adcode === '100000_JD'
    const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates
    ctx.beginPath()
    for (const polygon of polygons) {
      for (const ring of polygon) {
        ctx.moveTo(...ring[0])
        for (let i = 1; i < ring.length; i++) ctx.lineTo(...ring[i])
        ctx.closePath()
      }
    }
    ctx.fillStyle = boundary ? '#506778' : '#c2d3cd'
    ctx.strokeStyle = boundary ? '#506778' : '#78958c'
    ctx.lineWidth = boundary ? 0.17 : 0.08
    ctx.fill('evenodd')
    ctx.stroke()
  }
}, { flush: 'post' })
</script>
<template>
  <figure class="sea-inset" aria-label="南海诸岛附图">
    <canvas ref="canvas" width="240" height="276" aria-hidden="true"></canvas>
    <figcaption>南海诸岛</figcaption>
  </figure>
</template>
