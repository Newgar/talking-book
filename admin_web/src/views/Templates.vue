<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { asList, errorMessage, request } from '../api/client'
import type { TemplateMeta } from '../types'

const templates = ref<TemplateMeta[]>([])
const loading = ref(false)
const loadError = ref('')

async function loadTemplates(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<unknown>('/admin/templates')
    templates.value = asList<TemplateMeta>(data, 'items')
  } catch (error) {
    loadError.value = errorMessage(error)
    templates.value = []
  } finally {
    loading.value = false
  }
}

function shortHash(value?: string | null): string {
  if (!value) return '—'
  return value.length > 16 ? `${value.slice(0, 16)}…` : value
}

onMounted(loadTemplates)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>模板列表</h2>
        <p>云端登记的模板版本与校验信息。</p>
      </div>
      <el-button :loading="loading" @click="loadTemplates">刷新</el-button>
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
      <el-table v-loading="loading" :data="templates" stripe empty-text="暂无模板数据">
        <el-table-column prop="id" label="模板 ID" min-width="180">
          <template #default="{ row }"><span class="mono">{{ row.id }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="180" />
        <el-table-column prop="version" label="版本" width="90" align="right" />
        <el-table-column prop="kind" label="类型" width="120">
          <template #default="{ row }">
            <el-tag type="info" effect="plain">{{ row.kind ?? 'docx' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="SHA256" min-width="200">
          <template #default="{ row }">
            <el-tooltip v-if="row.sha256" :content="row.sha256" placement="top">
              <span class="mono">{{ shortHash(row.sha256) }}</span>
            </el-tooltip>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.active === false ? 'info' : 'success'" effect="plain">
              {{ row.active === false ? '停用' : '启用' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>
