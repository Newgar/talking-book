<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { asList, errorMessage, request } from '../api/client'
import type { Price } from '../types'

const prices = ref<Price[]>([])
const loading = ref(false)
const loadError = ref('')

const dialogVisible = ref(false)
const submitting = ref(false)
const form = reactive({
  kind: 'image',
  unit: 'page',
  unit_price: 1,
  active: true,
})

const KIND_OPTIONS = [
  { value: 'outline', label: '大纲' },
  { value: 'text', label: '文案' },
  { value: 'image', label: '图片' },
  { value: 'tts', label: '语音' },
]

function kindLabel(kind: string): string {
  return KIND_OPTIONS.find((item) => item.value === kind)?.label ?? kind
}

async function loadPrices(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<unknown>('/admin/prices')
    prices.value = asList<Price>(data, 'items')
  } catch (error) {
    loadError.value = errorMessage(error)
    prices.value = []
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  form.kind = 'image'
  form.unit = 'page'
  form.unit_price = 1
  form.active = true
  dialogVisible.value = true
}

async function submitCreate(): Promise<void> {
  if (!form.kind.trim() || !form.unit.trim()) {
    ElMessage.warning('请填写类型和计费单位')
    return
  }
  if (!(form.unit_price >= 0)) {
    ElMessage.warning('单价不能为负数')
    return
  }

  submitting.value = true
  try {
    await request('/admin/prices', {
      method: 'POST',
      body: JSON.stringify({
        kind: form.kind.trim(),
        unit: form.unit.trim(),
        unit_price: form.unit_price,
        active: form.active,
      }),
    })
    ElMessage.success('价目已新增')
    dialogVisible.value = false
    await loadPrices()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    submitting.value = false
  }
}

onMounted(loadPrices)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>价目表</h2>
        <p>配置各能力类型的计费单位与单价（积分）。</p>
      </div>
      <div>
        <el-button :loading="loading" @click="loadPrices">刷新</el-button>
        <el-button type="primary" @click="openCreate">新增价目</el-button>
      </div>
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
      <el-table v-loading="loading" :data="prices" stripe empty-text="暂无价目数据">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="类型" width="140">
          <template #default="{ row }">
            <el-tag type="primary" effect="plain">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="kind" label="标识" width="140">
          <template #default="{ row }"><span class="mono">{{ row.kind }}</span></template>
        </el-table-column>
        <el-table-column prop="unit" label="计费单位" width="140" />
        <el-table-column prop="unit_price" label="单价（积分）" width="140" align="right" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.active ? 'success' : 'info'" effect="plain">
              {{ row.active ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="新增价目" width="440px">
      <el-form label-width="100px">
        <el-form-item label="类型" required>
          <el-select v-model="form.kind" filterable allow-create default-first-option style="width: 100%">
            <el-option
              v-for="item in KIND_OPTIONS"
              :key="item.value"
              :label="`${item.label}（${item.value}）`"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="计费单位" required>
          <el-input v-model="form.unit" placeholder="例如：page / 1k_tokens / minute" />
        </el-form-item>
        <el-form-item label="单价" required>
          <el-input-number v-model="form.unit_price" :min="0" :precision="2" :step="0.5" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
