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
        <span class="filter-bar__label">维护画风提示词，启用后可被生图任务使用。</span>
        <div class="filter-bar__actions">
          <el-button type="primary" @click="openCreate">新建画风</el-button>
          <el-button :loading="loading" @click="refresh">刷新</el-button>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="pagedStyles"
        stripe
        empty-text="暂无画风数据"
        height="100%"
      >
        <el-table-column label="ID" width="160">
          <template #default="{ row }">
            <span class="mono">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="140" show-overflow-tooltip />
        <el-table-column label="提示词" min-width="260">
          <template #default="{ row }">
            <span class="prompt-cell" @click="openPrompt(row as ArtStyle)">{{ row.prompt }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="sort" label="排序" width="80" align="right" />
        <el-table-column label="启用" width="100" align="center">
          <template #default="{ row }">
            <el-switch
              :model-value="row.active"
              :loading="savingId === row.id"
              @change="(value: string | number | boolean) => toggleActive(row as ArtStyle, value)"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row as ArtStyle)">编辑</el-button>
            <el-button
              link
              type="danger"
              :loading="deletingId === row.id"
              @click="removeStyle(row as ArtStyle)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="sortedStyles.length"
          :page-sizes="[10, 20, 50, 100]"
          layout="sizes, prev, pager, next, jumper"
          background
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑画风' : '新建画风'"
      width="560px"
      destroy-on-close
    >
      <el-form label-width="80px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" maxlength="40" show-word-limit placeholder="例如：国风工笔" />
        </el-form-item>
        <el-form-item label="提示词" required>
          <el-input
            v-model="form.prompt"
            type="textarea"
            :rows="6"
            maxlength="2000"
            show-word-limit
            placeholder="描述画风的构图、色彩、笔触等"
          />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort" :min="0" :max="9999" :precision="0" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="promptVisible"
      :title="`提示词 · ${viewingStyle?.name ?? ''}`"
      width="560px"
    >
      <div class="prompt-preview">{{ viewingStyle?.prompt || "—" }}</div>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="promptVisible = false">关闭</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import { createStyle, deleteStyle, fetchStyles } from "@/api/admin";
import { errorMessage } from "@/utils/http-error";
import type { ArtStyle, ArtStyleInput } from "@/api/admin/types";

defineOptions({ name: "Styles" });

const styles = ref<ArtStyle[]>([]);
const loading = ref(false);
const loadError = ref("");
const savingId = ref<string | null>(null);
const deletingId = ref<string | null>(null);
const dialogVisible = ref(false);
const submitting = ref(false);
const editingId = ref<string | null>(null);
const promptVisible = ref(false);
const viewingStyle = ref<ArtStyle | null>(null);
const page = ref(1);
const pageSize = ref(20);

const form = reactive({
  name: "",
  prompt: "",
  sort: 0,
  active: true,
});

const sortedStyles = computed(() =>
  [...styles.value].sort(
    (a, b) => Number(a.sort ?? 0) - Number(b.sort ?? 0) || a.id.localeCompare(b.id),
  ),
);

const pagedStyles = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return sortedStyles.value.slice(start, start + pageSize.value);
});

async function loadStyles(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    styles.value = await fetchStyles();
    const maxPage = Math.max(1, Math.ceil(styles.value.length / pageSize.value));
    if (page.value > maxPage) page.value = maxPage;
  } catch (error) {
    styles.value = [];
    loadError.value = `画风列表加载失败：${errorMessage(error)}`;
  } finally {
    loading.value = false;
  }
}

function refresh(): void {
  void loadStyles();
}

function handleSizeChange(size: number): void {
  pageSize.value = size;
  page.value = 1;
}

function resetForm(): void {
  editingId.value = null;
  form.name = "";
  form.prompt = "";
  form.sort = 0;
  form.active = true;
}

function openCreate(): void {
  resetForm();
  dialogVisible.value = true;
}

function openEdit(row: ArtStyle): void {
  editingId.value = row.id;
  form.name = row.name;
  form.prompt = row.prompt;
  form.sort = Number(row.sort ?? 0);
  form.active = Boolean(row.active);
  dialogVisible.value = true;
}

function openPrompt(row: ArtStyle): void {
  viewingStyle.value = row;
  promptVisible.value = true;
}

async function toggleActive(row: ArtStyle, value: string | number | boolean): Promise<void> {
  savingId.value = row.id;
  try {
    await createStyle({
      id: row.id,
      name: row.name,
      prompt: row.prompt,
      active: Boolean(value),
      sort: row.sort,
    });
    ElMessage.success(value ? "已启用该画风" : "已停用该画风");
    await loadStyles();
  } catch (error) {
    ElMessage.error(`保存失败：${errorMessage(error)}`);
  } finally {
    savingId.value = null;
  }
}

async function submitForm(): Promise<void> {
  if (!form.name.trim()) {
    ElMessage.warning("请填写画风名称");
    return;
  }
  if (!form.prompt.trim()) {
    ElMessage.warning("请填写提示词");
    return;
  }
  if (!Number.isInteger(form.sort) || form.sort < 0) {
    ElMessage.warning("排序必须为不小于 0 的整数");
    return;
  }

  const payload: ArtStyleInput = {
    name: form.name.trim(),
    prompt: form.prompt.trim(),
    active: form.active,
    sort: form.sort,
  };
  if (editingId.value) payload.id = editingId.value;

  submitting.value = true;
  try {
    await createStyle(payload);
    ElMessage.success(editingId.value ? "画风已更新" : "画风已创建");
    dialogVisible.value = false;
    await loadStyles();
  } catch (error) {
    ElMessage.error(`保存失败：${errorMessage(error)}`);
  } finally {
    submitting.value = false;
  }
}

async function removeStyle(row: ArtStyle): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除画风「${row.name}」吗？`, "删除确认", {
      confirmButtonText: "删除",
      cancelButtonText: "取消",
      type: "warning",
      lockScroll: false,
    });
  } catch {
    return;
  }

  deletingId.value = row.id;
  try {
    await deleteStyle(row.id);
    ElMessage.success("画风已删除");
    await loadStyles();
  } catch (error) {
    ElMessage.error(`删除失败：${errorMessage(error)}`);
  } finally {
    deletingId.value = null;
  }
}

onMounted(loadStyles);
</script>

<style scoped>
.prompt-cell {
  display: block;
  overflow: hidden;
  color: var(--el-color-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

.prompt-cell:hover {
  text-decoration: underline;
}

.prompt-preview {
  max-height: 50vh;
  overflow: auto;
  font-size: 14px;
  line-height: 1.7;
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
