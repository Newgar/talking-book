import NProgress from "@/plugins/nprogress";
import router from "@/router";
import { useUserStore } from "@/stores";
import { appConfig } from "@/settings";

/**
 * 路由守卫
 *
 * 静态权限：只校验登录态，不再请求菜单或用户信息。
 */
export function setupPermissionGuard() {
  const whiteList = ["/login"];

  router.beforeEach((to) => {
    NProgress.start();

    const isLoggedIn = useUserStore().isLoggedIn();

    if (!isLoggedIn) {
      if (whiteList.includes(to.path)) return true;
      NProgress.done();
      return `/login?redirect=${encodeURIComponent(to.fullPath)}`;
    }

    // 已登录访问登录页，重定向到首页
    if (to.path === "/login") {
      return { path: "/" };
    }

    if (to.matched.length === 0) {
      return "/404";
    }

    return true;
  });

  router.afterEach((to) => {
    NProgress.done();
    const title = to.meta.title;
    document.title = title ? `${title} - ${appConfig.title}` : appConfig.title;
  });
}
