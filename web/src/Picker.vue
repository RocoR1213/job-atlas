<script setup>
import { computed, ref, nextTick, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  modelValue: [Array, String], items: Array, label: String,
  empty: { type: String, default: '全部' }, max: Number, locked: String, disabled: Boolean, single: Boolean,
})
const emit = defineEmits(['update:modelValue'])
const open = ref(false), search = ref(''), root = ref(null), trigger = ref(null), searchBox = ref(null)
const choices = computed(() => props.items.map(i => typeof i === 'string' ? { v: i, t: i } : i))
const shown = computed(() => {
  const term = search.value.trim().toLowerCase()
  return choices.value.filter(i => i.t.toLowerCase().includes(term) || String(i.v).toLowerCase().includes(term))
})
const selected = computed(() => props.single ? (props.modelValue ? [props.modelValue] : []) : props.locked ? [...new Set([props.locked,...props.modelValue])] : props.modelValue)
const chosen = computed(() => (props.locked && !props.modelValue.length ? [] : selected.value).map(v => choices.value.find(i => i.v === v)?.t || v))

function close() {
  open.value = false
  trigger.value.focus()
}
function toggle(v) {
  if (props.single) {
    emit('update:modelValue', v)
    close()
  } else {
    const values = selected.value
    emit('update:modelValue', values.includes(v) ? values.filter(x => x !== v) : [...values, v])
  }
}
async function openMenu() {
  open.value = !open.value
  search.value = ''
  await nextTick()
  if (open.value) searchBox.value?.focus()
}
// 点击菜单外部时保留新目标的焦点。
function outside(e) {
  if (!root.value.contains(e.target)) open.value = false
}
function escapeMenu(event) {
  if (open.value) {
    event.stopPropagation()
    close()
  }
}
onMounted(() => document.addEventListener('pointerdown', outside))
onUnmounted(() => document.removeEventListener('pointerdown', outside))
</script>
<template>
  <div class="picker" ref="root" @keydown.esc="escapeMenu">
    <button ref="trigger" class="pick" type="button" :disabled="disabled" :aria-expanded="open"
      :aria-label="label" @click="openMenu">
      <span class="pick-label">{{ label }}</span>
      <b>{{ chosen.slice(0, 2).join('、') || empty }}{{ chosen.length > 2 ? ' +' + (chosen.length - 2) : '' }}</b>
      <span class="chev" aria-hidden="true">⌄</span>
    </button>
    <div v-if="open" class="menu">
      <input v-if="choices.length > 8" ref="searchBox" v-model="search"
        :placeholder="'搜索' + label" :aria-label="'搜索' + label" />
      <div class="menu-list">
        <template v-if="single">
          <button v-if="!search" type="button" :aria-pressed="!modelValue" @click="toggle('')">{{ empty }}</button>
          <button v-for="i in shown" :key="i.v" type="button" :aria-pressed="modelValue === i.v"
            @click="toggle(i.v)">{{ i.t }}</button>
        </template>
        <template v-else>
          <label v-for="i in shown" :key="i.v"><input type="checkbox" :checked="selected.includes(i.v)"
            :disabled="i.v === locked || max && selected.length >= max && !selected.includes(i.v)" @change="toggle(i.v)" />{{ i.t }}</label>
        </template>
        <small v-if="!shown.length">没有匹配项</small>
      </div>
      <div v-if="!single" class="menu-end">
        <button type="button" @click="emit('update:modelValue', [])">清空</button>
        <button type="button" @click="close">完成</button>
      </div>
    </div>
  </div>
</template>
