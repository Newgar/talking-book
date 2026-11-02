import vue from "@vitejs/plugin-vue";
import { type ConfigEnv, type Plugin, type UserConfig, loadEnv, defineConfig } from "vite";

import AutoImport from "unplugin-auto-import/vite";
import Components from "unplugin-vue-components/vite";
import { ElementPlusResolver } from "unplugin-vue-components/resolvers";

import UnoCSS from "unocss/vite";
import { resolve } from "node:path";
import packageInfo from "./package.json" with { type: "json" };

// 平台名称、版本信息
const __APP_INFO__ = {
  pkg: { name: packageInfo.name, version: packageInfo.version },
  buildTimestamp: Date.now(),
};

const pathSrc = resolve(import.meta.dirname, "src");

export default defineConfig(({ mode }: ConfigEnv): UserConfig => {
  const env = loadEnv(mode, import.meta.dirname, "");
  const port = Number(env.APP_PORT) || 5173;
  const proxyTarget = env.API_PROXY_TARGET || "http://127.0.0.1:18080";

  return {
    base: env.VITE_BASE_URL || "/",
    resolve: {
      alias: {
        "@": pathSrc,
      },
    },
    css: {
      preprocessorOptions: {
        // 注入项目布局变量
        scss: {
          additionalData: `@use "@/styles/variables.scss" as *;`,
        },
      },
    },
    server: {
      host: "0.0.0.0",
      port,
      strictPort: true,
      open: false,
      // 后端本身以 /api/v1 为前缀，代理不做路径重写
      proxy: {
        [env.VITE_API_BASE || "/api/v1"]: {
          changeOrigin: true,
          target: proxyTarget,
        },
      },
    },
    plugins: [
      vue(),
      UnoCSS(),
      // 函数自动导入
      AutoImport({
        imports: ["vue", "@vueuse/core", "pinia", "vue-router", "vue-i18n"],
        // Element Plus 函数按需导入
        resolvers: [ElementPlusResolver({ importStyle: "sass" })],
        vueTemplate: true,
        // 类型声明由 types/auto-imports.d.ts 提供
        dts: false,
      }),
      // 组件自动导入
      Components({
        resolvers: [ElementPlusResolver({ importStyle: "sass" })],
        dirs: ["src/components", "src/**/components"],
        dts: false,
      }),
      distVersionPlugin,
    ],
    optimizeDeps: {
      include: [
        "vue",
        "vue-router",
        "element-plus",
        "pinia",
        "axios",
        "@vueuse/core",
        "vue-i18n",
        "nprogress",
        "path-to-regexp",
        "path-browserify",
        "@element-plus/icons-vue",
      ],
    },
    build: {
      chunkSizeWarningLimit: 1200,
      reportCompressedSize: false,
      rolldownOptions: {
        output: {
          entryFileNames: "assets/[name].[hash].js",
          chunkFileNames: "assets/[name].[hash].js",
          assetFileNames: (assetInfo) => {
            const assetName = assetInfo.names[0];
            if (!assetName) return "assets/[name].[hash][extname]";

            const ext = assetName.split(".").pop()?.split("?")[0] ?? "";
            if (/^(mp4|webm|ogg|mp3|wav|flac|aac)$/i.test(ext)) return `media/[name].[hash].[ext]`;
            if (/^(png|jpe?g|gif|svg|webp|avif)$/i.test(ext)) return `img/[name].[hash].[ext]`;
            if (/^(woff2?|eot|ttf|otf)$/i.test(ext)) return `fonts/[name].[hash].[ext]`;
            return `${ext}/[name].[hash].[ext]`;
          },
        },
      },
    },
    define: {
      __APP_INFO__: JSON.stringify(__APP_INFO__),
    },
  };
});

// 生成 version.json，供前端检测版本更新
const distVersionPlugin: Plugin = {
  name: "dist-version",
  apply: "build",
  generateBundle() {
    this.emitFile({
      type: "asset",
      fileName: "version.json",
      source: JSON.stringify({ version: __APP_INFO__.buildTimestamp }),
    });
  },
};
