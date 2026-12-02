/** SSE 事件流封装（§8.3 / §9.3：EventSource 原生断线自动重连）。 */
export function watchTaskEvents(taskId, { onEvent, onDone }) {
  const es = new EventSource(`/api/tasks/${taskId}/events`)
  const terminal = ['success', 'failed', 'cancelled']

  for (const ev of ['connected', 'waiting_input', 'progress', 'success', 'failed', 'cancelled', 'error']) {
    es.addEventListener(ev, (e) => {
      let data = {}
      try {
        data = JSON.parse(e.data)
      } catch {
        data = { raw: e.data }
      }
      onEvent?.(ev, data)
      if (terminal.includes(ev)) {
        es.close()
        onDone?.(ev, data)
      }
    })
  }
  // 网络抖动时 EventSource 自动重连（服务端心跳保持连接）
  return es
}
