<template>
  <div :class="['layout-toolbar', toolbarToneClass]">
    <template v-if="isDesktop">
      <div class="layout-toolbar__item layout-toolbar__item--search">
        <CommandPalette />
      </div>

      <div class="layout-toolbar__item">
        <Fullscreen />
      </div>

      <div class="layout-toolbar__item">
        <SizeSelect />
      </div>

      <div class="layout-toolbar__item">
        <LangSelect />
      </div>
    </template>

    <div class="layout-toolbar__item layout-toolbar__item--profile">
      <el-dropdown trigger="click">
        <div class="layout-user">
          <el-avatar :size="28" class="layout-user__avatar">
            {{ avatarText }}
          </el-avatar>
          <span class="layout-user__name">{{ userStore.userInfo.nickname }}</span>
        </div>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item divided @click="logout">
              {{ t("navbar.logout") }}
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>

    <div v-if="defaults.showSettings" class="layout-toolbar__item" @click="handleSettingsClick">
      <div class="i-svg:setting" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { useI18n } from "vue-i18n";
import { useRoute, useRouter } from "vue-router";
import { defaults } from "@/settings";
import { DeviceEnum, SidebarColor, ThemeMode, LayoutMode } from "@/enums/settings";
import { useAppStore, useSettingsStore, useUserStore } from "@/stores";

const { t } = useI18n();
const appStore = useAppStore();
const settingStore = useSettingsStore();
const userStore = useUserStore();

const route = useRoute();
const router = useRouter();

const isDesktop = computed(() => appStore.device === DeviceEnum.DESKTOP);

/** 头像占位：取昵称首字 */
const avatarText = computed(() => userStore.userInfo.nickname.trim().slice(0, 1) || "管");

const toolbarToneClass = computed(() => {
  const { resolvedTheme, sidebarColorScheme, layout } = settingStore;

  if (resolvedTheme === ThemeMode.DARK) {
    return "layout-toolbar--light";
  }

  const isHeaderMenuLayout = layout === LayoutMode.TOP || layout === LayoutMode.MIX;
  if (isHeaderMenuLayout && sidebarColorScheme === SidebarColor.CLASSIC_BLUE) {
    return "layout-toolbar--light";
  }

  return "layout-toolbar--dark";
});

/**
 * 退出登录
 */
async function logout() {
  try {
    await ElMessageBox.confirm("确定注销并退出系统吗？", "提示", {
      confirmButtonText: "确定",
      cancelButtonText: "取消",
      type: "warning",
      lockScroll: false,
    });
  } catch {
    return;
  }

  let logoutUrl: string | null = null;
  try {
    logoutUrl = await userStore.logout();
  } catch {
    // 请求拦截器已提示；本地状态已清理，继续回登录页
  }

  if (logoutUrl) {
    // 交回认证中心统一登出，由认证中心回跳登录页
    window.location.href = logoutUrl;
    return;
  }

  const redirect = ["/404", "/401"].includes(route.path) ? "/" : route.fullPath;
  router.push(`/login?redirect=${encodeURIComponent(redirect)}`);
}

/**
 * 打开系统设置页面
 */
function handleSettingsClick() {
  settingStore.settingsVisible = true;
}
</script>

<style lang="scss" scoped>
.layout-toolbar {
  --layout-toolbar-color: var(--el-text-color-secondary);
  --layout-toolbar-hover-color: var(--el-color-primary);
  --layout-toolbar-hover-bg: var(--el-fill-color-light);

  display: flex;
  gap: 4px;
  align-items: center;
  min-height: 32px;

  &__item {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    min-width: 32px;
    height: 32px;
    padding: 0 6px;
    color: var(--layout-toolbar-color);
    text-align: center;
    cursor: pointer;
    border-radius: 6px;
    transition:
      background-color 0.16s,
      color 0.16s;

    > [class*="i-svg:"] {
      display: flex;
      align-items: center;
      justify-content: center;
    }

    :deep(.el-dropdown),
    :deep(.el-tooltip) {
      display: flex;
      align-items: center;
      justify-content: center;
      width: 100%;
      height: 32px;
      color: inherit !important;
    }

    :deep(.el-tooltip__trigger),
    :deep(.fullscreen-trigger),
    :deep(.size-trigger),
    :deep(.notice__trigger) {
      color: inherit;
    }

    :deep(.i-svg\:language) {
      flex-shrink: 0;
      width: 16px;
      height: 16px;
      font-size: 16px;
      line-height: 16px;
      background-size: 16px 16px;
    }

    :deep([class*="i-svg:"]),
    :deep(.el-icon) {
      --color: currentColor;

      font-size: 16px;
      line-height: 1;
      color: currentColor !important;
      transition: color 0.16s;
    }

    :deep([class*="i-svg:"]) {
      background-color: currentColor !important;
    }

    &:hover {
      color: var(--layout-toolbar-hover-color);
      background: var(--layout-toolbar-hover-bg);
    }
  }

  &__item--search {
    color: var(--el-text-color-secondary);

    &:hover {
      background: transparent;
    }
  }

  &__item--profile {
    padding-right: 4px;
    padding-left: 4px;

    &:hover {
      background: transparent;
    }
  }
}

.layout-user {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 6px 0 2px;

  &__avatar {
    flex-shrink: 0;
    font-size: 13px;
    font-weight: 600;
    background: var(--el-color-primary);
  }

  &__name {
    margin-left: 8px;
    font-size: 13px;
    color: currentColor;
    white-space: nowrap;
    transition: color 0.3s;
  }
}

.layout-toolbar--light {
  --layout-toolbar-color: var(--menu-text);
  --layout-toolbar-hover-color: var(--menu-active-text);
  --layout-toolbar-hover-bg: var(--menu-hover);

  .layout-user__name {
    color: currentColor;
  }

  ::v-deep(.tenant-switcher__trigger) {
    color: currentColor;
    background: transparent;
  }
  ::v-deep(.tenant-switcher__trigger .tenant-switcher__icon) {
    color: currentColor;
  }
  ::v-deep(.tenant-switcher__trigger:hover) {
    color: var(--layout-toolbar-hover-color);
    background: var(--layout-toolbar-hover-bg);
  }
  ::v-deep(.tenant-switcher__trigger:hover .tenant-switcher__icon) {
    color: currentColor;
  }
}

.layout-toolbar--dark {
  --layout-toolbar-color: var(--el-text-color-secondary);
  --layout-toolbar-hover-color: var(--el-color-primary);
  --layout-toolbar-hover-bg: var(--el-fill-color-light);

  .layout-user__name {
    color: var(--el-text-color-regular);
  }

  ::v-deep(.tenant-switcher__trigger) {
    color: var(--el-text-color-regular);
    background: transparent;
  }
  ::v-deep(.tenant-switcher__trigger .tenant-switcher__icon) {
    color: currentColor;
  }
  ::v-deep(.tenant-switcher__trigger:hover) {
    color: var(--layout-toolbar-hover-color);
    background: var(--layout-toolbar-hover-bg);
  }
  ::v-deep(.tenant-switcher__trigger:hover .tenant-switcher__icon) {
    color: currentColor;
  }
}

::v-deep(.el-dropdown-menu) {
  [class*="i-svg:"] {
    color: var(--el-text-color-regular) !important;

    &:hover {
      color: var(--el-color-primary) !important;
    }
  }
}
</style>
