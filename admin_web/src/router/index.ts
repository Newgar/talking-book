import type { App } from "vue";
import { createRouter, createWebHashHistory, type RouteRecordRaw } from "vue-router";

/**
 * 布局组件，供各路由复用（懒加载）
 */
export const Layout = () => import("@/layouts/index.vue");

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
    children: [
      {
        path: "dashboard",
        name: "Dashboard",
        component: () => import("@/views/dashboard/index.vue"),
        meta: {
          title: "首页",
          icon: "homepage",
          affix: true,
          keepAlive: true,
        },
      },
      {
        path: "users",
        name: "Users",
        component: () => import("@/views/users/index.vue"),
        meta: { title: "用户管理", icon: "group", keepAlive: true },
      },
      {
        path: "wallet",
        name: "Wallet",
        component: () => import("@/views/wallet/index.vue"),
        meta: { title: "钱包流水", icon: "table", keepAlive: true },
      },
      {
        path: "usage",
        name: "Usage",
        component: () => import("@/views/usage/index.vue"),
        meta: { title: "用量统计", icon: "monitor", keepAlive: true },
      },
      {
        path: "templates",
        name: "Templates",
        component: () => import("@/views/templates/index.vue"),
        meta: { title: "模板列表", icon: "document" },
      },
      {
        path: "401",
        component: () => import("@/views/internal/error/401.vue"),
        meta: { hidden: true },
      },
      {
        path: "404",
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
