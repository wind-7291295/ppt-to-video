import axios from 'axios'

/** 统一 HTTP 客户端（§8.4：X-Session-Id / X-User-Id 会话隔离，统一响应体 {code,message,data}） */
const http = axios.create({ baseURL: '/api', timeout: 120000 })

http.interceptors.request.use((cfg) => {
  cfg.headers['X-Session-Id'] = localStorage.getItem('session_id') || 's_anon'
  cfg.headers['X-User-Id'] = localStorage.getItem('user_id') || 'u_local'
  return cfg
})

http.interceptors.response.use(
  (resp) => resp,
  (error) => {
    if (error.response) {
      const body = error.response.data || {}
      const e = new Error(body.message || `请求失败 (${error.response.status})`)
      e.code = body.code
      e.data = body.data
      return Promise.reject(e)
    }
    return Promise.reject(error)
  },
)

export const api = {
  upload(file) {
    const fd = new FormData()
    fd.append('file', file)
    return http.post('/upload', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  ttsOptions: () => http.get('/tts/options'),
  createTask(payload) {
    return http.post('/tasks', payload)
  },
  getTask: (id) => http.get(`/tasks/${id}`),
  resumeTask: (id, fix) => http.post(`/tasks/${id}/resume`, fix),
  cancelTask: (id) => http.post(`/tasks/${id}/cancel`),
  retryTask: (id) => http.post(`/tasks/${id}/retry`),
  videoUrl: (id) => `/api/tasks/${id}/video`,
  preferences: () => http.get('/me/preferences'),
  clearPreferences: () => http.delete('/me/preferences'),
}
