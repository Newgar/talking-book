import React from 'react'
import { createRoot } from 'react-dom/client'
import { AppRouter } from './router'
import './styles.css'

class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error) {
    console.error('[renderer] 渲染异常', error)
  }

  render() {
    if (this.state.error) {
      return (
        <div className="fatal">
          <div className="fatal-card">
            <h1>页面加载失败</h1>
            <p>界面遇到了未处理的错误，请刷新后重试。已有的绘本文件不会丢失。</p>
            <p className="fatal-detail">{this.state.error.message}</p>
            <button type="button" className="button button-primary" onClick={() => location.reload()}>
              刷新界面
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

const container = document.getElementById('root')
if (!container) {
  throw new Error('缺少 #root 容器')
}

createRoot(container).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <AppRouter />
    </AppErrorBoundary>
  </React.StrictMode>
)
