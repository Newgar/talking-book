export interface AdminUser {
  id: number
  email: string
  role: string
  balance: number
  machine_hash?: string | null
  created_at?: string | null
}

export interface LedgerEntry {
  id: number
  user_id: number
  task_id?: string | null
  kind: string
  amount: number
  balance_after: number
  reason?: string | null
  created_at?: string | null
  email?: string | null
}

export interface Price {
  id: number
  kind: string
  unit: string
  unit_price: number
  active: boolean
}

export interface TemplateMeta {
  id: string
  name: string
  version: number
  sha256?: string | null
  kind?: string | null
  active?: boolean | null
}

export interface LoginResult {
  token: string
  user?: AdminUser | null
}

export interface LoginPayload {
  email: string
  password: string
  machine_code?: string
}
