<template>
  <div class="page-card">
    <div style="display: flex; justify-content: space-between; align-items: center">
      <h2 style="margin: 0">历史任务（长期记忆）</h2>
      <el-button size="small" plain @click="clearAll">清除长期记忆</el-button>
    </div>

    <el-empty v-if="!history.length" description="暂无历史任务" />
    <el-table v-else :data="history" style="margin-top: 16px">
      <el-table-column prop="created_at" label="创建时间" width="170" />
      <el-table-column prop="ppt_name" label="PPT" min-width="180" show-overflow-tooltip />
      <el-table-column prop="tts_choice" label="TTS" min-width="180" show-overflow-tooltip />
      <el-table-column prop="page_count" label="页数" width="70" align="center" />
      <el-table-column label="状态" width="110">
        <template #default="{ row }">
          <el-tag size="small" :type="row.status === 'SUCCEEDED' ? 'success' : row.status === 'DEGRADED' ? 'warning' : 'info'">
            {{ row.status }}{{ row.degraded ? '↓' : '' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="结果" min-width="130">
        <template #default="{ row }">
          <el-button v-if="row.video_url" size="small" type="primary" link @click="openVideo(row)">查看成片</el-button>
          <span v-else class="hint">—</span>
        </template>
      </el-table-column>
    </el-table>

    <div class="section-title">常用音色（tts_preferences）</div>
    <el-tag v-for="t in ttsPrefs" :key="`${t.provider}:${t.voice}`" style="margin-right: 8px">
      {{ t.provider }}:{{ t.voice }} × {{ t.use_count }}
    </el-tag>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const history = ref([])
const ttsPrefs = ref([])

onMounted(load)

async function load() {
  const { data } = await api.preferences()
  history.value = data.data.history || []
  ttsPrefs.value = data.data.tts_preferences || []
}

function openVideo(row) {
  // 查看成片：带回到创建页的参数由 create 页回填（§13.2 历史一键复用）
  window.open(row.video_url, '_blank')
}

async function clearAll() {
  await api.clearPreferences()
  ElMessage.success('长期记忆已清除')
  load()
}
</script>
