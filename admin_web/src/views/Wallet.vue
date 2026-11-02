<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { fetchUsers, fetchWallet } from '../api/admin'
import { errorMessage } from '../api/client'
import type { AdminUser, WalletTxn } from '../types'

const entries = ref<WalletTxn[]>([])
const users = ref<AdminUser[]>([])
const loading = ref(false)
const loadError = ref('')

const userId = ref<number | null>(null)
const page = ref(1)
const pageSize = 50
const total = ref(0)

const TYPE_LABELS: Record<string, string> = {
  recharge: '充值',
  consume: '消费',
  adjust: '调整',
  reserve: '预扣',
  refund: '退款',
  settle: '结算',
}

function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? type
}

function typeTagType(type: string): 'success' | 'warning' | 'info' | 'danger' {
  if (type === 'recharge') return 'success'
  if (type === 'consume') return 'danger'
  if (type === 'adjust') return 'warning'
  return 'info'
}

async function loadUsers(): Promise<void> {
  try {
    users.value = await fetchUsers()
  } catch {
    users.value = []
  }
}

async function loadWallet(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const result = await fetchWallet({
      userId: userId.value,
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
    })
    entries.value = result.items
    total.value = result.total
  } catch (error) {
    loadError.value = errorMessage(error)
    entries.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function applyFilter(): void {
  page.value = 1
  void loadWallet()
}

function resetFilter(): void {
  userId.value = null
  applyFilter()
}

async function refresh(): Promise<void> {
  await Promise.all([loadUsers(), loadWallet()])
}

function userLabel(id: number): string {
  const user = users.value.find((item) => item.id === id)
  return user ? `${user.nickname}（#${user.id}）` : `用户 #${id}`
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

onMounted(refresh)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>钱包流水</h2>
        <p>用户积分账户的充值、消费与人工调整记录。</p>
      </div>
      <el-button :loading="loading" @click="refresh">刷新</el-button>
    </div>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
      class="page-alert"
    />

    <el-card shadow="never">
      <div class="filter-bar">
        <span class="filter-label">用户</span>
        <el-select
          v-model="userId"
          placeholder="全部用户"
          clearable
          filterable
          style="width: 240px"
          @change="applyFilter"
        >
          <el-option
            v-for="user in users"
            :key="user.id"
            :label="`${user.nickname}（#${user.id}）`"
            :value="user.id"
          />
        </el-select>
        <el-button @click="resetFilter">重置</el-button>
        <span class="filter-total">共 {{ total }} 条</span>
      </div>

      <el-table v-loading="loading" :data="entries" stripe empty-text="暂无钱包流水">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="用户" min-width="170">
          <template #default="{ row }">{{ userLabel(row.user_id) }}</template>
        </el-table-column>
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <el-tag :type="typeTagType(row.type)" effect="plain">{{ typeLabel(row.type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="变动积分" width="110" align="right">
          <template #default="{ row }">
            <span :class="row.amount_points >= 0 ? 'amount-positive' : 'amount-negative'">
              {{ row.amount_points > 0 ? `+${row.amount_points}` : row.amount_points }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="points_after" label="变动后积分" width="120" align="right" />
        <el-table-column prop="note" label="备注" min-width="200">
          <template #default="{ row }">{{ row.note ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="关联任务" min-width="160">
          <template #default="{ row }">
            <span class="mono">{{ row.ref_task_id ?? '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" min-width="180">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
      </el-table>

      <div v-if="total > pageSize" class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          layout="total, prev, pager, next"
          background
          @current-change="loadWallet"
        />
      </div>
    </el-card>
  </div>
</template>
