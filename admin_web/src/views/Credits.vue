<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { asList, errorMessage, request } from '../api/client'
import type { LedgerEntry } from '../types'

const entries = ref<LedgerEntry[]>([])
const loading = ref(false)
const loadError = ref('')

const KIND_LABELS: Record<string, string> = {
  reserve: '预扣',
  settle: '结算',
  refund: '退款',
  recharge: '充值',
  admin: '后台调整',
  adjust: '后台调整',
}

function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind
}

function kindTagType(kind: string): 'warning' | 'success' | 'info' | 'primary' {
  if (kind === 'reserve') return 'warning'
  if (kind === 'settle') return 'primary'
  if (kind === 'refund') return 'success'
  return 'info'
}

async function loadLedger(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<unknown>('/admin/ledger')
    entries.value = asList<LedgerEntry>(data, 'items')
  } catch (error) {
    loadError.value = errorMessage(error)
    entries.value = []
  } finally {
    loading.value = false
  }
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

onMounted(loadLedger)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>积分流水</h2>
        <p>仅追加的积分变动记录，最近 50 条。</p>
      </div>
      <el-button :loading="loading" @click="loadLedger">刷新</el-button>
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
      <el-table v-loading="loading" :data="entries" stripe empty-text="暂无积分流水">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="用户" min-width="150">
          <template #default="{ row }">
            {{ row.email ?? `用户 #${row.user_id}` }}
          </template>
        </el-table-column>
        <el-table-column label="类型" width="110">
          <template #default="{ row }">
            <el-tag :type="kindTagType(row.kind)" effect="plain">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="变动" width="110" align="right">
          <template #default="{ row }">
            <span :class="row.amount >= 0 ? 'amount-positive' : 'amount-negative'">
              {{ row.amount > 0 ? `+${row.amount}` : row.amount }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="balance_after" label="变动后余额" width="120" align="right" />
        <el-table-column prop="reason" label="原因" min-width="180" />
        <el-table-column prop="task_id" label="任务 ID" min-width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.task_id ?? '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" min-width="180">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>
