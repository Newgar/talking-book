import type { RouteRecordRaw } from "vue-router";
import { constantRoutes } from "@/router";
import { store } from "@/stores";

/**
 * 静态路由权限
 *
 * 本项目没有动态菜单接口，登录后直接使用常量路由。
 * 保留 store 以兼容布局、命令面板与页签组件。
 */
export const usePermissionStore = defineStore("permission", () => {
  const routes = ref<RouteRecordRaw[]>([...constantRoutes]);
  const mixLayoutSideMenus = ref<RouteRecordRaw[]>([]);
  const isRouteGenerated = ref(true);

  /** 静态路由无需注册，返回空数组。 */
  async function generateRoutes(): Promise<RouteRecordRaw[]> {
    return [];
  }

  /** 设置混合布局左侧菜单。 */
  function setMixLayoutSideMenus(parentPath: string) {
    const parentMenu = routes.value.find((item) => item.path === parentPath);
    mixLayoutSideMenus.value = parentMenu?.children ?? [];
  }

  function resetRouter(): void {
    routes.value = [...constantRoutes];
    mixLayoutSideMenus.value = [];
    isRouteGenerated.value = true;
  }

  async function reloadRoutes(): Promise<RouteRecordRaw[]> {
    routes.value = [...constantRoutes];
    return [];
  }

  async function refreshPermissions(): Promise<void> {
    routes.value = [...constantRoutes];
  }

  return {
    routes,
    mixLayoutSideMenus,
    isRouteGenerated,
    generateRoutes,
    setMixLayoutSideMenus,
    resetRouter,
    reloadRoutes,
    refreshPermissions,
  };
});

/** 非组件环境获取 permission store。 */
export function usePermissionStoreHook() {
  return usePermissionStore(store);
}
