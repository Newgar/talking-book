<template>
  <div class="page-container">
    <el-row :gutter="16" v-loading="statsLoading">
      <el-col v-for="card in statCards" :key="card.label" :xs="12" :sm="12" :lg="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-card__label">{{ card.label }}</div>
          <div class="stat-card__value">{{ card.value }}</div>
          <div class="stat-card__sub">{{ card.sub }}</div>
        </el-card>
      </el-col>
    </el-row>

    <el-alert
      v-if="statsError"
      :title="`用量统计加载失败：${statsError}`"
      type="error"
      show-icon
      :closable="false"
    />

    <div v-if="typeStats.length" class="type-bar">
      <span class="text-13px text-[var(--el-text-color-secondary)]">类型分布</span>
      <el-tag
        v-for="item in typeStats"
        :key="item.type"
        :type="typeTagType(item.type)"
        effect="plain"
      >
        {{ item.label }} · {{ formatInt(item.calls) }} 次 /
        {{ formatInt(item.points) }} 积分
      </el-tag>
    </div>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
    />

    <el-card shadow="never" class="page-card">
      <div class="filter-bar">
        <span class="filter-bar__label">用户</span>
        <el-select
          v-model="userId"
          placeholder="全部用户"
          clearable
          filterable
          class="w-220px"
        >
          <el-option
            v-for="user in users"
            :key="user.id"
            :label="`${user.nickname}（#${user.id}）`"
            :value="user.id"
          />
        </el-select>

        <span class="filter-bar__label">类型</span>
        <el-select v-model="usageType" placeholder="全部类型" class="w-140px">
          <el-option label="全部类型" value="" />
          <el-option
            v-for="item in USAGE_TYPE_OPTIONS"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>

        <span class="filter-bar__label">日期</span>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          unlink-panels
          class="w-260px"
        />

        <div class="filter-bar__actions">
          <el-button type="primary" :loading="loading" @click="applyFilter">查询</el-button>
          <el-button @click="resetFilter">重置</el-button>
          <el-button :loading="loading || statsLoading" @click="refresh">刷新</el-button>
        </div>
      </div>

      <div class="usage-summary">
        <span>当前筛选：{{ formatInt(summary.calls) }} 次</span>
        <span>{{ formatInt(summary.points) }} 积分</span>
        <span>成本 {{ formatSummaryYuan(summary.cost_yuan) }} 元</span>
        <span>
          Tokens {{ formatInt(summary.prompt_tokens) }} / {{ formatInt(summary.completion_tokens) }}
        </span>
      </div>

      <el-table
        v-loading="loading"
        :data="entries"
        stripe
        empty-text="暂无用量记录"
        height="100%"
      >
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column label="用户" min-width="160">
          <template #default="{ row }">{{ userLabel(row.user_id) }}</template>
        </el-table-column>
        <el-table-column label="类型" width="110">
          <template #default="{ row }">
            <el-tag :type="typeTagType(row.type || row.modality)" effect="plain">
              {{ row.type_label || typeLabel(row.type || row.modality) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="数量" width="110" align="right">
          <template #default="{ row }">
            {{ formatQty(row.qty) }}
            <span class="cell-sub">{{ unitLabel(row.unit) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="单价（元）" width="120" align="right">
          <template #default="{ row }">
            <span class="mono">{{ formatYuan(row.price_yuan) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="扣积分" width="96" align="right">
          <template #default="{ row }">{{ formatInt(row.points) }}</template>
        </el-table-column>
        <el-table-column label="成本（元）" width="120" align="right">
          <template #default="{ row }">
            <span class="mono">{{ formatYuan(row.cost_yuan) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="Tokens（输入 / 输出）" width="180" align="right">
          <template #default="{ row }">
            {{ formatInt(row.prompt_tokens) }} / {{ formatInt(row.completion_tokens) }}
          </template>
        </el-table-column>
        <el-table-column label="任务 ID" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono">{{ row.task_id || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" min-width="170">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100, 200]"
          layout="sizes, prev, pager, next, jumper"
          background
          @current-change="loadUsage"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { fetchUsage, fetchUsageStats, fetchUsers } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type {
  AdminUser,
  UsageEntry,
  UsageStat,
  UsageSummary,
} from "@/api/admin/types";

defineOptions({ name: "Usage" });

const entries = ref<UsageEntry[]>([]);
const users = ref<AdminUser[]>([]);
const stats = ref<UsageStat[]>([]);
const summary = ref<UsageSummary>({
  calls: 0,
  points: 0,
  cost_yuan: 0,
  cost_points: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
});
const loading = ref(false);
const statsLoading = ref(false);
const loadError = ref("");
const statsError = ref("");

const userId = ref<number | null>(null);
const usageType = ref("");
const dateRange = ref<[string, string] | null>(null);
const page = ref(1);
const pageSize = ref(50);
const total = ref(0);

const USAGE_TYPE_OPTIONS = [
  { value: "text", label: "文本生成", tag: "primary" },
  { value: "image", label: "图片生成", tag: "success" },
  { value: "audio", label: "音频生成", tag: "warning" },
  { value: "voice", label: "音色生成", tag: "info" },
] as const;

function typeLabel(value?: string | null): string {
  if (!value) return "—";
  // 兼容旧数据的 modality 取值：tts 对应「音频生成」
  if (value === "tts") return "音频生成";
  return USAGE_TYPE_OPTIONS.find((item) => item.value === value)?.label ?? value;
}

function typeTagType(value?: string | null): "primary" | "success" | "warning" | "info" {
  if (value === "tts") return "warning";
  return (
    USAGE_TYPE_OPTIONS.find((item) => item.value === value)?.tag ?? "info"
  );
}

const statsTotals = computed(() =>
  stats.value.reduce(
    (acc, item) => {
      acc.calls += item.calls ?? 0;
      acc.points += item.points ?? 0;
      acc.promptTokens += item.prompt_tokens ?? 0;
      acc.completionTokens += item.completion_tokens ?? 0;
      return acc;
    },
    { calls: 0, points: 0, promptTokens: 0, completionTokens: 0 },
  ),
);

const activeDays = computed(() => new Set(stats.value.map((item) => item.date)).size);

const statCards = computed(() => [
  {
    label: "近 7 天调用",
    value: formatInt(statsTotals.value.calls),
    sub: `覆盖 ${activeDays.value} 天`,
  },
  {
    label: "消耗积分",
    value: formatInt(statsTotals.value.points),
    sub: "按实际结算统计",
  },
  {
    label: "输入 Tokens",
    value: formatInt(statsTotals.value.promptTokens),
    sub: "prompt tokens",
  },
  {
    label: "输出 Tokens",
    value: formatInt(statsTotals.value.completionTokens),
    sub: "completion tokens",
  },
]);

const typeStats = computed(() => {
  const grouped = new Map<string, { label: string; calls: number; points: number }>();
  stats.value.forEach((item) => {
    const type = item.type || item.modality || "";
    const current = grouped.get(type) ?? {
      label: item.type_label || typeLabel(type),
      calls: 0,
      points: 0,
    };
    current.calls += item.calls ?? 0;
    current.points += item.points ?? 0;
    grouped.set(type, current);
  });
  return [...grouped.entries()].map(([type, data]) => ({ type, ...data }));
});

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN");
}

function formatQty(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

const UNIT_LABELS: Record<string, string> = {
  image: "张",
  mtoken: "M token",
  second: "秒",
};

function unitLabel(unit?: string | null): string {
  if (!unit) return "";
  return UNIT_LABELS[unit] ?? unit;
}

function formatYuan(value?: number | null): string {
  const number = Number(value ?? 0);
  return number ? number.toFixed(4) : "—";
}

/** 汇总条无数据时显示 0，而非占位符。 */
function formatSummaryYuan(value?: number | null): string {
  const number = Number(value ?? 0);
  return number ? number.toFixed(4) : "0";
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
    const result = await fetchUsers({ limit: 200, offset: 0 });
    users.value = result.items;
  } catch {
    users.value = [];
  }
}

async function loadStats(): Promise<void> {
  statsLoading.value = true;
  statsError.value = "";
  try {
    stats.value = await fetchUsageStats(7);
  } catch (error) {
    stats.value = [];
    statsError.value = errorMessage(error);
  } finally {
    statsLoading.value = false;
  }
}

async function loadUsage(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    const result = await fetchUsage({
      userId: userId.value,
      type: usageType.value,
      from: dateRange.value?.[0],
      to: dateRange.value?.[1],
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    });
    entries.value = result.items;
    total.value = result.total;
    summary.value = result.summary;
  } catch (error) {
    entries.value = [];
    total.value = 0;
    summary.value = {
      calls: 0,
      points: 0,
      cost_yuan: 0,
      cost_points: 0,
      prompt_tokens: 0,
      completion_tokens: 0,
    };
    loadError.value = `用量明细加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

function applyFilter(): void {
  page.value = 1;
  void loadUsage();
}

function resetFilter(): void {
  userId.value = null;
  usageType.value = "";
  dateRange.value = null;
  applyFilter();
}

function handleSizeChange(size: number): void {
  pageSize.value = size;
  page.value = 1;
  void loadUsage();
}

async function refresh(): Promise<void> {
  await Promise.all([loadUsers(), loadStats(), loadUsage()]);
}

onMounted(refresh);
</script>

<style lang="scss" scoped>
.stat-card {
  margin-bottom: 16px;
  border-radius: var(--card-radius);

  &__label {
    font-size: 13px;
    color: var(--el-text-color-secondary);
  }

  &__value {
    margin-top: 10px;
    font-size: 26px;
    font-weight: 700;
    line-height: 1.2;
    color: var(--el-text-color-primary);
  }

  &__sub {
    margin-top: 6px;
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
}

.usage-summary {
  display: flex;
  flex-shrink: 0;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: center;
  padding-bottom: 12px;
  margin-bottom: 12px;
  font-size: 13px;
  color: var(--el-text-color-secondary);

  > * {
    flex: 0 0 auto;
  }
}

.type-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
</style>
