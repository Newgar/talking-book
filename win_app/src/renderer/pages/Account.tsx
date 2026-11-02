import { useCallback, useEffect, useState } from 'react'
import type {
  AccountInfo,
  AccountUsageItem,
  AppSettings,
  WalletLedgerItem
} from '../../shared/types'
import { accountApi, settingsApi, toChineseError } from '../api/local'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'

type Tab = 'usage' | 'ledger'

const PAGE_SIZE = 20
/** win_py 单页上限 200 条，加载更多时最多取这么多。 */
const MAX_ROWS = 200

const MODALITY_LABEL: Record<string, string> = {
  image: '插图',
  images: '插图',
  tts: '配音',
  audio: '配音',
  text: '文案',
  outline: '大纲',
  chat: '对话',
  video: '视频'
}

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

function modalityLabel(value?: string): string {
  const key = (value || '').trim().toLowerCase()
  if (!key) return '未知'
  return MODALITY_LABEL[key] || value || '未知'
}

function ledgerTypeLabel(value?: string): string {
  const key = (value || '').trim().toLowerCase()
  if (!key) return '其他'
  return LEDGER_TYPE_LABEL[key] || value || '其他'
}

export function Account() {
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
  const [loadingMore, setLoadingMore] = useState(false)
  const [listError, setListError] = useState('')

  const load = useCallback(async () => {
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
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    let cancelled = false

    async function loadFirstPage() {
      setListError('')
      setListLoading(true)
      try {
        if (tab === 'usage') {
          const page = await accountApi.usage(PAGE_SIZE, 0)
          if (cancelled) return
          setUsageItems(page.items)
          setUsageTotal(page.total)
        } else {
          const page = await accountApi.ledger(PAGE_SIZE)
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
  }, [tab, reloadToken])

  async function refreshAccount() {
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

  async function loadMore() {
    if (loadingMore) return
    setLoadingMore(true)
    setListError('')
    try {
      if (tab === 'usage') {
        const page = await accountApi.usage(PAGE_SIZE, usageItems.length)
        setUsageItems((current) => [...current, ...page.items])
        setUsageTotal(page.total)
      } else {
        const page = await accountApi.ledger(Math.min(MAX_ROWS, ledgerItems.length + PAGE_SIZE))
        setLedgerItems(page.items)
        setLedgerTotal(page.total)
      }
    } catch (loadError) {
      setListError(toChineseError(loadError))
    } finally {
      setLoadingMore(false)
    }
  }

  const unregistered = settings?.registered === false
  const deviceMasked = account?.device_id_masked || settings?.device_id_masked || ''
  const balance = account?.points_balance ?? settings?.points_balance ?? null
  const usage = account?.usage ?? {}
  const recentUsage = account?.recent_usage ?? []

  const currentItems = tab === 'usage' ? usageItems : ledgerItems
  const currentTotal = tab === 'usage' ? usageTotal : ledgerTotal
  const hasMore = currentItems.length < Math.min(currentTotal, MAX_ROWS)

  return (
    <div className="page">
      <PageHeader
        title="账户"
        description="本机按硬件码自动开户，积分由云端统一结算；所有请求经本地服务代理，不在这里保存密码。"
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
                <span className="muted small">
                  设备号 {deviceMasked || '读取中…'}
                </span>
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
                    <Badge tone="muted">{modalityLabel(item.modality)}</Badge>
                    <span className="usage-model" title={item.model || ''}>
                      {item.model || '未记录模型'}
                    </span>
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

            {listError ? (
              <ErrorBanner
                message={listError}
                onRetry={() => setReloadToken((current) => current + 1)}
              />
            ) : null}

            {listLoading ? (
              <Loading label={tab === 'usage' ? '正在读用量明细…' : '正在读钱包流水…'} />
            ) : currentItems.length === 0 ? (
              <EmptyState
                icon={tab === 'usage' ? '🧾' : '💰'}
                title={tab === 'usage' ? '暂无用量明细' : '暂无钱包流水'}
                description={
                  tab === 'usage'
                    ? '还没有产生云端调用，生成内容后会逐条记录。'
                    : '充值、消费与人工调整都会记录在这里。'
                }
              />
            ) : (
              <div className="table-wrap">
                {tab === 'usage' ? (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>模态</th>
                        <th>模型</th>
                        <th>积分</th>
                        <th>时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usageItems.map((item, index) => (
                        <tr key={`usage-${item.id ?? index}`}>
                          <td>{modalityLabel(item.modality)}</td>
                          <td>{item.model || '未记录模型'}</td>
                          <td>{formatPoints(item.points)}</td>
                          <td className="muted small">{formatTime(item.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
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
                      {ledgerItems.map((item, index) => (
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
                已显示 {currentItems.length} / 共 {currentTotal} 条
              </span>
              {hasMore ? (
                <button
                  type="button"
                  className="button button-small"
                  disabled={loadingMore}
                  onClick={() => void loadMore()}
                >
                  {loadingMore ? '加载中…' : '加载更多'}
                </button>
              ) : null}
            </div>
          </section>
        </>
      )}
    </div>
  )
}
