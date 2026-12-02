import { defineStore } from 'pinia'
import { api } from '../api'

/** 任务状态管理（§4.4 状态机 ↔ UI 映射，§9.3） */
export const useTaskStore = defineStore('task', {
  state: () => ({
    current: null,        // GET /api/tasks/{id} 的 data
    status: '',           // PENDING/RUNNING/WAITING_INPUT/DEGRADED/SUCCEEDED/FAILED/CANCELLED/EXPIRED
    missing: [],
    reasons: {},
    progress: 0,
    node: '',
    log: [],              // SSE 事件日志
    degraded: false,
    videoUrl: '',
  }),

  actions: {
    setTask(task) {
      this.current = task
      this.status = task?.status || ''
      this.missing = task?.missing || []
      this.reasons = task?.error ? { error: task.error } : {}
      this.progress = task?.progress ?? 0
      this.node = task?.current_node || ''
      this.degraded = !!task?.degraded
      this.videoUrl = task?.video_url || ''
    },
    async createTask(payload) {
      const { data } = await api.createTask(payload)
      return data.data
    },
    async refresh(taskId) {
      const { data } = await api.getTask(taskId)
      this.setTask(data.data)
      return data.data
    },
    async resume(taskId, fix) {
      const { data } = await api.resumeTask(taskId, fix)
      this.setTask(data.data)
    },
    async cancel(taskId) {
      await api.cancelTask(taskId)
      this.status = 'CANCELLED'
    },
    async retry(taskId) {
      const { data } = await api.retryTask(taskId)
      return data.data
    },
    pushEvent(ev, payload) {
      this.log = [...this.log.slice(-49), { ev, payload, t: new Date().toLocaleTimeString() }]
      if (ev === 'waiting_input' && payload?.missing) {
        this.missing = payload.missing
        this.reasons = payload.reasons || {}
        this.status = 'WAITING_INPUT'
      } else if (ev === 'progress' && typeof payload?.progress === 'number') {
        this.progress = payload.progress
        this.node = payload.node || this.node
      } else if (ev === 'success') {
        this.status = payload?.degraded ? 'DEGRADED' : 'SUCCEEDED'
        this.degraded = !!payload?.degraded
        this.videoUrl = payload?.video_url || this.videoUrl
        this.progress = 100
      } else if (ev === 'failed') {
        this.status = 'FAILED'
        this.reasons = { error: payload?.error }
      } else if (ev === 'cancelled') {
        this.status = 'CANCELLED'
      }
    },
  },
})
