<template>
  <div class="page-card">
    <h2 style="margin: 0 0 6px">创建视频任务</h2>
    <p class="hint">上传四要素：PPT/PPTX、人物模型图、背景模型图、选择 TTS 配音音色（§1.1）。</p>

    <el-alert v-if="rememberTts" type="info" :closable="false" style="margin-top: 12px">
      检测到您上次使用音色 <b>{{ rememberTts }}</b>，是否沿用？
      <el-button size="small" type="primary" link @click="applyRemembered">沿用</el-button>
    </el-alert>

    <div class="section-title">① PPT/PPTX 附件</div>
    <UploadZone v-model="form.ppt_path" accept=".ppt,.pptx" placeholder="点击或拖拽 PPT/PPTX 到此处" />

    <div class="section-title">② 人物模型图</div>
    <UploadZone v-model="form.persona_image" accept=".png,.jpg,.jpeg,.webp" size-limit="≤ 20MB" placeholder="数字人形象图片" />

    <div class="section-title">③ 背景模型图</div>
    <UploadZone v-model="form.background_image" accept=".png,.jpg,.jpeg,.webp" size-limit="≤ 20MB" placeholder="视频场景背景图片" />

    <div class="section-title">④ TTS 配音音色</div>
    <el-select v-model="form.tts_choice" placeholder="选择配音音色" style="width: 100%">
      <el-option v-for="o in ttsOptions" :key="o.alias" :label="`${o.provider} · ${o.label}`" :value="o.alias" />
    </el-select>

    <div style="margin-top: 28px; text-align: center">
      <el-button type="primary" size="large" :loading="creating" @click="create">
        生成视频（可先只传 PPT，缺失要素后续弹出补齐）
      </el-button>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import UploadZone from '../components/UploadZone.vue'
import { api } from '../api'

const router = useRouter()
const form = reactive({ ppt_path: '', persona_image: '', background_image: '', tts_choice: '' })
const ttsOptions = ref([])
const creating = ref(false)
const rememberTts = ref('')

onMounted(async () => {
  const tts = await api.ttsOptions()
  ttsOptions.value = tts.data.data.options
  // 长期记忆回填（§9.1：上次使用的 TTS 提示沿用）
  const prefs = await api.preferences()
  rememberTts.value = prefs.data.data.preferences?.last_tts_choice || ''
})

function applyRemembered() {
  form.tts_choice = rememberTts.value
  rememberTts.value = ''
}

async function create() {
  if (!form.ppt_path) {
    ElMessage.warning('请至少上传 PPT (PPT 为必传要素)')
    return
  }
  creating.value = true
  try {
    const task = await createTaskApi()
    ElMessage.success(`任务 ${task.task_id} 已创建`)
    router.push({ name: 'progress', params: { taskId: task.task_id } })
  } catch (e) {
    if (e.code === 'MISSING_INPUT') {
      ElMessage.warning(`要素无效：${(e.data?.reasons ? Object.values(e.data.reasons) : e.message).join('；')}`)
    } else {
      ElMessage.error(e.message || '创建任务失败')
    }
  } finally {
    creating.value = false
  }
}

async function createTaskApi() {
  const payload = {
    ppt_path: form.ppt_path || undefined,
    persona_image: form.persona_image || undefined,
    background_image: form.background_image || undefined,
    tts_choice: form.tts_choice || undefined,
  }
  const { data } = await api.createTask(payload)
  return data.data
}
</script>
