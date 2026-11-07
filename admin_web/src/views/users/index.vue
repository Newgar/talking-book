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
          placeholder="昵称 / 标签 / 设备号"
          clearable
          class="w-240px"
          @keyup.enter="applyFilter"
          @clear="applyFilter"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>

        <span class="filter-bar__label">角色</span>
        <el-select v-model="role" placeholder="全部角色" class="w-140px">
          <el-option label="全部角色" value="" />
          <el-option label="用户" value="user" />
          <el-option label="管理员" value="admin" />
        </el-select>

        <div class="filter-bar__actions">
          <el-button type="primary" :loading="loading" @click="applyFilter">查询</el-button>
          <el-button @click="resetFilter">重置</el-button>
          <el-button :loading="loading" @click="refresh">刷新</el-button>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="users"
        stripe
        empty-text="暂无用户数据"
        height="100%"
      >
        <el-table-column prop="id" label="ID" width="72" />
        <el-table-column prop="user_id" label="用户ID" min-width="190">
          <template #default="{ row }">
            <span class="mono">{{ row.user_id || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="昵称" min-width="150">
          <template #default="{ row }">
            <div class="user-cell">
              <el-avatar :size="26">{{ (row.nickname || "用").slice(0, 1) }}</el-avatar>
              <span>{{ row.nickname || `用户 #${row.id}` }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="角色" width="96">
          <template #default="{ row }">
            <el-tag :type="row.role === 'admin' ? 'danger' : 'info'" effect="plain">
              {{ row.role === "admin" ? "管理员" : "用户" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="积分余额" width="110" align="right">
          <template #default="{ row }">
            <span class="font-600">{{ formatInt(row.points_balance) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="new-api 令牌" width="130" align="center">
          <template #default="{ row }">
            <span class="mono">{{ row.newapi_token_id ?? "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="累计用量" width="160">
          <template #default="{ row }">
            <span>{{ formatInt(row.usage_total_points) }} 积分</span>
            <span class="cell-sub"> / {{ formatInt(row.usage_total_calls) }} 次</span>
          </template>
        </el-table-column>
        <el-table-column label="设备" min-width="150">
          <template #default="{ row }">
            <el-tag v-if="deviceLabel(row as AdminUser)" type="success" effect="plain">
              {{ deviceLabel(row as AdminUser) }}
            </el-tag>
            <el-tag v-else type="info" effect="plain">未绑定</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="170">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openAdjust(row as AdminUser)">调整积分</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="sizes, prev, pager, next, jumper"
          background
          @current-change="loadUsers"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="`调整积分 · ${current?.nickname ?? ''}`"
      width="460px"
      destroy-on-close
    >
      <el-form label-width="86px">
        <el-form-item label="当前积分">
          <span class="font-600">{{ formatInt(current?.points_balance) }}</span>
        </el-form-item>
        <el-form-item label="调整数量" required>
          <el-input-number
            v-model="form.amount"
            :step="10"
            :precision="0"
            :min="-1000000"
            :max="1000000"
          />
          <span class="form-hint">正数增加，负数扣减</span>
        </el-form-item>
        <el-form-item label="备注" required>
          <el-input
            v-model="form.note"
            type="textarea"
            :rows="3"
            maxlength="200"
            show-word-limit
            placeholder="例如：活动赠送 / 人工补扣"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="submitting" @click="submitAdjust">
            确认调整
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { Search } from "@element-plus/icons-vue";
import { adjustUserPoints, fetchUsers } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { AdminUser } from "@/api/admin/types";

defineOptions({ name: "Users" });

const users = ref<AdminUser[]>([]);
const loading = ref(false);
const loadError = ref("");
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const keyword = ref("");
const role = ref("");

const dialogVisible = ref(false);
const submitting = ref(false);
const current = ref<AdminUser | null>(null);
const form = reactive({ amount: 0, note: "" });

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN");
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}

function deviceLabel(user: AdminUser): string {
  return user.device_id_masked ?? user.device_id ?? "";
}

async function loadUsers(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    const result = await fetchUsers({
      keyword: keyword.value.trim(),
      role: role.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    });
    users.value = result.items;
    total.value = result.total;
  } catch (error) {
    users.value = [];
    total.value = 0;
    loadError.value = `用户列表加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

function applyFilter(): void {
  page.value = 1;
  void loadUsers();
}

function resetFilter(): void {
  keyword.value = "";
  role.value = "";
  applyFilter();
}

function refresh(): void {
  void loadUsers();
}

function handleSizeChange(size: number): void {
  pageSize.value = size;
  page.value = 1;
  void loadUsers();
}

function openAdjust(user: AdminUser): void {
  current.value = user;
  form.amount = 0;
  form.note = "";
  dialogVisible.value = true;
}

async function submitAdjust(): Promise<void> {
  if (!current.value) return;
  if (!Number.isInteger(form.amount) || form.amount === 0) {
    ElMessage.warning("请输入非零整数积分（正数增加，负数扣减）");
    return;
  }
  if (!form.note.trim()) {
    ElMessage.warning("请填写调整备注");
    return;
  }

  submitting.value = true;
  try {
    await adjustUserPoints(current.value.id, form.amount, form.note.trim());
    ElMessage.success("积分已调整");
    dialogVisible.value = false;
    await loadUsers();
  } catch (error) {
    ElMessage.error(errorMessage(error));
  } finally {
    submitting.value = false;
  }
}

onMounted(loadUsers);
</script>

<style lang="scss" scoped>
.user-cell {
  display: flex;
  gap: 8px;
  align-items: center;
}

.form-hint {
  margin-left: 10px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
