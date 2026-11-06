import { Link, NavLink, Outlet } from 'react-router-dom'

const NAV_ITEMS = [
  { to: '/books', label: '绘本列表', icon: '📚' },
  { to: '/characters', label: '绘本角色', icon: '🎭' },
  { to: '/account', label: '账户', icon: '💳' },
  { to: '/settings', label: '设置', icon: '⚙️' }
]

export function App() {
  const meta = typeof window === 'undefined' ? undefined : window.api?.meta
  const hasShell = typeof window !== 'undefined' && Boolean(window.api)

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
          {NAV_ITEMS.map((item) => (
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
            v{meta?.version ?? '—'} · {meta?.mode === 'prod' ? '生产模式' : '开发模式'}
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
