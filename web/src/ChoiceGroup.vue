<script setup>
import { useId } from 'vue'

defineProps({ label: String, items: Array, modelValue: {}, hideLabel: Boolean })
const emit = defineEmits(['update:modelValue'])
// 独立的单选组保留浏览器的方向键切换和读屏状态。
const name = useId()
</script>
<template>
  <fieldset class="choices">
    <legend :class="{ 'sr-only': hideLabel }">{{ label }}</legend>
    <div class="choice-options">
      <label v-for="[value, text] in items" :key="text">
        <input type="radio" :name="name" :checked="modelValue === value"
          @change="emit('update:modelValue', value)" />
        <span>{{ text }}</span>
      </label>
    </div>
  </fieldset>
</template>
