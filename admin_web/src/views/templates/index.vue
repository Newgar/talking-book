<template>
  <div class="page-container">
    <div class="page-toolbar">
      <div class="page-toolbar__left">
        <span class="text-13px text-[var(--el-text-color-secondary)]">
          云端登记的模板版本与校验信息
        </span>
      </div>
      <div class="page-toolbar__right">
        <el-button :loading="loading" @click="loadTemplates">刷新</el-button>
      </div>
    </div>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
    />

    <el-card shadow="never" class="page-content">
      <el-table
        v-loading="loading"
        :data="templates"
        stripe
        empty-text="暂无模板数据"
        height="100%"
      >
        <el-table-column prop="id" label="模板 ID" min-width="180">
          <template #default="{ row }">
            <span class="mono">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="180" show-overflow-tooltip />
        <el-table-column prop="version" label="版本" width="90" align="right">
          <template #default="{ row }">v{{ row.version }}</template>
        </el-table-column>
        <el-table-column label="类型" width="110">
          <template #default="{ row }">
            <el-tag type="info" effect="plain">{{ row.kind || "docx" }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="SHA256" min-width="220">
          <template #default="{ row }">
            <el-tooltip v-if="row.sha256" :content="row.sha256" placement="top">
              <span class="mono">{{ shortHash(row.sha256) }}</span>
            </el-tooltip>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.active === false ? 'info' : 'success'" effect="plain">
              {{ row.active === false ? "停用" : "启用" }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>

      <div />
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { fetchTemplates } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { TemplateMeta } from "@/api/admin/types";

defineOptions({ name: "Templates" });

const templates = ref<TemplateMeta[]>([]);
const loading = ref(false);
const loadError = ref("");

function shortHash(value?: string | null): string {
  if (!value) return "—";
  return value.length > 16 ? `${value.slice(0, 16)}…` : value;
}

async function loadTemplates(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    templates.value = await fetchTemplates();
  } catch (error) {
    templates.value = [];
    loadError.value = `模板列表加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

onMounted(loadTemplates);
</script>
