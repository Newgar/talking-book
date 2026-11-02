<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchUsage, fetchUsageStats, fetchUsers } from '../api/admin'
import { errorMessage } from '../api/client'
import type { AdminUser, UsageEntry, UsageStat } from '../types'

const entries = ref<UsageEntry[]>([])
const users = ref<AdminUser[]>([])
const stats = ref<UsageStat[]>([])
const loading = ref(false)
const statsLoading = ref(false)
const loadError = ref('')
const statsError = ref('')

const userId = ref<number | null>(null)
const modality = ref('')
const dateRange = ref<[string, string] | null>(null)
const page = ref(1)
const pageSize = 50
const total = ref(0)

const MODALITY_OPTIONS = [
  { value: 'text', label: '文本' },
  { value: 'image', label: '图片' },
  { value: 'tts', label: '语音' },
]

function modalityLabel(value: string): string {
  return MODALITY_OPTIONS.find((item) => item.value === value)?.label ?? value
}

function modalityTagType(value: string): 'primary' | 'success' | 'warning' | 'info' {
  if (value === 'text') return 'primary'
  if (value === 'image') return 'success'
  if (value === 'tts') return 'warning'
  return 'info'
}

const statsTotals = computed(() => {
  return stats.value.reduce(
    (acc, item) => {
      acc.calls += item.calls ?? 0
      acc.points += item.points ?? 0
      acc.promptTokens += item.prompt_tokens ?? 0
      acc.completionTokens += item.completion_tokens ?? 0
      return acc
    },
    { calls: 0, points: 0, promptTokens: 0, completionTokens: 0 },
  )
})

const activeDays = computed(() => new Set(stats.value.map((item) => item.date)).size)

const modalityStats = computed(() => {
  const grouped = new Map<string, { calls: number; points: number }>()
  for (const item of stats.value) {
    const current = grouped.get(item.modality) ?? { calls: 0, points: 0 }
    current.calls += item.calls ?? 0
    current.points += item.points ?? 0
    grouped.set(item.modality, current)
  }
  return Array.from(grouped.entries()).map(([value, data]) => ({
    modality: value,
    label: modalityLabel(value),
    ...data,
  }))
})

async function loadUsers(): Promise<void> {
  try {
    users.value = await fetchUsers()
  } catch {
    users.value = []
  }
}

async function loadStats(): Promise<void> {
  statsLoading.value = true
  statsError.value = ''
  try {
    stats.value = await fetchUsageStats(7)
  } catch (error) {
    statsError.value = errorMessage(error)
    stats.value = []
  } finally {
    statsLoading.value = false
  }
}

async function loadUsage(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const result = await fetchUsage({
      userId: userId.value,
      modality: modality.value,
      from: dateRange.value?.[0],
      to: dateRange.value?.[1],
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
  void loadUsage()
}

function resetFilter(): void {
  userId.value = null
  modality.value = ''
  dateRange.value = null
  applyFilter()
}

async function refresh(): Promise<void> {
  await Promise.all([loadUsers(), loadStats(), loadUsage()])
}

function userLabel(id: number): string {
  const user = users.value.find((item) => item.id === id)
  return user ? `${user.nickname}（#${user.id}）` : `用户 #${id}`
}

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString('zh-CN')
}

function formatQty(value?: number | null): string {
  return Number(value ?? 0).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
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
        <h2>用量统计</h2>
        <p>查看近 7 天 AI 调用汇总，并按用户、模态与时间筛选明细。</p>
      </div>
      <el-button :loading="loading || statsLoading" @click="refresh">刷新</el-button>
    </div>

    <el-alert
      v-if="statsError"
      :title="`用量统计加载失败：${statsError}`"
      type="error"
      show-icon
      :closable="false"
      class="page-alert"
    />

    <el-row v-loading="statsLoading" :gutter="16" class="stats-row">
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">近 7 天调用</div>
          <div class="stat-value">{{ formatInt(statsTotals.calls) }}<span class="stat-unit">次</span></div>
          <div class="stat-sub">覆盖 {{ activeDays }} 天</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">消耗积分</div>
          <div class="stat-value">{{ formatInt(statsTotals.points) }}</div>
          <div class="stat-sub">按实际结算统计</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">输入 Tokens</div>
          <div class="stat-value">{{ formatInt(statsTotals.promptTokens) }}</div>
          <div class="stat-sub">prompt tokens</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">输出 Tokens</div>
          <div class="stat-value">{{ formatInt(statsTotals.completionTokens) }}</div>
          <div class="stat-sub">completion tokens</div>
        </el-card>
      </el-col>
    </el-row>

    <div v-if="modalityStats.length" class="stats-modalities">
      <span class="filter-label">模态分布</span>
      <el-tag
        v-for="item in modalityStats"
        :key="item.modality"
        :type="modalityTagType(item.modality)"
        effect="plain"
      >
        {{ item.label }} · {{ item.calls }} 次 / {{ item.points }} 积分
      </el-tag>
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
          style="width: 220px"
          @change="applyFilter"
        >
          <el-option
            v-for="user in users"
            :key="user.id"
            :label="`${user.nickname}（#${user.id}）`"
            :value="user.id"
          />
        </el-select>

        <span class="filter-label">模态</span>
        <el-select
          v-model="modality"
          placeholder="全部模态"
          clearable
          style="width: 150px"
          @change="applyFilter"
        >
          <el-option
            v-for="item in MODALITY_OPTIONS"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>

        <span class="filter-label">时间</span>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          unlink-panels
          style="width: 260px"
          @change="applyFilter"
        />

        <el-button type="primary" @click="applyFilter">查询</el-button>
        <el-button @click="resetFilter">重置</el-button>
        <span class="filter-total">共 {{ total }} 条</span>
      </div>

      <el-table v-loading="loading" :data="entries" stripe empty-text="暂无用量记录">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="用户" min-width="170">
          <template #default="{ row }">{{ userLabel(row.user_id) }}</template>
        </el-table-column>
        <el-table-column label="模态" width="90">
          <template #default="{ row }">
            <el-tag :type="modalityTagType(row.modality)" effect="plain">
              {{ modalityLabel(row.modality) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="模型" min-width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.model || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数量" width="100" align="right">
          <template #default="{ row }">{{ formatQty(row.qty) }}</template>
        </el-table-column>
        <el-table-column label="积分" width="100" align="right">
          <template #default="{ row }">{{ formatInt(row.points) }}</template>
        </el-table-column>
        <el-table-column label="Tokens" width="150" align="right">
          <template #default="{ row }">
            {{ formatInt(row.prompt_tokens) }} / {{ formatInt(row.completion_tokens) }}
            <span class="cell-sub stat-block">输入 / 输出</span>
          </template>
        </el-table-column>
        <el-table-column label="任务 ID" min-width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.task_id ?? '—' }}</span>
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
          @current-change="loadUsage"
        />
      </div>
    </el-card>
  </div>
</template>
