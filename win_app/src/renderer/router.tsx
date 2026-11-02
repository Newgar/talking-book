import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'
import { App } from './App'
import { Account } from './pages/Account'
import { Books } from './pages/Books'
import { Characters } from './pages/Characters'
import { Editor } from './pages/Editor'
import { Settings } from './pages/Settings'
import { Wizard } from './pages/Wizard'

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
          <Route path="account" element={<Account />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/books" replace />} />
        </Route>
      </Routes>
    </HashRouter>
  )
}
