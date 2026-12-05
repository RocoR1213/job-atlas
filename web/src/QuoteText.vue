<script setup>
import { computed } from 'vue'
const props = defineProps({ text: String, terms: Array })
// 按原句中的实际词形标出匹配段，保留标点和大小写。
const parts = computed(() => {
  const text = props.text || ''
  const words = [...new Set(props.terms || [])].filter(Boolean).sort((a,b) => b.length - a.length)
  if (!words.length) return [{ text }]
  const escaped = words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pieces = [], pattern = new RegExp(escaped.join('|'), 'gi')
  let from = 0
  for (const match of text.matchAll(pattern)) {
    pieces.push({ text: text.slice(from, match.index) }, { text: match[0], hit: true })
    from = match.index + match[0].length
  }
  return [...pieces, { text: text.slice(from) }]
})
</script>
<template><template v-for="(p,i) in parts" :key="i"><mark v-if="p.hit">{{ p.text }}</mark><template v-else>{{ p.text }}</template></template></template>
<style scoped>mark { background: #ffe2a3; color: inherit; border-radius: 2px; }</style>
