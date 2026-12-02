import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

import App from './App.vue'
import router from './router'
import './styles/main.css'

// 会话标识（§8.4：X-Session-Id 隔离；长期记忆按 X-User-Id）
if (!localStorage.getItem('session_id')) {
  localStorage.setItem('session_id', `s_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`)
}
if (!localStorage.getItem('user_id')) {
  localStorage.setItem('user_id', 'u_local')
}

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')
