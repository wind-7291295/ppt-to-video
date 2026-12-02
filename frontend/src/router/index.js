import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', name: 'create', component: () => import('../views/CreateView.vue') },
  { path: '/progress/:taskId', name: 'progress', component: () => import('../views/ProgressView.vue'), props: true },
  { path: '/history', name: 'history', component: () => import('../views/HistoryView.vue') },
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
