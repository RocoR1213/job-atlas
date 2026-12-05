<script setup>
import ChoiceGroup from './ChoiceGroup.vue'
import { reactive } from 'vue'
import Picker from './Picker.vue'
import { profile, context, options, sampleProfile } from './state.js'
const draft = reactive(JSON.parse(JSON.stringify(profile)))
// 两个清空入口都回到未填写，空数组只由“从零开始计算”设置。
function setKnown(skills) {
  draft.known = skills.length ? skills : null
}
function apply() {
  Object.assign(profile, JSON.parse(JSON.stringify(draft)))
  context.profileOpen = false
}
</script>
<template>
  <div
    class="overlay"
    @click.self="context.profileOpen = false"
    @keydown.esc="context.profileOpen = false"
  >
    <form class="modal" role="dialog" aria-label="我的求职条件" @submit.prevent="apply">
      <div class="heading">
        <h2>我的求职条件</h2>
        <button type="button" class="close" aria-label="关闭" @click="context.profileOpen = false">
          ×
        </button>
      </div>
      <div class="formgrid">
        <label
          >学历<select v-model="draft.degree">
            <option :value="null">未填写</option>
            <option v-for="d in options.degrees">{{ d }}</option>
          </select></label
        >
        <label
          >毕业年份<input
            type="number"
            :value="draft.year"
            @input="draft.year = $event.target.valueAsNumber || null"
            placeholder="例如 2027"
        /></label>
        <ChoiceGroup v-model="draft.student" label="在读状态" :items="[[null,'未填写'],[true,'在读'],[false,'已毕业']]" />
        <ChoiceGroup v-model="draft.fresh" label="是否应届" :items="[[null,'未填写'],[true,'应届'],[false,'非应届']]" />
        <label>工作经验（年）<input :value="draft.experience" type="number" min="0" max="80" @input="draft.experience = $event.target.value === '' ? null : $event.target.valueAsNumber" placeholder="未填写" /></label>
        <h3 class="form-section">实习时间</h3>
        <label
          v-for="[key, text, max] in [
            ['months', options.max_availability ? '最多可实习月数' : '可实习月数', 120],
            ['days', options.max_availability ? '每周最多到岗天数' : '每周到岗天数', 7],
          ]"
          >{{ text
          }}<input
            type="number"
            min="0"
            :max="max"
            :value="draft[key]"
            @input="draft[key] = $event.target.value === '' ? null : $event.target.valueAsNumber"
            placeholder="未填写"
        /></label>
      </div>
      <Picker
        label="已会技能"
        empty="选择技能"
        :items="[...options.skills, ...options.known_extra]"
        :model-value="draft.known || []"
        @update:model-value="setKnown"
      />
      <div class="sample-set"><button v-for="skill in draft.known || []" :key="skill" type="button" class="chip" @click="setKnown(draft.known.filter(s => s !== skill))">{{ skill }} ×</button></div>
      <label class="check"
        ><input
          type="checkbox"
          :checked="Array.isArray(draft.known) && !draft.known.length"
          @change="draft.known = $event.target.checked ? [] : null"
        />从零开始计算</label
      >
      <div class="actions">
        <button class="soft" type="button" @click="sampleProfile('campus',draft)">载入校招样例</button
        ><button class="primary">应用求职条件</button>
      </div>
    </form>
  </div>
</template>
