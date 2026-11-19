import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { AppSettings, TemplateInfo } from '../../shared/types'
import { checkCloudConnection } from '../api/cloud'
import {
  accountApi,
  local,
  resolveLocalBaseUrl,
  settingsApi,
  templatesApi,
  toChineseError
} from '../api/local'
import {
  Badge,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'
import { useAppMode } from '../context/AppModeContext'

export function Settings() {
  const { mode } = useAppMode()
  const [settings, setSettings] = useState<AppSettings | null>(null)
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [localOnline, setLocalOnline] = useState<boolean | null>(null)
  const [saving, setSaving] = useState(false)

  const [cloudUrl, setCloudUrl] = useState('')
  const [defaultTemplate, setDefaultTemplate] = useState('')
  const [concurrency, setConcurrency] = useState(2)

  const [cloudCheck, setCloudCheck] = useState('')
  const [checking, setChecking] = useState(false)

  const [refreshing, setRefreshing] = useState(false)
  const [accountError, setAccountError] = useState('')
  const [accountMessage, setAccountMessage] = useState('')

  const meta = typeof window === 'undefined' ? undefined : window.api?.meta
  const localBaseUrl = resolveLocalBaseUrl()

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    const [settingsResult, templateResult, healthResult] = await Promise.allSettled([
      settingsApi.get(),
      templatesApi.list(),
      local.get<{ status: string }>('/health')
    ])

    setLocalOnline(healthResult.status === 'fulfilled' && healthResult.value?.status === 'ok')

    if (settingsResult.status === 'fulfilled') {
      const value = settingsResult.value
      setSettings(value)
      setCloudUrl(value.cloud_base_url)
      setDefaultTemplate(value.default_template)
      setConcurrency(value.concurrency)
    } else {
      setSettings(null)
      setError(toChineseError(settingsResult.reason))
    }

    if (templateResult.status === 'fulfilled') {
      setTemplates(templateResult.value)
    } else {
      setTemplates([])
    }
    setLoading(false)
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function save(event: FormEvent) {
    event.preventDefault()
    setError('')
    setNotice('')
    if (mode === 'cloud' && !cloudUrl.trim()) {
      setError('请填写云端地址')
      return
    }
    if (concurrency < 1 || concurrency > 16) {
      setError('并发数必须在 1–16 之间')
      return
    }
    setSaving(true)
    try {
      const updated = await settingsApi.update(
        mode === 'local'
          ? { default_template: defaultTemplate, concurrency }
          : {
              cloud_base_url: cloudUrl.trim(),
              default_template: defaultTemplate,
              concurrency
            }
      )
      setSettings(updated)
      setCloudUrl(updated.cloud_base_url)
      setDefaultTemplate(updated.default_template)
      setConcurrency(updated.concurrency)
      setNotice('设置已保存')
    } catch (saveError) {
      setError(toChineseError(saveError))
    } finally {
      setSaving(false)
    }
  }

  async function testCloud() {
    setChecking(true)
    setCloudCheck('')
    const result = await checkCloudConnection(cloudUrl)
    setCloudCheck(result.message)
    setChecking(false)
  }

  async function refreshAccount() {
    setRefreshing(true)
    setAccountError('')
    setAccountMessage('')
    setNotice('')
    try {
      const result = await accountApi.refresh()
      setAccountMessage(
        result.registered
          ? '账户已刷新'
          : '云端暂不可达，本机尚未绑定账户；本地项目不受影响，可稍后重试'
      )
      await load()
    } catch (refreshError) {
      setAccountError(toChineseError(refreshError))
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="设置"
        description={
          mode === 'local'
            ? '单用户本地模式：本地服务地址、并发数与默认模板；模型与密钥请在「模型配置」中维护。'
            : '云端地址用于本机账户开户与生成任务；本地地址由桌面外壳自动分配，通常无需修改。'
        }
        actions={
          <button type="button" className="button" onClick={() => void load()} disabled={loading}>
            重新读取
          </button>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}
      {meta?.error ? <ErrorBanner message={`本地服务启动失败：${meta.error}`} /> : null}

      {loading ? (
        <Loading label="正在读取设置…" />
      ) : (
        <div className="settings-layout">
          <form className="panel" onSubmit={save}>
            <h2>连接配置</h2>

            {mode === 'cloud' ? (
              <>
                <label className="field">
                  <span>云端地址</span>
                  <input
                    value={cloudUrl}
                    placeholder="http://127.0.0.1:8000/api/v1"
                    onChange={(event) => setCloudUrl(event.target.value)}
                  />
                </label>
                <div className="inline-actions">
                  <button
                    type="button"
                    className="button button-small"
                    disabled={checking}
                    onClick={() => void testCloud()}
                  >
                    {checking ? '检测中…' : '测试云端连接'}
                  </button>
                  {cloudCheck ? <span className="muted small">{cloudCheck}</span> : null}
                </div>
              </>
            ) : null}

            <label className="field">
              <span>本地服务地址（只读）</span>
              <input value={localBaseUrl} readOnly />
            </label>
            <div className="meta-row">
              <Badge tone={localOnline ? 'ok' : 'error'}>
                {localOnline === null ? '检测中' : localOnline ? '本地服务正常' : '本地服务不可达'}
              </Badge>
              <Badge tone={meta?.token ? 'ok' : 'warn'}>
                {meta?.token ? '本地令牌已注入' : '本地令牌未获取'}
              </Badge>
              {meta ? <span className="muted small">版本 {meta.version}</span> : null}
            </div>

            <label className="field">
              <span>并发数（1–16）</span>
              <input
                type="number"
                min={1}
                max={16}
                className="number-input"
                value={concurrency}
                onChange={(event) => setConcurrency(Number(event.target.value))}
              />
            </label>

            <label className="field">
              <span>默认模板</span>
              <select
                value={defaultTemplate}
                onChange={(event) => setDefaultTemplate(event.target.value)}
              >
                {templates.length === 0 ? (
                  <option value="peppa-zoo">peppa-zoo（内置）</option>
                ) : (
                  templates.map((template) => (
                    <option key={template.id} value={template.id}>
                      {template.name}（{template.id}）
                    </option>
                  ))
                )}
              </select>
            </label>

            <div className="field">
              <span>可用模板</span>
              {templates.length === 0 ? (
                <p className="muted small">模板目录为空，或本地服务不可达。</p>
              ) : (
                <ul className="path-list">
                  {templates.map((template) => (
                    <li key={template.id}>
                      <code>{template.name}</code>
                      {template.id === defaultTemplate ? <Badge tone="ok">默认</Badge> : null}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="field">
              <span>数据目录</span>
              <code className="path-text">{settings?.data_dir || '—'}</code>
            </div>

            <div className="form-actions">
              <button type="submit" className="button button-primary" disabled={saving || !settings}>
                {saving ? '保存中…' : '保存设置'}
              </button>
            </div>
          </form>

          {mode === 'cloud' ? (
            <section className="panel">
              <h2>本机账户</h2>
              <p className="muted">
                本机自动开户，无需邮箱或密码。云端不可达时仍可编辑、导出本地项目。
              </p>
              <div className="meta-row">
                <Badge tone={settings?.registered ? 'ok' : 'warn'}>
                  {settings?.registered ? '已注册' : '未注册'}
                </Badge>
              </div>

              <div className="field">
                <span>积分余额</span>
                <strong className="account-balance">
                  {typeof settings?.points_balance === 'number'
                    ? settings.points_balance
                    : '—'}
                </strong>
              </div>

              {accountError ? (
                <ErrorBanner message={accountError} onRetry={() => void refreshAccount()} />
              ) : null}
              {accountMessage ? <NoticeBanner message={accountMessage} /> : null}
              {settings && !settings.registered && !accountError && !accountMessage ? (
                <p className="muted small">
                  本机尚未绑定账户，请点击「刷新账户」重试；本地项目不受影响。
                </p>
              ) : null}

              <div className="form-actions">
                <Link to="/account" className="button button-small">
                  查看账户明细
                </Link>
                <button
                  type="button"
                  className="button button-small button-primary"
                  disabled={refreshing}
                  onClick={() => void refreshAccount()}
                >
                  {refreshing ? '刷新中…' : '刷新账户'}
                </button>
              </div>
            </section>
          ) : (
            <section className="panel">
              <h2>模型配置</h2>
              <p className="muted">
                单用户本地模式不使用账户与积分；文本、图片与语音模型都在本机配置。
                密钥只保存在本地服务，不会下发给界面，也不会上传云端。
              </p>
              <div className="form-actions">
                <Link to="/models" className="button button-small button-primary">
                  去配置模型
                </Link>
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  )
}
