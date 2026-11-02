# 点读书运营后台

基于 [vue3-element-admin](https://gitee.com/youlaiorg/vue3-element-admin) v4.11.1 脚手架重构，保留其布局、主题、登录与请求封装，仅维护点读书自己的运营页面。

## 技术栈

- Vue 3 + Vite + TypeScript
- Element Plus + UnoCSS
- Pinia + Vue Router
- Axios
- Vitest + happy-dom

## 页面

| 页面 | 路由 | 接口 |
| --- | --- | --- |
| 首页概览 | `/dashboard` | `/admin/users`、`/admin/usage/stats` |
| 用户管理 | `/users` | `/admin/users`、`/admin/users/{id}/points` |
| 钱包流水 | `/wallet` | `/admin/wallet` |
| 用量统计 | `/usage` | `/admin/usage`、`/admin/usage/stats` |
| 模板列表 | `/templates` | `/admin/templates` |

## 本地开发

```bash
npm install
npm run dev
```

默认地址：<http://localhost:5173>，账号 `admin / admin123`。

开发环境通过 Vite 将 `/api/v1` 代理到 `http://127.0.0.1:18080`，配置见 `.env.development`。

## 校验

```bash
npm run type-check
npm test -- --run
npm run build
```

## 目录说明

```
src/
  api/admin/      管理端接口与类型
  api/auth/       管理员登录
  layouts/        脚手架布局（侧边栏、顶栏、页签、主题）
  router/         静态路由与登录守卫
  stores/         用户、权限、主题、页签状态
  utils/request.ts  Axios 封装与中文错误提示
  views/          首页、用户、钱包、用量、模板
```
