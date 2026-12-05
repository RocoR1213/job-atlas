<script setup>
import { computed } from 'vue'
import { fmt, showJobs } from './state.js'
const props=defineProps({data:Object})
const rows=computed(()=>{
  const b=props.data.best_breakdown
  const steps=[...b.singles.map((n,i)=>['只学 '+props.data.best_skills[i],n]),['重复覆盖',-b.overlap],['两项缺一不可',b.joint]]
  let current=0
  const peak=Math.max(1,props.data.best,b.singles[0]+b.singles[1])
  return steps.map(([label,n])=>{
    const start=current; current+=n
    return {label,n,left:100*Math.min(start,current)/peak,width:100*Math.abs(n)/peak}
  })
})
</script>
<template><section class="gain-breakdown">
  <header><h3>新增岗位拆解</h3><span>合计 <b>+{{ fmt(data.best) }}</b> 岗</span></header>
  <div v-for="(r,i) in rows" :key="r.label" class="step" :class="'step-'+i">
    <button v-if="i===3 && r.n" class="link" @click="showJobs(data.best_breakdown.query,'两项缺一不可')">{{ r.label }} ↗</button>
    <span v-else>{{ r.label }}</span>
    <div class="step-track"><i v-if="r.n" :style="{left:r.left+'%', width:r.width+'%'}"></i></div>
    <b>{{ r.n>0?'+':r.n<0?'−':'' }}{{ fmt(Math.abs(r.n)) }}</b>
  </div>
</section></template>
<style scoped>
.gain-breakdown{padding:14px 20px 16px;background:#f0f4f4;border-left:3px solid #527a91;margin:-10px 0 18px}
header,.step{display:grid;align-items:center;gap:10px}header{display:flex;justify-content:space-between;margin-bottom:8px}header span{font-size:13px}header b{color:#a65531}
.step{grid-template-columns:minmax(95px,18%) minmax(60px,1fr) 43px;min-height:22px;font-size:13px}.step b{text-align:right;font-variant-numeric:tabular-nums}.step .link{text-align:left;padding:0;justify-self:start}.step-track{height:12px;position:relative;background:repeating-linear-gradient(90deg,transparent 0 calc(25% - 1px),#d7e0e3 calc(25% - 1px) 25%)}.step-track i{position:absolute;min-width:2px;height:100%;background:#345c80}.step-1 i{background:#749db2}.step-2 i{background:repeating-linear-gradient(45deg,#9b9a99 0 2px,#ebe8df 2px 4px)}.step-3 i{background:#bc693e}
</style>
