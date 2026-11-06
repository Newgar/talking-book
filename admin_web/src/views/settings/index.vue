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
        <span class="filter-bar__label">
          这里的比例与成本价用于计费换算，保存后立即生效；余额本身始终是积分，不会因比例变化而改动。
        </span>
        <div class="filter-bar__actions">
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
        </div>
      </div>

      <el-form v-loading="loading" label-width="160px" class="settings-form">
        <el-divider content-position="left">积分与计价</el-divider>

        <el-form-item label="积分比例">
          <el-input-number
            v-model="form.points_per_yuan"
            :min="1"
            :max="1000000"
            :precision="0"
            :step="1"
            controls-position="right"
          />
          <span class="form-hint">1 元 = {{ form.points_per_yuan }} 积分</span>
        </el-form-item>

        <el-form-item label="语音成本价">
          <el-input-number
            v-model="form.audio_cost_yuan_per_second"
            :min="0"
            :max="100"
            :precision="5"
            :step="0.001"
            controls-position="right"
          />
          <span class="form-hint">元/秒（豆包刊例 1 元/分钟 ≈ 0.01667）</span>
        </el-form-item>

        <el-divider content-position="left">语音服务</el-divider>

        <el-form-item label="最大并发">
          <el-input-number
            v-model="form.audio_concurrency"
            :min="1"
            :max="64"
            :precision="0"
            :step="1"
            controls-position="right"
          />
          <span class="form-hint">同时在飞的语音请求数，默认 5；超出会排队</span>
        </el-form-item>

        <el-form-item label="最小计费秒数">
          <el-input-number
            v-model="form.audio_min_seconds"
            :min="0"
            :max="120"
            :precision="2"
            :step="0.5"
            controls-position="right"
          />
          <span class="form-hint">短音频的最低计费时长</span>
        </el-form-item>

        <el-divider content-position="left">图片服务</el-divider>

        <el-form-item label="最大并发">
          <el-input-number
            v-model="form.image_concurrency"
            :min="1"
            :max="64"
            :precision="0"
            :step="1"
            controls-position="right"
          />
          <span class="form-hint">同时在飞的生图请求数，默认 3</span>
        </el-form-item>

        <el-divider content-position="left">音色与百炼</el-divider>

        <el-form-item label="音色创建单价">
          <el-input-number
            v-model="form.voice_create_cost_yuan"
            :min="0"
            :max="100"
            :precision="4"
            :step="0.01"
            controls-position="right"
          />
          <span class="form-hint">元/个，默认 0.01；按参考音频去重后只收一次</span>
        </el-form-item>

        <el-form-item label="百炼输入价">
          <el-input-number
            v-model="form.bailian_tts_input_yuan_per_mtoken"
            :min="0"
            :max="100000"
            :precision="3"
            :step="0.1"
            controls-position="right"
          />
          <span class="form-hint">元/百万 token，默认 1.5（仅成本核算）</span>
        </el-form-item>

        <el-form-item label="百炼输出价">
          <el-input-number
            v-model="form.bailian_tts_output_yuan_per_mtoken"
            :min="0"
            :max="100000"
            :precision="3"
            :step="0.1"
            controls-position="right"
          />
          <span class="form-hint">元/百万 token，默认 12（仅成本核算）</span>
        </el-form-item>

        <el-alert
          v-if="ratioChanged"
          type="warning"
          show-icon
          :closable="false"
          title="积分比例即将变更"
          :description="ratioWarning"
        />
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { fetchSettings, saveSettings } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { SystemSettings } from "@/api/admin/types";

defineOptions({ name: "Settings" });

const loading = ref(false);
const saving = ref(false);
const loadError = ref("");
const origin = ref<SystemSettings | null>(null);
const form = reactive<SystemSettings>({
  points_per_yuan: 100,
  audio_cost_yuan_per_second: 0.01667,
  audio_concurrency: 5,
  audio_min_seconds: 2,
  image_concurrency: 3,
  voice_create_cost_yuan: 0.01,
  bailian_tts_input_yuan_per_mtoken: 1.5,
  bailian_tts_output_yuan_per_mtoken: 12,
});

const ratioChanged = computed(
  () => origin.value !== null && form.points_per_yuan !== origin.value.points_per_yuan,
);

const ratioWarning = computed(() => {
  const before = origin.value?.points_per_yuan ?? 0;
  const after = form.points_per_yuan;
  if (!before || !after) return "";
  const factor = after / before;
  const effect =
    factor > 1
      ? `同样 1 元的消费将扣更多积分，用户余额的元价值约为原来的 ${(100 / factor).toFixed(1)}%`
      : `同样 1 元的消费将扣更少积分，用户余额的元价值约为原来的 ${(100 / factor).toFixed(1)}%`;
  return `从 ${before} 调整为 ${after}：${effect}。已发生的历史账单不受影响。`;
});

async function load(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    const settings = await fetchSettings();
    Object.assign(form, settings);
    origin.value = { ...settings };
  } catch (error) {
    loadError.value = `系统设置加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

async function submit(): Promise<void> {
  if (ratioChanged.value) {
    const before = origin.value?.points_per_yuan ?? 0;
    try {
      await ElMessageBox.confirm(
        `积分比例将从 ${before} 改为 ${form.points_per_yuan}。\n\n` +
          `现有用户余额不会变化，但每 1 元的实际扣费会按新比例计算，等于余额的元价值随之改变。\n` +
          `确定修改吗？`,
        "确认修改积分比例",
        { type: "warning", confirmButtonText: "确定修改", cancelButtonText: "取消" },
      );
    } catch {
      return;
    }
  }

  saving.value = true;
  try {
    const settings = await saveSettings({
      points_per_yuan: form.points_per_yuan,
      audio_cost_yuan_per_second: form.audio_cost_yuan_per_second,
      audio_concurrency: form.audio_concurrency,
      audio_min_seconds: form.audio_min_seconds,
      image_concurrency: form.image_concurrency,
      voice_create_cost_yuan: form.voice_create_cost_yuan,
      bailian_tts_input_yuan_per_mtoken: form.bailian_tts_input_yuan_per_mtoken,
      bailian_tts_output_yuan_per_mtoken: form.bailian_tts_output_yuan_per_mtoken,
    });
    Object.assign(form, settings);
    origin.value = { ...settings };
    ElMessage.success("设置已保存");
  } catch (error) {
    ElMessage.error(`保存失败：${errorMessage(error)}`);
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<style scoped>
.settings-form {
  max-width: 720px;
}
.form-hint {
  margin-left: 12px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
