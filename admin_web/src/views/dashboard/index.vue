<template>
  <div class="page-container dashboard">
    <div class="dashboard__hero">
      <div>
        <h2 class="dashboard__title">运营概览</h2>
        <p class="dashboard__desc">用户规模、积分余额与近 7 天 AI 调用情况。</p>
      </div>
      <el-button :loading="loading" @click="loadAll">刷新数据</el-button>
    </div>

    <el-alert
      v-if="errorText"
      :title="errorText"
      type="error"
      show-icon
      :closable="false"
    />

    <el-row :gutter="16" v-loading="loading">
      <el-col v-for="card in cards" :key="card.label" :xs="24" :sm="12" :lg="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-card__top">
            <span class="stat-card__label">{{ card.label }}</span>
            <span class="stat-card__icon" :class="card.icon" />
          </div>
          <div class="stat-card__value">{{ card.value }}</div>
          <div class="stat-card__sub">{{ card.sub }}</div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16">
      <el-col :xs="24" :lg="14">
        <el-card shadow="never" class="panel">
          <template #header>
            <div class="panel__header">
              <span>近 7 天用量趋势</span>
              <span class="panel__tip">按天汇总（积分 / 调用）</span>
            </div>
          </template>

          <el-table :data="dailyStats" stripe empty-text="暂无用量数据" max-height="360">
            <el-table-column prop="date" label="日期" min-width="120" />
            <el-table-column prop="calls" label="调用次数" width="110" align="right" />
            <el-table-column prop="points" label="消耗积分" width="110" align="right" />
            <el-table-column label="输入 Tokens" width="130" align="right">
              <template #default="{ row }">{{ formatInt(row.prompt_tokens) }}</template>
            </el-table-column>
            <el-table-column label="输出 Tokens" width="130" align="right">
              <template #default="{ row }">{{ formatInt(row.completion_tokens) }}</template>
            </el-table-column>
            <el-table-column label="模态" min-width="150">
              <template #default="{ row }">
                <el-tag v-for="item in row.modalities" :key="item" size="small" class="mr-1">
                  {{ item }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>

      <el-col :xs="24" :lg="10">
        <el-card shadow="never" class="panel">
          <template #header>
            <div class="panel__header">
              <span>快捷入口</span>
            </div>
          </template>

          <div class="quick-links">
            <button
              v-for="link in quickLinks"
              :key="link.path"
              type="button"
              class="quick-link"
              @click="router.push(link.path)"
            >
              <span class="quick-link__icon" :class="link.icon" />
              <span class="quick-link__body">
                <span class="quick-link__title">{{ link.title }}</span>
                <span class="quick-link__desc">{{ link.desc }}</span>
              </span>
              <el-icon><ArrowRight /></el-icon>
            </button>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ArrowRight } from "@element-plus/icons-vue";
import { fetchUsageStats, fetchUsers } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { UsageStat } from "@/api/admin/types";

defineOptions({ name: "Dashboard" });

const router = useRouter();

const loading = ref(false);
const errorText = ref("");
const userTotal = ref(0);
const totalPoints = ref(0);
const stats = ref<UsageStat[]>([]);

const today = new Date().toISOString().slice(0, 10);

const todayStats = computed(() => stats.value.filter((item) => item.date === today));

const todayPoints = computed(() =>
  todayStats.value.reduce((sum, item) => sum + (item.points ?? 0), 0),
);
const todayCalls = computed(() =>
  todayStats.value.reduce((sum, item) => sum + (item.calls ?? 0), 0),
);

const cards = computed(() => [
  {
    label: "用户总数",
    value: formatInt(userTotal.value),
    sub: "含管理员与设备开户用户",
    icon: "i-svg:group",
  },
  {
    label: "总积分余额",
    value: formatInt(totalPoints.value),
    sub: "全部用户当前积分合计",
    icon: "i-svg:table",
  },
  {
    label: "今日用量",
    value: formatInt(todayPoints.value),
    sub: "今日消耗积分",
    icon: "i-svg:monitor",
  },
  {
    label: "今日调用",
    value: formatInt(todayCalls.value),
    sub: "今日 AI 调用次数",
    icon: "i-svg:api",
  },
]);

/** 按日期合并 stats，便于趋势表展示 */
const dailyStats = computed(() => {
  const grouped = new Map<
    string,
    UsageStat & { modalities: string[] }
  >();

  stats.value.forEach((item) => {
    const current =
      grouped.get(item.date) ??
      ({
        date: item.date,
        modality: "",
        calls: 0,
        points: 0,
        prompt_tokens: 0,
        completion_tokens: 0,
        modalities: [],
      } as UsageStat & { modalities: string[] });

    current.calls += item.calls ?? 0;
    current.points += item.points ?? 0;
    current.prompt_tokens += item.prompt_tokens ?? 0;
    current.completion_tokens += item.completion_tokens ?? 0;
    if (item.modality && !current.modalities.includes(item.modality)) {
      current.modalities.push(item.modality);
    }
    grouped.set(item.date, current);
  });

  return [...grouped.values()].sort((a, b) => (a.date < b.date ? 1 : -1));
});

const quickLinks = [
  { title: "用户管理", desc: "查看用户并调整积分", path: "/users", icon: "i-svg:group" },
  { title: "钱包流水", desc: "核对充值、消费与调整", path: "/wallet", icon: "i-svg:table" },
  { title: "用量统计", desc: "按用户、模态与时间筛选", path: "/usage", icon: "i-svg:monitor" },
  { title: "价格设置", desc: "维护各计费项单价", path: "/prices", icon: "i-svg:setting" },
  { title: "模板列表", desc: "查看云端模板版本", path: "/templates", icon: "i-svg:document" },
];

function formatInt(value?: number | null): string {
  return Number(value ?? 0).toLocaleString("zh-CN");
}

async function loadAll(): Promise<void> {
  loading.value = true;
  errorText.value = "";

  const [usersResult, statsResult] = await Promise.allSettled([
    fetchUsers({ limit: 200, offset: 0 }),
    fetchUsageStats(7),
  ]);

  if (usersResult.status === "fulfilled") {
    userTotal.value = usersResult.value.total;
    totalPoints.value = usersResult.value.items.reduce(
      (sum, user) => sum + (user.points_balance ?? 0),
      0,
    );
  } else {
    userTotal.value = 0;
    totalPoints.value = 0;
    errorText.value = `用户数据加载失败：${errorMessage(usersResult.reason)}`;
  }

  if (statsResult.status === "fulfilled") {
    stats.value = statsResult.value;
  } else {
    stats.value = [];
    errorText.value = errorText.value
      ? `${errorText.value}；用量数据加载失败：${errorMessage(statsResult.reason)}`
      : `用量数据加载失败：${errorMessage(statsResult.reason)}`;
  }

  loading.value = false;
}

onMounted(loadAll);
</script>

<style lang="scss" scoped>
.dashboard {
  &__hero {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    align-items: center;
    justify-content: space-between;
  }

  &__title {
    margin: 0;
    font-size: 20px;
    font-weight: 700;
    color: var(--el-text-color-primary);
  }

  &__desc {
    margin: 6px 0 0;
    font-size: 13px;
    color: var(--el-text-color-secondary);
  }
}

.stat-card {
  margin-bottom: 16px;
  border-radius: var(--card-radius);

  &__top {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  &__label {
    font-size: 13px;
    color: var(--el-text-color-secondary);
  }

  &__icon {
    width: 18px;
    height: 18px;
    color: var(--el-color-primary);
  }

  &__value {
    margin-top: 12px;
    font-size: 28px;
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

.panel {
  margin-bottom: 16px;
  border-radius: var(--card-radius);

  &__header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-weight: 600;
  }

  &__tip {
    font-size: 12px;
    font-weight: 400;
    color: var(--el-text-color-secondary);
  }
}

.quick-links {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.quick-link {
  display: flex;
  gap: 12px;
  align-items: center;
  width: 100%;
  padding: 12px 14px;
  text-align: left;
  cursor: pointer;
  background: var(--el-fill-color-lighter);
  border: 1px solid transparent;
  border-radius: 10px;
  transition:
    background 0.16s,
    border-color 0.16s;

  &:hover {
    background: var(--el-color-primary-light-9);
    border-color: var(--el-color-primary-light-7);
  }

  &__icon {
    flex-shrink: 0;
    width: 20px;
    height: 20px;
    color: var(--el-color-primary);
  }

  &__body {
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }

  &__title {
    font-size: 14px;
    font-weight: 600;
    color: var(--el-text-color-primary);
  }

  &__desc {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
}
</style>
