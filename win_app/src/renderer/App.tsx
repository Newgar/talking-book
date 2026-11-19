import { Link, NavLink, Outlet } from 'react-router-dom'
import { AppModeProvider, useAppMode } from './context/AppModeContext'

const BASE_NAV_ITEMS = [
  { to: '/books', label: '绘本列表', icon: '📚' },
  { to: '/characters', label: '绘本角色', icon: '🎭' }
]

const SETTINGS_NAV_ITEM = { to: '/settings', label: '设置', icon: '⚙️' }
const ACCOUNT_NAV_ITEM = { to: '/account', label: '账户', icon: '💳' }
const MODEL_NAV_ITEM = { to: '/models', label: '模型配置', icon: '🧩' }

export function App() {
  return (
    <AppModeProvider>
      <AppShell />
    </AppModeProvider>
  )
}

function AppShell() {
  const { mode } = useAppMode()
  const meta = typeof window === 'undefined' ? undefined : window.api?.meta
  const hasShell = typeof window !== 'undefined' && Boolean(window.api)

  const navItems = [
    ...BASE_NAV_ITEMS,
    mode === 'local' ? MODEL_NAV_ITEM : ACCOUNT_NAV_ITEM,
    SETTINGS_NAV_ITEM
  ]

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link to="/books" className="brand">
          <span className="brand-mark">点</span>
          <span className="brand-text">
            <strong>点读书</strong>
            <small>绘本生产工作台</small>
          </span>
        </Link>

        <Link to="/books/new" className="button button-primary button-block">
          ＋ 新建绘本
        </Link>

        <nav className="nav" aria-label="主导航">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}
            >
              <span aria-hidden="true">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="service-state">
            <span className={`status-dot${meta?.token ? ' online' : ''}`} aria-hidden="true" />
            {hasShell
              ? meta?.token
                ? '本地服务已连接'
                : '等待本地服务令牌'
              : '浏览器预览模式'}
          </div>
          <small>
            {mode === 'local' ? '单用户本地模式' : '云端多用户模式'} · v
            {meta?.version ?? '—'} · {meta?.mode === 'prod' ? '生产模式' : '开发模式'}
          </small>
        </div>
      </aside>

      <main className="main">
        {meta?.error ? (
          <div className="banner banner-error global-banner" role="alert">
            本地服务启动失败：{meta.error}
          </div>
        ) : null}
        {!hasShell ? (
          <div className="banner banner-notice global-banner" role="status">
            未检测到桌面外壳：本地令牌需通过 window.__LOCAL_TOKEN__ 注入后才能访问数据。
          </div>
        ) : null}
        <Outlet />
      </main>
    </div>
  )
}
