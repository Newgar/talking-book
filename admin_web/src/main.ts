import { createApp } from "vue";
import App from "./App.vue";

import "element-plus/theme-chalk/dark/css-vars.css";
import "@/styles/index.scss";
import "uno.css";

import router, { setupRouter } from "@/router";
import { setupStore } from "@/stores";
import { useUserStoreHook } from "@/stores/user";
import { setupI18n } from "@/lang";
import * as ElementPlusIcons from "@element-plus/icons-vue";
import { setupPermissionGuard } from "@/router/guards";
import { setUnauthorizedHandler } from "@/utils/request";

const app = createApp(App);

setupI18n(app);
setupRouter(app);
setupStore(app);

// 401：清理登录态并跳转登录页（redirect 用于登录后返回原页面）
setUnauthorizedHandler(() => {
  useUserStoreHook().resetUserState();
  const current = router.currentRoute.value.fullPath;
  if (current !== "/login") {
    router.replace({ path: "/login", query: { redirect: current } });
  }
});

Object.entries(ElementPlusIcons).forEach(([name, comp]) => app.component(name, comp));

setupPermissionGuard();

app.mount("#app");
