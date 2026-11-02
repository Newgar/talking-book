<template>
  <div class="page-container">
    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
    />

    <el-card shadow="never" class="page-card">
      <div class="filter-bar">
        <span class="filter-bar__label">关键字</span>
        <el-input
          v-model="keyword"
          placeholder="模板 ID / 名称"
          clearable
          class="w-240px"
          @keyup.enter="applyFilter"
          @clear="applyFilter"
        />

        <span class="filter-bar__label">类型</span>
        <el-select v-model="kind" placeholder="全部类型" class="w-140px">
          <el-option label="全部类型" value="" />
          <el-option v-for="item in kindOptions" :key="item" :label="item" :value="item" />
        </el-select>

        <div class="filter-bar__actions">
          <el-button type="primary" :loading="loading" @click="applyFilter">查询</el-button>
          <el-button @click="resetFilter">重置</el-button>
          <el-button :loading="loading" @click="refresh">刷新</el-button>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="pagedTemplates"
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

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="filteredTemplates.length"
          :page-sizes="[10, 20, 50, 100]"
          layout="sizes, prev, pager, next, jumper"
          background
          @size-change="handleSizeChange"
        />
      </div>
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
const keyword = ref("");
const kind = ref("");
const page = ref(1);
const pageSize = ref(20);

const kindOptions = computed(() => {
  const kinds = new Set(
    templates.value
      .map((item) => item.kind)
      .filter((item): item is string => Boolean(item)),
  );
  return kinds.size ? [...kinds] : ["docx", "book"];
});

const filteredTemplates = computed(() => {
  const text = keyword.value.trim().toLowerCase();
  return templates.value.filter((item) => {
    if (kind.value && (item.kind || "docx") !== kind.value) return false;
    if (!text) return true;
    return [item.id, item.name].some((value) => value.toLowerCase().includes(text));
  });
});

const pagedTemplates = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return filteredTemplates.value.slice(start, start + pageSize.value);
});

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

function applyFilter(): void {
  page.value = 1;
}

function resetFilter(): void {
  keyword.value = "";
  kind.value = "";
  page.value = 1;
}

async function refresh(): Promise<void> {
  await loadTemplates();
}

function handleSizeChange(size: number): void {
  pageSize.value = size;
  page.value = 1;
}

onMounted(loadTemplates);
</script>
