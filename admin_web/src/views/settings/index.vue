<template>
  <div class="page-container">
    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
    />

    <el-card shadow="never" class="page-card page-card--form">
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
        <el-tabs v-model="activeTab" class="settings-tabs">
          <el-tab-pane label="计价" name="billing">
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
          </el-tab-pane>

          <el-tab-pane label="模型" name="models">
            <el-divider content-position="left">new-api 连接</el-divider>

            <el-form-item label="new-api 地址">
              <el-input
                v-model="form.newapi_base_url"
                maxlength="500"
                style="width: 360px"
                placeholder="http://127.0.0.1:3000"
              />
              <span class="form-hint">模型校验、建用户令牌和查日志都走这个地址</span>
            </el-form-item>

            <el-form-item label="访问令牌">
              <el-input
                v-model="form.newapi_admin_token"
                type="password"
                show-password
                style="width: 360px"
                :placeholder="
                  form.newapi_admin_token_configured ? '已配置，留空不修改' : '未配置'
                "
              />
              <el-button
                v-if="form.newapi_admin_token_configured"
                link
                type="danger"
                @click="clearKey('newapi')"
              >
                清除
              </el-button>
            </el-form-item>

            <el-form-item label="管理员 ID">
              <el-input-number
                v-model="form.newapi_admin_user_id"
                :min="1"
                :max="2147483647"
                :precision="0"
                :step="1"
                controls-position="right"
              />
              <span class="form-hint">
                new-api 用户 ID，用于管理接口的 New-Api-User 头，通常是 1
              </span>
            </el-form-item>

            <p class="form-tip">保存时会向 new-api 校验模型名，找不到无法保存</p>

            <el-form-item label="文本模型">
              <el-input
                v-model="form.text_model"
                maxlength="200"
                style="width: 320px"
                placeholder="例如 gpt-4o-mini"
              />
              <span class="form-hint">用于大纲与提示词</span>
            </el-form-item>

            <el-form-item label="图片模型">
              <el-input
                v-model="form.image_model"
                maxlength="200"
                style="width: 320px"
                placeholder="例如 gpt-image-1"
              />
              <span class="form-hint">用于生图</span>
            </el-form-item>

            <el-alert
              v-if="modelMissing"
              type="warning"
              :closable="false"
              title="模型未配置"
              description="未配置时大纲或生图会直接报错，请填写后保存"
            />
          </el-tab-pane>

          <el-tab-pane label="语音" name="voice">
            <el-divider content-position="left">语音出口</el-divider>

            <el-form-item label="当前出口">
              <el-select v-model="form.tts_provider" style="width: 240px">
                <el-option label="不联网（mock）" value="mock" />
                <el-option label="豆包 Seed-Audio" value="doubao" />
                <el-option label="百炼 Qwen-Audio-TTS" value="bailian" />
                <el-option label="new-api 中转" value="newapi" />
              </el-select>
              <span class="form-hint">保存后立即生效，不需要重启服务</span>
            </el-form-item>

            <el-form-item label="豆包 API Key">
              <el-input
                v-model="form.doubao_api_key"
                type="password"
                show-password
                style="width: 320px"
                :placeholder="
                  form.doubao_api_key_configured ? '已配置，留空不修改' : '未配置'
                "
              />
              <el-button
                v-if="form.doubao_api_key_configured"
                link
                type="danger"
                @click="clearKey('doubao')"
              >
                清除
              </el-button>
            </el-form-item>

            <el-form-item label="百炼 API Key">
              <el-input
                v-model="form.bailian_api_key"
                type="password"
                show-password
                style="width: 320px"
                :placeholder="
                  form.bailian_api_key_configured ? '已配置，留空不修改' : '未配置'
                "
              />
              <el-button
                v-if="form.bailian_api_key_configured"
                link
                type="danger"
                @click="clearKey('bailian')"
              >
                清除
              </el-button>
            </el-form-item>

            <el-form-item label="百炼业务空间">
              <el-input
                v-model="form.bailian_workspace_id"
                maxlength="128"
                style="width: 320px"
                placeholder="llm-xxxx，可留空"
              />
            </el-form-item>

            <el-form-item label="百炼地域">
              <el-select v-model="form.bailian_region" style="width: 240px">
                <el-option label="华北2（北京）" value="beijing" />
                <el-option label="新加坡" value="singapore" />
              </el-select>
            </el-form-item>

            <el-form-item label="百炼模型">
              <span class="form-hint">qwen-audio-3.1-tts-flash（固定，不支持切换）</span>
            </el-form-item>

            <el-divider content-position="left">语音服务</el-divider>

            <el-form-item label="语音最大并发">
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
          </el-tab-pane>

          <el-tab-pane label="图片" name="image">
            <el-form-item label="图片最大并发">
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
          </el-tab-pane>
        </el-tabs>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { fetchSettings, saveSettings } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type {
  SystemSettings,
  SystemSettingsInput,
} from "@/api/admin/types";

defineOptions({ name: "Settings" });

const loading = ref(false);
const saving = ref(false);
const loadError = ref("");
const activeTab = ref<"billing" | "models" | "voice" | "image">("billing");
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
  tts_provider: "mock",
  doubao_api_key_configured: false,
  bailian_api_key_configured: false,
  bailian_workspace_id: "",
  bailian_region: "beijing",
  text_model: "",
  image_model: "",
  newapi_base_url: "",
  newapi_admin_token_configured: false,
  newapi_admin_user_id: 1,
  doubao_api_key: "",
  bailian_api_key: "",
  newapi_admin_token: "",
});

const clearDoubaoKey = ref(false);
const clearBailianKey = ref(false);
const clearNewapiToken = ref(false);

function clearKey(which: "doubao" | "bailian" | "newapi"): void {
  if (which === "doubao") {
    form.doubao_api_key = "";
    clearDoubaoKey.value = true;
  } else if (which === "bailian") {
    form.bailian_api_key = "";
    clearBailianKey.value = true;
  } else {
    form.newapi_admin_token = "";
    clearNewapiToken.value = true;
  }
}

function resetSecretFields(): void {
  form.doubao_api_key = "";
  form.bailian_api_key = "";
  form.newapi_admin_token = "";
  clearDoubaoKey.value = false;
  clearBailianKey.value = false;
  clearNewapiToken.value = false;
}

const modelMissing = computed(
  () => !form.text_model.trim() || !form.image_model.trim(),
);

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
    form.text_model = settings.text_model ?? "";
    form.image_model = settings.image_model ?? "";
    form.newapi_base_url = settings.newapi_base_url ?? "";
    form.newapi_admin_token_configured =
      settings.newapi_admin_token_configured ?? false;
    form.newapi_admin_user_id = settings.newapi_admin_user_id ?? 1;
    resetSecretFields();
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
    const payload: SystemSettingsInput = {
      points_per_yuan: form.points_per_yuan,
      audio_cost_yuan_per_second: form.audio_cost_yuan_per_second,
      audio_concurrency: form.audio_concurrency,
      audio_min_seconds: form.audio_min_seconds,
      image_concurrency: form.image_concurrency,
      voice_create_cost_yuan: form.voice_create_cost_yuan,
      bailian_tts_input_yuan_per_mtoken: form.bailian_tts_input_yuan_per_mtoken,
      bailian_tts_output_yuan_per_mtoken: form.bailian_tts_output_yuan_per_mtoken,
      tts_provider: form.tts_provider,
      bailian_workspace_id: form.bailian_workspace_id,
      bailian_region: form.bailian_region,
      text_model: form.text_model,
      image_model: form.image_model,
      newapi_base_url: form.newapi_base_url,
      newapi_admin_user_id: form.newapi_admin_user_id,
    };
    // 密钥：未填写且未点清除时不提交，避免把已保存的 Key 冲掉。
    if (clearDoubaoKey.value) {
      payload.doubao_api_key = "";
    } else if (form.doubao_api_key) {
      payload.doubao_api_key = form.doubao_api_key;
    }
    if (clearBailianKey.value) {
      payload.bailian_api_key = "";
    } else if (form.bailian_api_key) {
      payload.bailian_api_key = form.bailian_api_key;
    }
    if (clearNewapiToken.value) {
      payload.newapi_admin_token = "";
    } else if (form.newapi_admin_token) {
      payload.newapi_admin_token = form.newapi_admin_token;
    }

    const settings = await saveSettings(payload);
    Object.assign(form, settings);
    form.text_model = settings.text_model ?? "";
    form.image_model = settings.image_model ?? "";
    form.newapi_base_url = settings.newapi_base_url ?? "";
    form.newapi_admin_token_configured =
      settings.newapi_admin_token_configured ?? false;
    form.newapi_admin_user_id = settings.newapi_admin_user_id ?? 1;
    resetSecretFields();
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
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-height: 0;
  max-width: 720px;
}
.settings-tabs {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-height: 0;

  :deep(.el-tabs__header) {
    flex: 0 0 auto;
  }

  :deep(.el-tabs__content) {
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    padding-right: 6px;
  }

  :deep(.el-tab-pane) {
    padding-bottom: 24px;
  }
}
.form-hint {
  margin-left: 12px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.form-tip {
  margin: 0 0 12px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
