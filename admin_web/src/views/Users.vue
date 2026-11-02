<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { asList, errorMessage, request } from '../api/client'
import type { AdminUser } from '../types'

const users = ref<AdminUser[]>([])
const loading = ref(false)
const loadError = ref('')

const dialogVisible = ref(false)
const submitting = ref(false)
const current = ref<AdminUser | null>(null)
const form = reactive({
  amount: 0,
  reason: '',
})

async function loadUsers(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<unknown>('/admin/users')
    users.value = asList<AdminUser>(data, 'users')
  } catch (error) {
    loadError.value = errorMessage(error)
    users.value = []
  } finally {
    loading.value = false
  }
}

function openAdjust(user: AdminUser): void {
  current.value = user
  form.amount = 0
  form.reason = ''
  dialogVisible.value = true
}

async function submitAdjust(): Promise<void> {
  if (!current.value) return
  if (!Number.isInteger(form.amount) || form.amount === 0) {
    ElMessage.warning('请输入非零整数积分（正数增加，负数扣减）')
    return
  }
  if (!form.reason.trim()) {
    ElMessage.warning('请填写调整原因')
    return
  }

  submitting.value = true
  try {
    await request(`/admin/users/${current.value.id}/credits`, {
      method: 'POST',
      body: JSON.stringify({ amount: form.amount, reason: form.reason.trim() }),
    })
    ElMessage.success('积分已调整')
    dialogVisible.value = false
    await loadUsers()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    submitting.value = false
  }
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

onMounted(loadUsers)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>用户管理</h2>
        <p>查看注册用户，并按需增减积分余额。</p>
      </div>
      <el-button :loading="loading" @click="loadUsers">刷新</el-button>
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
      <el-table v-loading="loading" :data="users" stripe empty-text="暂无用户数据">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column prop="email" label="邮箱" min-width="200" />
        <el-table-column prop="role" label="角色" width="110">
          <template #default="{ row }">
            <el-tag :type="row.role === 'admin' ? 'danger' : 'info'">{{ row.role }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="balance" label="积分余额" width="110" align="right" />
        <el-table-column label="绑定机器" width="110">
          <template #default="{ row }">
            <el-tag :type="row.machine_hash ? 'success' : 'info'" effect="plain">
              {{ row.machine_hash ? '已绑定' : '未绑定' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="180">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openAdjust(row)">调整积分</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" :title="`调整积分 · ${current?.email ?? ''}`" width="440px">
      <el-form label-width="84px">
        <el-form-item label="当前余额">
          <span>{{ current?.balance ?? '—' }}</span>
        </el-form-item>
        <el-form-item label="调整值" required>
          <el-input-number
            v-model="form.amount"
            :step="10"
            :precision="0"
            :min="-1000000"
            :max="1000000"
          />
          <span class="form-hint">正数增加，负数扣减</span>
        </el-form-item>
        <el-form-item label="原因" required>
          <el-input
            v-model="form.reason"
            type="textarea"
            :rows="3"
            maxlength="200"
            show-word-limit
            placeholder="例如：活动赠送 / 人工补扣"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitAdjust">确认调整</el-button>
      </template>
    </el-dialog>
  </div>
</template>
