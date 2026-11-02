<template>
  <div class="page-container">
    <el-card shadow="never" class="page-search">
      <el-form inline @submit.prevent="applyFilter">
        <el-form-item label="用户">
          <el-select
            v-model="userId"
            placeholder="全部用户"
            clearable
            filterable
            class="w-240px"
            @change="applyFilter"
          >
            <el-option
              v-for="user in users"
              :key="user.id"
              :label="`${user.nickname}（#${user.id}）`"
              :value="user.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="applyFilter">查询</el-button>
          <el-button @click="resetFilter">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <div class="page-toolbar">
      <div class="page-toolbar__left">
        <span class="text-13px text-[var(--el-text-color-secondary)]">
          共 {{ total }} 条流水
        </span>
      </div>
      <div class="page-toolbar__right">
        <el-button :loading="loading" @click="refresh">刷新</el-button>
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
        :data="entries"
        stripe
        empty-text="暂无钱包流水"
        height="100%"
      >
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="用户" min-width="170">
          <template #default="{ row }">{{ userLabel(row.user_id) }}</template>
        </el-table-column>
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <el-tag :type="typeTagType(row.type)" effect="plain">
              {{ typeLabel(row.type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="变动积分" width="110" align="right">
          <template #default="{ row }">
            <span :class="row.amount_points >= 0 ? 'amount-positive' : 'amount-negative'">
              {{ row.amount_points > 0 ? `+${row.amount_points}` : row.amount_points }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="变动后积分" width="120" align="right">
          <template #default="{ row }">{{ formatInt(row.points_after) }}</template>
        </el-table-column>
        <el-table-column label="备注" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.note || "—" }}</template>
        </el-table-column>
        <el-table-column label="关联任务" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono">{{ row.ref_task_id || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" min-width="170">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
      </el-table>

      <div class="page-pagination">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100, 200]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="loadWallet"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { fetchUsers, fetchWallet } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { AdminUser, WalletTxn } from "@/api/admin/types";

defineOptions({ name: "Wallet" });

const entries = ref<WalletTxn[]>([]);
const users = ref<AdminUser[]>([]);
const loading = ref(false);
const loadError = ref("");
const userId = ref<number | null>(null);
const page = ref(1);
const pageSize = ref(50);
const total = ref(0);

const TYPE_LABELS: Record<string, string> = {
  recharge: "充值",
  consume: "消费",
  adjust: "调整",
  reserve: "预扣",
  refund: "退款",
  settle: "结算",
};

function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? type;
}

function typeTagType(type: string): "success" | "warning" | "info" | "danger" {
  if (type === "recharge") return "success";
  if (type === "consume") return "danger";
  if (type === "adjust") return "warning";
  return "info";
}

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN");
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}

function userLabel(id: number): string {
  const user = users.value.find((item) => item.id === id);
  return user ? `${user.nickname}（#${user.id}）` : `用户 #${id}`;
}

async function loadUsers(): Promise<void> {
  try {
    const result = await fetchUsers(200, 0);
    users.value = result.items;
  } catch {
    users.value = [];
  }
}

async function loadWallet(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    const result = await fetchWallet({
      userId: userId.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    });
    entries.value = result.items;
    total.value = result.total;
  } catch (error) {
    entries.value = [];
    total.value = 0;
    loadError.value = `钱包流水加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

function applyFilter(): void {
  page.value = 1;
  void loadWallet();
}

function resetFilter(): void {
  userId.value = null;
  applyFilter();
}

function handleSizeChange(size: number): void {
  pageSize.value = size;
  page.value = 1;
  void loadWallet();
}

async function refresh(): Promise<void> {
  await Promise.all([loadUsers(), loadWallet()]);
}

onMounted(refresh);
</script>

<style lang="scss" scoped>
.amount-positive {
  font-weight: 600;
  color: var(--el-color-success);
}

.amount-negative {
  font-weight: 600;
  color: var(--el-color-danger);
}
</style>
