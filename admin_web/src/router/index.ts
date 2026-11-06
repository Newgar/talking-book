import type { App, Component } from "vue";
import {
  createRouter,
  createWebHashHistory,
  type RouteMeta,
  type RouteRecordRaw,
} from "vue-router";

/**
 * 布局组件，供各路由复用（懒加载）
 */
export const Layout = () => import("@/layouts/index.vue");

/**
 * 业务页面：每个页面一个顶层路由 + 单个空路径子路由。
 *
 * LayoutSidebarItem 在「父级无 title 且只有 1 个可见子项」时会扁平化成单项，
 * 因此侧边栏不会再出现空标题的父级菜单。
 */
function pageRoute(
  path: string,
  name: string,
  component: () => Promise<Component>,
  meta: RouteMeta,
): RouteRecordRaw {
  return {
    path,
    component: Layout,
    children: [{ path: "", name, component, meta }],
  };
}

/**
 * 静态路由
 *
 * 本项目不使用动态菜单，登录后直接进入首页。
 */
export const constantRoutes: RouteRecordRaw[] = [
  {
    path: "/redirect",
    component: Layout,
    meta: { hidden: true },
    children: [
      {
        path: "/redirect/:path(.*)",
        component: () => import("@/views/internal/redirect.vue"),
      },
    ],
  },
  {
    path: "/login",
    name: "Login",
    component: () => import("@/views/login/index.vue"),
    meta: { hidden: true, title: "登录" },
  },
  {
    path: "/",
    name: "/",
    component: Layout,
    redirect: "/dashboard",
    children: [],
  },
  pageRoute("/dashboard", "Dashboard", () => import("@/views/dashboard/index.vue"), {
    title: "首页",
    icon: "homepage",
    affix: true,
    keepAlive: true,
  }),
  pageRoute("/users", "Users", () => import("@/views/users/index.vue"), {
    title: "用户管理",
    icon: "group",
    keepAlive: true,
  }),
  pageRoute("/wallet", "Wallet", () => import("@/views/wallet/index.vue"), {
    title: "钱包流水",
    icon: "table",
    keepAlive: true,
  }),
  pageRoute("/usage", "Usage", () => import("@/views/usage/index.vue"), {
    title: "用量统计",
    icon: "monitor",
    keepAlive: true,
  }),
  pageRoute("/prices", "Prices", () => import("@/views/prices/index.vue"), {
    title: "价格设置",
    icon: "setting",
    keepAlive: true,
  }),
  pageRoute("/settings", "Settings", () => import("@/views/settings/index.vue"), {
    title: "系统设置",
    icon: "system",
    keepAlive: true,
  }),
  pageRoute("/styles", "Styles", () => import("@/views/styles/index.vue"), {
    title: "画风管理",
    icon: "ai",
    keepAlive: true,
  }),
  pageRoute("/templates", "Templates", () => import("@/views/templates/index.vue"), {
    title: "模板列表",
    icon: "document",
    keepAlive: true,
  }),
  {
    path: "/401",
    component: Layout,
    meta: { hidden: true },
    children: [
      {
        path: "",
        name: "Unauthorized",
        component: () => import("@/views/internal/error/401.vue"),
        meta: { hidden: true },
      },
    ],
  },
  {
    path: "/404",
    component: Layout,
    meta: { hidden: true },
    children: [
      {
        path: "",
        name: "NotFound",
        component: () => import("@/views/internal/error/404.vue"),
        meta: { hidden: true },
      },
    ],
  },
];

/**
 * 创建路由
 */
const router = createRouter({
  history: createWebHashHistory(),
  routes: constantRoutes,
  scrollBehavior: () => ({ left: 0, top: 0 }),
});

/**
 * 全局注册 router
 */
export function setupRouter(app: App<Element>) {
  app.use(router);
}

export default router;
