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
        <span class="filter-bar__label">价目表按计费项维护，保存后立即生效。</span>
        <div class="filter-bar__actions">
          <el-button :loading="loading" @click="refresh">刷新</el-button>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="prices"
        stripe
        empty-text="暂无价格配置"
        height="100%"
      >
        <el-table-column label="计费项" min-width="160">
          <template #default="{ row }">
            <span class="font-600">{{ kindLabel(row.kind) }}</span>
            <span class="cell-sub mono">（{{ row.kind }}）</span>
          </template>
        </el-table-column>
        <el-table-column label="单位" width="140">
          <template #default="{ row }">
            <span class="mono">{{ row.unit }}</span>
          </template>
        </el-table-column>
        <el-table-column label="单价（积分）" width="140" align="right">
          <template #default="{ row }">{{ formatInt(row.unit_price) }}</template>
        </el-table-column>
        <el-table-column label="启用" width="110" align="center">
          <template #default="{ row }">
            <el-switch
              :model-value="row.active"
              :loading="savingKind === row.kind"
              @change="(value: string | number | boolean) => toggleActive(row as PriceConfig, value)"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row as PriceConfig)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="编辑价格" width="440px" destroy-on-close>
      <el-form label-width="96px">
        <el-form-item label="计费项">
          <span class="font-600">{{ kindLabel(form.kind) }}</span>
          <span class="cell-sub mono ml-1">（{{ form.kind }}）</span>
        </el-form-item>
        <el-form-item label="单位">
          <el-input v-model="form.unit" maxlength="20" placeholder="例如：page / 次 / 千字" />
        </el-form-item>
        <el-form-item label="单价（积分）">
          <el-input-number v-model="form.unit_price" :min="0" :max="100000" :precision="0" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="submitting" @click="submitEdit">保存</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { fetchPrices, savePrice } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { PriceConfig, PriceInput } from "@/api/admin/types";

defineOptions({ name: "Prices" });

const KIND_LABELS: Record<string, string> = {
  outline: "大纲",
  image: "生图",
  tts: "配音",
  prompt: "提示词",
};

const prices = ref<PriceConfig[]>([]);
const loading = ref(false);
const loadError = ref("");
const savingKind = ref<string | null>(null);
const dialogVisible = ref(false);
const submitting = ref(false);
const form = reactive<PriceInput>({
  kind: "",
  unit: "page",
  unit_price: 0,
  active: true,
});

function kindLabel(kindValue: string): string {
  return KIND_LABELS[kindValue] ?? kindValue;
}

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN");
}

async function loadPrices(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    prices.value = await fetchPrices();
  } catch (error) {
    prices.value = [];
    loadError.value = `价格列表加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

function refresh(): void {
  void loadPrices();
}

async function persist(payload: PriceInput, successText: string): Promise<boolean> {
  try {
    await savePrice(payload);
    ElMessage.success(successText);
    await loadPrices();
    return true;
  } catch (error) {
    ElMessage.error(`保存失败：${errorMessage(error)}`);
    return false;
  }
}

async function toggleActive(row: PriceConfig, value: string | number | boolean): Promise<void> {
  savingKind.value = row.kind;
  try {
    await persist(
      {
        kind: row.kind,
        unit: row.unit,
        unit_price: row.unit_price,
        active: Boolean(value),
      },
      value ? "已启用该计费项" : "已停用该计费项",
    );
  } finally {
    savingKind.value = null;
  }
}

function openEdit(row: PriceConfig): void {
  form.kind = row.kind;
  form.unit = row.unit;
  form.unit_price = row.unit_price;
  form.active = row.active;
  dialogVisible.value = true;
}

async function submitEdit(): Promise<void> {
  if (!form.kind) return;
  if (!form.unit.trim()) {
    ElMessage.warning("请填写计费单位");
    return;
  }
  if (!Number.isInteger(form.unit_price) || form.unit_price < 0) {
    ElMessage.warning("单价必须为不小于 0 的整数积分");
    return;
  }

  submitting.value = true;
  try {
    const ok = await persist(
      {
        kind: form.kind,
        unit: form.unit.trim(),
        unit_price: form.unit_price,
        active: form.active,
      },
      "价格已保存",
    );
    if (ok) dialogVisible.value = false;
  } finally {
    submitting.value = false;
  }
}

onMounted(loadPrices);
</script>
