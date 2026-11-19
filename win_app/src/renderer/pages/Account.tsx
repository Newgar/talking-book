import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type {
  AccountInfo,
  AccountUsageItem,
  AppSettings,
  WalletLedgerItem
} from '../../shared/types'
import { accountApi, settingsApi, toChineseError } from '../api/local'
import { useAppMode } from '../context/AppModeContext'
import { filterByDateRange, paginateItems } from '../lib/accountFilters'
import { USAGE_TYPE_OPTIONS, usageTypeLabel, usageTypeOf } from '../lib/usage'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'

type Tab = 'usage' | 'ledger'

/** 前端分页每页条数。 */
const PAGE_SIZE = 10
/** win_py 单页上限 200 条，先取满再在前端筛选 / 分页。 */
const MAX_ROWS = 200

const LEDGER_TYPE_LABEL: Record<string, string> = {
  recharge: '充值',
  consume: '消费',
  adjust: '调整',
  refund: '退款',
  reserve: '预扣',
  release: '返还',
  grant: '赠送'
}

function formatPoints(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : '—'
}

function formatTime(value?: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

function ledgerTypeLabel(value?: string): string {
  const key = (value || '').trim().toLowerCase()
  if (!key) return '其他'
  return LEDGER_TYPE_LABEL[key] || value || '其他'
}

export function Account() {
  const { mode } = useAppMode()
  const [account, setAccount] = useState<AccountInfo | null>(null)
  const [settings, setSettings] = useState<AppSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [refreshing, setRefreshing] = useState(false)

  const [tab, setTab] = useState<Tab>('usage')
  const [reloadToken, setReloadToken] = useState(0)
  const [usageItems, setUsageItems] = useState<AccountUsageItem[]>([])
  const [ledgerItems, setLedgerItems] = useState<WalletLedgerItem[]>([])
  const [usageTotal, setUsageTotal] = useState(0)
  const [ledgerTotal, setLedgerTotal] = useState(0)
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [usageType, setUsageType] = useState('')
  const [usagePage, setUsagePage] = useState(1)
  const [ledgerPage, setLedgerPage] = useState(1)

  const load = useCallback(async () => {
    if (mode === 'local') {
      setAccount(null)
      setSettings(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    const [accountResult, settingsResult] = await Promise.allSettled([
      accountApi.get(),
      settingsApi.get()
    ])

    setSettings(settingsResult.status === 'fulfilled' ? settingsResult.value : null)

    if (accountResult.status === 'fulfilled') {
      setAccount(accountResult.value)
    } else {
      setAccount(null)
      setError(toChineseError(accountResult.reason))
    }
    setLoading(false)
  }, [mode])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (mode === 'local') return
    let cancelled = false

    async function loadFirstPage() {
      setListError('')
      setListLoading(true)
      try {
        if (tab === 'usage') {
          const page = await accountApi.usage(MAX_ROWS, 0)
          if (cancelled) return
          setUsageItems(page.items)
          setUsageTotal(page.total)
        } else {
          const page = await accountApi.ledger(MAX_ROWS)
          if (cancelled) return
          setLedgerItems(page.items)
          setLedgerTotal(page.total)
        }
      } catch (loadError) {
        if (!cancelled) setListError(toChineseError(loadError))
      } finally {
        if (!cancelled) setListLoading(false)
      }
    }

    void loadFirstPage()
    return () => {
      cancelled = true
    }
  }, [tab, reloadToken, mode])

  useEffect(() => {
    setUsagePage(1)
    setLedgerPage(1)
  }, [dateFrom, dateTo, usageType])

  async function refreshAccount() {
    if (mode === 'local') return
    setRefreshing(true)
    setError('')
    setNotice('')
    try {
      const result = await accountApi.refresh()
      setNotice(
        result.registered
          ? '账户已刷新'
          : '云端暂不可达，本机尚未绑定账户；本地项目不受影响，可稍后重试'
      )
      await load()
      setReloadToken((current) => current + 1)
    } catch (refreshError) {
      setError(toChineseError(refreshError))
    } finally {
      setRefreshing(false)
    }
  }

  const unregistered = mode === 'cloud' && settings?.registered === false
  const balance = account?.points_balance ?? settings?.points_balance ?? null
  const usage = account?.usage ?? {}
  const recentUsage = account?.recent_usage ?? []

  const filtering = Boolean(dateFrom || dateTo || usageType)
  const range = { from: dateFrom, to: dateTo }
  const filteredUsage = filterByDateRange(usageItems, range).filter(
    (item) => !usageType || usageTypeOf(item) === usageType
  )
  const filteredUsagePoints = filteredUsage.reduce(
    (sum, item) =>
      sum + (typeof item.points === 'number' && Number.isFinite(item.points) ? item.points : 0),
    0
  )
  const filteredLedger = filterByDateRange(ledgerItems, range)
  const usageView = paginateItems(filteredUsage, usagePage, PAGE_SIZE)
  const ledgerView = paginateItems(filteredLedger, ledgerPage, PAGE_SIZE)
  const currentView = tab === 'usage' ? usageView : ledgerView
  const sourceItems = tab === 'usage' ? usageItems : ledgerItems
  const sourceTotal = tab === 'usage' ? usageTotal : ledgerTotal

  function setPage(next: number) {
    if (tab === 'usage') setUsagePage(next)
    else setLedgerPage(next)
  }

  function clearFilters() {
    setDateFrom('')
    setDateTo('')
    setUsageType('')
  }

  if (mode === 'local') {
    return (
      <div className="page">
        <PageHeader
          title="账户"
          description="单用户本地模式不使用账户与积分，也不需要绑定云端账户。"
        />
        <NoticeBanner message="单用户模式不使用账户与积分" />
        <div className="panel">
          <p className="muted">
            当前应用运行在单用户本地模式，模型由本机配置并直接调用，不经过云端计费。
          </p>
          <div className="form-actions">
            <Link to="/models" className="button button-small button-primary">
              打开模型配置
            </Link>
            <Link to="/settings" className="button button-small">
              前往设置
            </Link>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="page">
      <PageHeader
        title="账户"
        description="本机自动开户，积分由云端统一结算；所有请求经本地服务代理，不在这里保存密码。"
        actions={
          <button
            type="button"
            className="button"
            disabled={refreshing}
            onClick={() => void refreshAccount()}
          >
            {refreshing ? '刷新中…' : '刷新账户'}
          </button>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}
      {unregistered && !error ? (
        <NoticeBanner message="本机尚未绑定账户，请点击「刷新账户」重试；本地项目不受影响。" />
      ) : null}

      {loading ? (
        <Loading label="正在读取账户信息…" />
      ) : (
        <>
          <section className="account-summary">
            <div className="account-identity">
              <div>
                <span className="muted small">本机账户</span>
                <strong className="account-nickname">
                  {account?.nickname || (settings?.registered ? '已绑定账户' : '尚未绑定账户')}
                </strong>
              </div>
              <div className="meta-row">
                <Badge tone={settings?.registered ? 'ok' : 'warn'}>
                  {settings?.registered ? '已注册' : '未注册'}
                </Badge>
              </div>
            </div>

            <div className="account-stats">
              <div className="account-stat">
                <strong>{formatPoints(balance)}</strong>
                <span>当前积分</span>
              </div>
              <div className="account-stat">
                <strong>{formatPoints(usage.today_points)}</strong>
                <span>今日消耗</span>
              </div>
              <div className="account-stat">
                <strong>{formatPoints(usage.total_points)}</strong>
                <span>累计消耗</span>
              </div>
              <div className="account-stat">
                <strong>{formatPoints(usage.total_calls)}</strong>
                <span>累计调用（今日 {formatPoints(usage.today_calls)}）</span>
              </div>
            </div>
          </section>

          <section className="panel account-panel">
            <h2>最近用量</h2>
            {recentUsage.length === 0 ? (
              <EmptyState
                icon="🧾"
                title="暂无用量记录"
                description="生成大纲、插图或配音后，这里会显示最近的调用明细。"
              />
            ) : (
              <ul className="usage-list">
                {recentUsage.map((item, index) => (
                  <li key={`${item.id ?? 'recent'}-${index}`} className="usage-row">
                    <Badge tone="muted">{usageTypeLabel(item)}</Badge>
                    <span className="usage-points">{formatPoints(item.points)} 积分</span>
                    <span className="muted small">{formatTime(item.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="panel account-panel">
            <div className="account-tabs" role="tablist" aria-label="账户明细">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'usage'}
                className={`tab-button${tab === 'usage' ? ' active' : ''}`}
                onClick={() => setTab('usage')}
              >
                用量明细
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'ledger'}
                className={`tab-button${tab === 'ledger' ? ' active' : ''}`}
                onClick={() => setTab('ledger')}
              >
                钱包流水
              </button>
            </div>

            <div className="account-filters">
              <label className="field">
                <span>开始日期</span>
                <input
                  type="date"
                  value={dateFrom}
                  max={dateTo || undefined}
                  onChange={(event) => setDateFrom(event.target.value)}
                />
              </label>
              <label className="field">
                <span>结束日期</span>
                <input
                  type="date"
                  value={dateTo}
                  min={dateFrom || undefined}
                  onChange={(event) => setDateTo(event.target.value)}
                />
              </label>
              {tab === 'usage' ? (
                <label className="field">
                  <span>类型</span>
                  <select value={usageType} onChange={(event) => setUsageType(event.target.value)}>
                    <option value="">全部类型</option>
                    {USAGE_TYPE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              <button
                type="button"
                className="button button-small"
                disabled={!filtering}
                onClick={clearFilters}
              >
                清除筛选
              </button>
              <span className="muted small">
                {filtering
                  ? `已筛选：${dateFrom || dateTo ? `${dateFrom || '不限'} 至 ${dateTo || '不限'}` : '不限日期'}${
                      usageType
                        ? ` · ${
                            USAGE_TYPE_OPTIONS.find((option) => option.value === usageType)?.label ??
                            usageType
                          }`
                        : ''
                    }`
                  : '按创建时间筛选，起止日期都包含当天'}
              </span>
            </div>

            {listError ? (
              <ErrorBanner
                message={listError}
                onRetry={() => setReloadToken((current) => current + 1)}
              />
            ) : null}

            {listLoading ? (
              <Loading label={tab === 'usage' ? '正在读用量明细…' : '正在读钱包流水…'} />
            ) : sourceItems.length === 0 ? (
              <EmptyState
                icon={tab === 'usage' ? '🧾' : '💰'}
                title={tab === 'usage' ? '暂无用量明细' : '暂无钱包流水'}
                description={
                  tab === 'usage'
                    ? '还没有产生云端调用，生成内容后会逐条记录。'
                    : '充值、消费与人工调整都会记录在这里。'
                }
              />
            ) : currentView.total === 0 ? (
              <EmptyState
                icon="🔍"
                title="当前筛选条件下没有记录"
                description="请调整日期或类型条件，或点击「清除筛选」查看全部记录。"
              />
            ) : (
              <div className="table-wrap">
                {tab === 'usage' ? (
                  <>
                    <div className="usage-summary muted small">
                      共 {filteredUsage.length} 次 / {formatPoints(filteredUsagePoints)} 积分
                    </div>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>类型</th>
                          <th>积分</th>
                          <th>时间</th>
                        </tr>
                      </thead>
                      <tbody>
                        {usageView.items.map((item, index) => (
                          <tr key={`usage-${item.id ?? index}`}>
                            <td>{usageTypeLabel(item)}</td>
                            <td>{formatPoints(item.points)}</td>
                            <td className="muted small">{formatTime(item.created_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </>
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>类型</th>
                        <th>变动</th>
                        <th>余额</th>
                        <th>备注</th>
                        <th>时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ledgerView.items.map((item, index) => (
                        <tr key={`ledger-${item.id ?? index}`}>
                          <td>{ledgerTypeLabel(item.type)}</td>
                          <td
                            className={
                              typeof item.amount_points === 'number' && item.amount_points < 0
                                ? 'points-negative'
                                : 'points-positive'
                            }
                          >
                            {typeof item.amount_points === 'number'
                              ? `${item.amount_points > 0 ? '+' : ''}${item.amount_points}`
                              : '—'}
                          </td>
                          <td>{formatPoints(item.points_after)}</td>
                          <td className="muted small">{item.note || '—'}</td>
                          <td className="muted small">{formatTime(item.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}

            <div className="account-list-footer">
              <span className="muted small">
                第 {currentView.page} / {currentView.pages} 页 · 本页 {currentView.items.length} 条 ·
                筛选后共 {currentView.total} 条（云端返回 {sourceTotal} 条）
              </span>
              <div className="inline-actions">
                <button
                  type="button"
                  className="button button-small"
                  disabled={currentView.page <= 1}
                  onClick={() => setPage(currentView.page - 1)}
                >
                  上一页
                </button>
                <button
                  type="button"
                  className="button button-small"
                  disabled={currentView.page >= currentView.pages}
                  onClick={() => setPage(currentView.page + 1)}
                >
                  下一页
                </button>
              </div>
            </div>
          </section>
        </>
      )}
    </div>
  )
}
