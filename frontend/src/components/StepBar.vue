<template>
  <el-steps :active="activeIndex" align-center finish-status="success">
    <el-step v-for="(s, i) in steps" :key="i" :title="s" />
  </el-steps>
</template>

<script setup>
import { computed } from 'vue'

/** 阶段步骤条（§9.1：校验 → 拆图 → 讲稿 → 视频 → 合片，与 §4.4 状态机一致） */
const props = defineProps({
  node: { type: String, default: '' },
})
const steps = ['校验', '拆图', '讲稿', '视频', '合片']
const nodeMap = {
  validate_input: 1,
  split_ppt: 2,
  script_generation: 3,
  video_generation: 4,
  merge_audio_video: 5,
}
const activeIndex = computed(() => (props.node ? nodeMap[props.node] ?? 1 : 0))
</script>
