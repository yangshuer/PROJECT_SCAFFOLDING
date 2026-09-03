import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('../views/Login.vue') },
    { path: '/', name: 'todos', component: () => import('../views/TodoList.vue') },
    { path: '/mine', name: 'mine', component: () => import('../views/MinePage.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

// 路由守卫：
// - 受保护页：isAuthenticated 且 ensureValidToken() 通过（token 临过期先刷新）才放行，
//   否则跳登录并带 redirect，登录后回原页。
// - 登录页：已登录且 token 有效 → 直接回跳 redirect 目标页/首页，
//   避免「没退出却被要求重新登录」；refresh 也失败时照常留在登录页。
router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (to.name === 'login') {
    if (auth.isAuthenticated && (await auth.ensureValidToken())) {
      return (to.query.redirect as string) || { name: 'todos' }
    }
    return
  }
  if (auth.isAuthenticated && (await auth.ensureValidToken())) {
    return
  }
  return { name: 'login', query: { redirect: to.fullPath } }
})

export default router
