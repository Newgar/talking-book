<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from './stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const isLoginPage = computed(() => route.path === '/login')

const menus = [
  { path: '/users', label: '用户管理' },
  { path: '/wallet', label: '钱包流水' },
  { path: '/usage', label: '用量统计' },
  { path: '/prices', label: '价目表' },
  { path: '/templates', label: '模板列表' },
]

function logout(): void {
  auth.logout()
  void router.replace('/login')
}
</script>

<template>
  <router-view v-if="isLoginPage" />

  <el-container v-else class="app-shell">
    <el-aside width="220px" class="app-aside">
      <div class="brand">
        <div class="brand-title">点读书</div>
        <div class="brand-sub">运营后台</div>
      </div>
      <el-menu :default-active="route.path" router class="app-menu">
        <el-menu-item v-for="item in menus" :key="item.path" :index="item.path">
          {{ item.label }}
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="app-header">
        <div class="header-title">{{ route.meta.title ?? '运营后台' }}</div>
        <div class="header-user">
          <el-tag type="success" effect="plain">{{ auth.user?.role ?? 'admin' }}</el-tag>
          <span class="header-email">{{ auth.user?.nickname ?? '管理员' }}</span>
          <el-button link type="primary" @click="logout">退出登录</el-button>
        </div>
      </el-header>

      <el-main class="app-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>
