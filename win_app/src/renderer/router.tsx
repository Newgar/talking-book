import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'
import { App } from './App'
import { useAppMode } from './context/AppModeContext'
import { Account } from './pages/Account'
import { Books } from './pages/Books'
import { Characters } from './pages/Characters'
import { Editor } from './pages/Editor'
import { ModelSettings } from './pages/ModelSettings'
import { Settings } from './pages/Settings'
import { Wizard } from './pages/Wizard'

/** 单用户模式没有账户与积分，直接回到首页。 */
function AccountRoute() {
  const { mode } = useAppMode()
  if (mode === 'local') return <Navigate to="/" replace />
  return <Account />
}

export function AppRouter() {
  return (
    <HashRouter>
      <Routes>
        <Route element={<App />}>
          <Route index element={<Navigate to="/books" replace />} />
          <Route path="books" element={<Books />} />
          <Route path="books/new" element={<Wizard />} />
          <Route path="books/:id" element={<Editor />} />
          <Route path="characters" element={<Characters />} />
          <Route path="account" element={<AccountRoute />} />
          <Route path="models" element={<ModelSettings />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/books" replace />} />
        </Route>
      </Routes>
    </HashRouter>
  )
}
