<template>
  <div class="page-card">
    <h2 style="margin: 0 0 16px">任务进度 <span class="mono" style="color:#909399;font-size:14px">{{ taskId }}</span></h2>

    <el-tag :type="statusTagType" size="large">{{ statusLabel }}</el-tag>
    <el-tag v-if="store.degraded" type="warning" size="large" style="margin-left: 8px">部分片段静态兜底</el-tag>

    <div style="margin: 20px 0 8px">
      <StepBar :node="store.node" />
    </div>
    <el-progress :percentage="store.progress * 100" :status="progressStatus" style="margin: 14px 0" />

    <el-timeline v-if="store.log.length" style="margin-top: 20px">
      <el-timeline-item v-for="(item, i) in store.log" :key="i" :timestamp="item.t" size="small">
        <b class="mono">{{ item.ev }}</b>&nbsp;<span>{{ JSON.stringify(item.payload) }}</span>
      </el-timeline-item>
    </el-timeline>

    <!-- 完成：播放器 + 下载（§9.1 任务进度页） -->
    <template v-if="['SUCCEEDED', 'DEGRADED'].includes(store.status) && store.videoUrl">
      <el-alert v-if="store.degraded" type="warning" :closable="false" style="margin: 14px 0"
        title="部分视频片段生成失败，已使用「静态背景图 + 配音」兜底，成片仍可下载" />
      <video :src="store.videoUrl" controls style="width: 100%; border-radius: 8px; background: #000" />
      <div style="margin-top: 14px; text-align: center">
        <el-button type="primary" tag="a" :href="store.videoUrl" download>⬇ 下载成片</el-button>
      </div>
    </template>

    <!-- 失败：错误 + 重试（§9.3） -->
    <template v-if="store.status === 'FAILED'">
      <el-alert type="error" :closable="false" :title="store.reasons?.error || '任务失败'" style="margin: 14px 0" />
      <el-button type="primary" @click="retry">重试（重建任务）</el-button>
    </template>

    <!-- 可操作区域 -->
    <div v-if="['PENDING','RUNNING','WAITING_INPUT'].includes(store.status)" style="margin-top: 16px">
      <el-button type="danger" plain @click="cancel">取消任务</el-button>
    </div>

    <HitlDialog
      :visible="store.status === 'WAITING_INPUT'"
      :task-id="taskId"
      :missing="store.missing"
      :reasons="store.reasons"
      @update:visible="() => {}"
      @submitted="onSubmitted"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import StepBar from '../components/StepBar.vue'
import HitlDialog from '../components/HitlDialog.vue'
import { watchTaskEvents } from '../api/sse'
import { api } from '../api'
import { useTaskStore } from '../store/task'

const props = defineProps({ taskId: { type: String, required: true } })
const store = useTaskStore()

let es = null

onMounted(async () => {
  await store.refresh(props.taskId)
  // SSE 实时进度（§9.2 时序），断线 EventSource 自动重连
  es = watchTaskEvents(props.taskId, {
    onEvent: (ev, data) => store.pushEvent(ev, data),
    onDone: () => { window._esDone = true },
  })
})

onUnmounted(() => es?.close())

const statusLabel = computed(() => ({
  PENDING: '等待调度',
  RUNNING: '处理中',
  WAITING_INPUT: '等待补齐要素',
  DEGRADED: '已完成（含降级段）',
  SUCCEEDED: '已完成',
  FAILED: '失败',
  CANCELLED: '已取消',
  EXPIRED: '已过期',
}[store.status] || store.status || '加载中'))

const statusTagType = computed(() => ({
  PENDING: 'info', RUNNING: 'primary', WAITING_INPUT: 'warning',
  DEGRADED: 'warning', SUCCEEDED: 'success', FAILED: 'danger',
  CANCELLED: 'info', EXPIRED: 'info',
}[store.status] || 'info'))

const progressStatus = computed(() =>
  store.status === 'SUCCEEDED' ? 'success' : store.status === 'FAILED' ? 'exception' : undefined,
)

async function cancel() {
  await store.cancel(props.taskId)
  es?.close()
  ElMessage.info('任务已取消')
}

async function retry() {
  // FAILED → POST retry 重建新任务（§8.1：FAILED → PENDING）
  const task = await store.retry(props.taskId)
  if (task?.task_id) {
    ElMessage.success('已重建任务')
    window.location.href = `/progress/${task.task_id}`
  }
}

async function onSubmitted() {
  await store.refresh(props.taskId)
}
</script>
