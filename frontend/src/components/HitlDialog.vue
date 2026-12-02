<template>
  <el-dialog
    :model-value="visible"
    title="请补齐缺失要素（HITL）"
    width="520px"
    :close-on-click-modal="false"
    @update:model-value="$emit('update:visible', $event)"
  >
    <el-alert
      v-if="Object.keys(reasons).length"
      :title="reasonText"
      type="warning"
      :closable="false"
      style="margin-bottom: 14px"
    />
    <el-form label-width="110px" v-if="missing.length">
      <el-form-item v-if="missing.includes('ppt_path')" label="PPT 附件">
        <UploadZone v-model="fix.ppt_path" accept=".ppt,.pptx" size-limit="≤ 200MB" placeholder="上传 PPT/PPTX" />
      </el-form-item>
      <el-form-item v-if="missing.includes('persona_image')" label="人物图">
        <UploadZone v-model="fix.persona_image" accept=".png,.jpg,.jpeg,.webp" size-limit="≤ 20MB" placeholder="人物模型图" />
      </el-form-item>
      <el-form-item v-if="missing.includes('background_image')" label="背景图">
        <UploadZone v-model="fix.background_image" accept=".png,.jpg,.jpeg,.webp" size-limit="≤ 20MB" placeholder="背景模型图" />
      </el-form-item>
      <el-form-item v-if="missing.includes('tts_choice')" label="TTS 音色">
        <el-select v-model="fix.tts_choice" placeholder="选择配音音色" style="width: 100%">
          <el-option v-for="o in ttsOptions" :key="o.alias" :label="`${o.provider} · ${o.label}`" :value="o.alias" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="$emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :disabled="!canSubmit" :loading="submitting" @click="submit">提交并继续生成</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import UploadZone from './UploadZone.vue'
import { api } from '../api'

const props = defineProps({
  visible: { type: Boolean, default: false },
  missing: { type: Array, default: () => [] },
  reasons: { type: Object, default: () => ({}) },
  taskId: { type: String, default: '' },
})
const emit = defineEmits(['update:visible', 'submitted'])

const fix = reactive({})
const ttsOptions = ref([])
const submitting = ref(false)

watch(() => props.visible, async (v) => {
  if (v) {
    Object.keys(fix).forEach((k) => delete fix[k])
    const { data } = await api.ttsOptions()
    ttsOptions.value = data.data.options
  }
})

const canSubmit = computed(() => props.missing.every((k) => fix[k]))

const reasonText = computed(() =>
  Object.entries(props.reasons).map(([k, v]) => `${k}: ${v}`).join('；'),
)

async function submit() {
  submitting.value = true
  try {
    await api.resumeTask(props.taskId, { ...fix })
    ElMessage.success('已提交补齐，继续生成中')
    emit('submitted')
    emit('update:visible', false)
  } catch (e) {
    ElMessage.error(e.message || '恢复任务失败')
  } finally {
    submitting.value = false
  }
}
</script>
