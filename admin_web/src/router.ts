import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from './api/client'
import Login from './views/Login.vue'
import Users from './views/Users.vue'
import Wallet from './views/Wallet.vue'
import Usage from './views/Usage.vue'
import Prices from './views/Prices.vue'
import Templates from './views/Templates.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/users' },
    { path: '/login', name: 'login', component: Login, meta: { title: '登录' } },
    { path: '/users', name: 'users', component: Users, meta: { title: '用户管理' } },
    { path: '/wallet', name: 'wallet', component: Wallet, meta: { title: '钱包流水' } },
    { path: '/usage', name: 'usage', component: Usage, meta: { title: '用量统计' } },
    { path: '/credits', redirect: '/wallet' },
    { path: '/prices', name: 'prices', component: Prices, meta: { title: '价目表' } },
    { path: '/templates', name: 'templates', component: Templates, meta: { title: '模板列表' } },
    { path: '/:pathMatch(.*)*', redirect: '/users' },
  ],
})

router.beforeEach((to) => {
  const token = getToken()
  if (to.path !== '/login' && !token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path === '/login' && token) {
    return { path: '/users' }
  }
  return true
})
