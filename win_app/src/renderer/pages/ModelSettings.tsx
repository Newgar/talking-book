import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { ModelSettings as ModelSettingsData, ModelSettingsKind } from '../../shared/types'
import { modelSettingsApi, toChineseError } from '../api/local'
import { useAppMode } from '../context/AppModeContext'
import {
  buildModelSettingsPatch,
  toModelDraft,
  validateModelDraft,
  type ModelDraft
} from '../lib/modelSettings'
import {
  Badge,
  ErrorBanner,
  Loading,
  NoticeBanner,
  PageHeader
} from '../components/ui'

interface TestState {
  ok: boolean
  message: string
}

function testMessage(state?: TestState) {
  if (!state) return null
  return (
    <span className={`test-result ${state.ok ? 'test-ok' : 'test-error'}`}>
      {state.ok ? '✓ ' : '✕ '}
      {state.message}
    </span>
  )
}

export function ModelSettings() {
  const { mode } = useAppMode()
  const [saved, setSaved] = useState<ModelSettingsData | null>(null)
  const [draft, setDraft] = useState<ModelDraft | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [testing, setTesting] = useState<ModelSettingsKind | null>(null)
  const [testResults, setTestResults] = useState<
    Partial<Record<ModelSettingsKind, TestState>>
  >({})

  const localMode = mode === 'local'

  const load = useCallback(async () => {
    if (!localMode) return
    setLoading(true)
    setError('')
    try {
      const value = await modelSettingsApi.get()
      setSaved(value)
      setDraft(toModelDraft(value))
      setTestResults({})
    } catch (loadError) {
      setSaved(null)
      setDraft(null)
      setError(toChineseError(loadError))
    } finally {
      setLoading(false)
    }
  }, [localMode])

  useEffect(() => {
    void load()
  }, [load])

  if (!localMode) {
    return (
      <div className="page">
        <PageHeader
          title="模型配置"
          description="云端模式由管理员统一配置模型，本机不保存上游密钥。"
        />
        <NoticeBanner message="云端模式由管理员配置模型" />
        <div className="panel">
          <p className="muted">
            当前为云端多用户模式，模型由服务端管理员维护；本机只转发业务请求，
            不接触任何上游 API Key。
          </p>
          <div className="form-actions">
            <Link to="/books" className="button button-small">
              返回绘本列表
            </Link>
          </div>
        </div>
      </div>
    )
  }

  function setGroup<K extends 'chat' | 'image' | 'tts'>(
    group: K,
    patch: Partial<ModelDraft[K]>
  ) {
    setDraft((current) => {
      if (!current) return current
      const next = { ...current[group], ...patch } as ModelDraft[K]
      return { ...current, [group]: next }
    })
  }

  async function save() {
    if (!saved || !draft) return
    setError('')
    setNotice('')
    const validation = validateModelDraft(draft)
    if (validation) {
      setError(validation)
      return
    }
    const patch = buildModelSettingsPatch(saved, draft)
    if (Object.keys(patch).length === 0) {
      setNotice('没有需要保存的修改')
      return
    }
    setSaving(true)
    try {
      await modelSettingsApi.update(patch)
      // 已保存的密钥不会回显；提交成功后清空输入框并标记为已保存。
      const nextDraft: ModelDraft = {
        ...draft,
        chat: { ...draft.chat, api_key: '' },
        image: { ...draft.image, api_key: '' },
        tts: { ...draft.tts, api_key: '' }
      }
      const nextSaved: ModelSettingsData = {
        chat: {
          base_url: patch.chat?.base_url ?? saved.chat.base_url,
          model: patch.chat?.model ?? saved.chat.model,
          timeout: patch.chat?.timeout ?? saved.chat.timeout,
          has_key: saved.chat.has_key || Boolean(patch.chat?.api_key)
        },
        image: {
          base_url: patch.image?.base_url ?? saved.image.base_url,
          model: patch.image?.model ?? saved.image.model,
          size: patch.image?.size ?? saved.image.size,
          timeout: patch.image?.timeout ?? saved.image.timeout,
          has_key: saved.image.has_key || Boolean(patch.image?.api_key)
        },
        tts: {
          provider: patch.tts?.provider ?? saved.tts.provider,
          base_url: patch.tts?.base_url ?? saved.tts.base_url,
          model: patch.tts?.model ?? saved.tts.model,
          voice: patch.tts?.voice ?? saved.tts.voice,
          has_key: saved.tts.has_key || Boolean(patch.tts?.api_key)
        },
        concurrency: patch.concurrency ?? saved.concurrency
      }
      setSaved(nextSaved)
      setDraft(nextDraft)
      setTestResults({})
      setNotice('模型配置已保存')
      try {
        const fresh = await modelSettingsApi.get()
        setSaved(fresh)
        setDraft(toModelDraft(fresh))
      } catch {
        // 保存已经成功，回读失败不影响使用；保留本地合并结果。
      }
    } catch (saveError) {
      setError(toChineseError(saveError))
    } finally {
      setSaving(false)
    }
  }

  async function test(kind: ModelSettingsKind) {
    setTesting(kind)
    setTestResults((current) => {
      const next = { ...current }
      delete next[kind]
      return next
    })
    try {
      const result = await modelSettingsApi.test(kind)
      setTestResults((current) => ({ ...current, [kind]: result }))
    } catch (testError) {
      setTestResults((current) => ({
        ...current,
        [kind]: { ok: false, message: toChineseError(testError) }
      }))
    } finally {
      setTesting(null)
    }
  }

  function apiKeyPlaceholder(hasKey: boolean): string {
    return hasKey ? '已保存，留空不修改' : '请输入 API Key'
  }

  return (
    <div className="page">
      <PageHeader
        title="模型配置"
        description="单用户本地模式：文本、图片与语音模型都直接由本机服务调用。"
        actions={
          <button type="button" className="button" onClick={() => void load()} disabled={loading}>
            重新读取
          </button>
        }
      />

      <NoticeBanner message="本机模式：密钥只保存在本地服务，不会下发给界面，也不会同步到云端。" />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {notice ? <NoticeBanner message={notice} /> : null}

      {loading ? (
        <Loading label="正在读取模型配置…" />
      ) : !draft || !saved ? (
        <div className="panel">
          <p className="muted">暂时无法读取模型配置，请确认本地服务已启动后重试。</p>
        </div>
      ) : (
        <form
          className="model-settings"
          onSubmit={(event) => {
            event.preventDefault()
            void save()
          }}
        >
          <section className="panel">
            <div className="model-group-header">
              <div>
                <h2>文本模型</h2>
                <p className="muted small">大纲、页面文字与提示词生成。</p>
              </div>
              <Badge tone={saved.chat.has_key ? 'ok' : 'warn'}>
                {saved.chat.has_key ? '已保存密钥' : '未配置密钥'}
              </Badge>
            </div>

            <div className="field-row">
              <label className="field">
                <span>接口地址（Base URL）</span>
                <input
                  value={draft.chat.base_url}
                  placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
                  onChange={(event) => setGroup('chat', { base_url: event.target.value })}
                />
              </label>
              <label className="field">
                <span>模型名称</span>
                <input
                  value={draft.chat.model}
                  placeholder="qwen-plus"
                  onChange={(event) => setGroup('chat', { model: event.target.value })}
                />
              </label>
            </div>

            <div className="field-row">
              <label className="field">
                <span>API Key</span>
                <input
                  type="password"
                  autoComplete="off"
                  value={draft.chat.api_key}
                  placeholder={apiKeyPlaceholder(saved.chat.has_key)}
                  onChange={(event) => setGroup('chat', { api_key: event.target.value })}
                />
              </label>
              <label className="field">
                <span>超时（秒，1–600）</span>
                <input
                  type="number"
                  min={1}
                  max={600}
                  className="number-input"
                  value={draft.chat.timeout}
                  onChange={(event) => setGroup('chat', { timeout: Number(event.target.value) })}
                />
              </label>
            </div>

            <div className="inline-actions">
              <button
                type="button"
                className="button button-small"
                disabled={testing !== null}
                onClick={() => void test('chat')}
              >
                {testing === 'chat' ? '测试中…' : '测试连接'}
              </button>
              {testMessage(testResults.chat)}
            </div>
          </section>

          <section className="panel">
            <div className="model-group-header">
              <div>
                <h2>图片模型</h2>
                <p className="muted small">封面与页面插图生成。</p>
              </div>
              <Badge tone={saved.image.has_key ? 'ok' : 'warn'}>
                {saved.image.has_key ? '已保存密钥' : '未配置密钥'}
              </Badge>
            </div>

            <div className="field-row">
              <label className="field">
                <span>接口地址（Base URL）</span>
                <input
                  value={draft.image.base_url}
                  placeholder="https://dashscope.aliyuncs.com"
                  onChange={(event) => setGroup('image', { base_url: event.target.value })}
                />
              </label>
              <label className="field">
                <span>模型名称</span>
                <input
                  value={draft.image.model}
                  placeholder="wanx-v1"
                  onChange={(event) => setGroup('image', { model: event.target.value })}
                />
              </label>
            </div>

            <div className="field-row">
              <label className="field">
                <span>API Key</span>
                <input
                  type="password"
                  autoComplete="off"
                  value={draft.image.api_key}
                  placeholder={apiKeyPlaceholder(saved.image.has_key)}
                  onChange={(event) => setGroup('image', { api_key: event.target.value })}
                />
              </label>
              <label className="field">
                <span>尺寸</span>
                <input
                  value={draft.image.size}
                  placeholder="1024x1024"
                  onChange={(event) => setGroup('image', { size: event.target.value })}
                />
              </label>
            </div>

            <label className="field">
              <span>超时（秒，1–600）</span>
              <input
                type="number"
                min={1}
                max={600}
                className="number-input"
                value={draft.image.timeout}
                onChange={(event) => setGroup('image', { timeout: Number(event.target.value) })}
              />
            </label>

            <div className="inline-actions">
              <button
                type="button"
                className="button button-small"
                disabled={testing !== null}
                onClick={() => void test('image')}
              >
                {testing === 'image' ? '测试中…' : '测试连接'}
              </button>
              {testMessage(testResults.image)}
            </div>
          </section>

          <section className="panel">
            <div className="model-group-header">
              <div>
                <h2>语音模型</h2>
                <p className="muted small">角色试音与页面配音。</p>
              </div>
              <Badge tone={saved.tts.has_key ? 'ok' : 'warn'}>
                {saved.tts.has_key ? '已保存密钥' : '未配置密钥'}
              </Badge>
            </div>

            <div className="field-row">
              <label className="field">
                <span>服务商</span>
                <input
                  value={draft.tts.provider}
                  placeholder="bailian"
                  onChange={(event) => setGroup('tts', { provider: event.target.value })}
                />
              </label>
              <label className="field">
                <span>接口地址（Base URL）</span>
                <input
                  value={draft.tts.base_url}
                  placeholder="https://dashscope.aliyuncs.com"
                  onChange={(event) => setGroup('tts', { base_url: event.target.value })}
                />
              </label>
            </div>

            <div className="field-row">
              <label className="field">
                <span>模型名称</span>
                <input
                  value={draft.tts.model}
                  placeholder="cosyvoice-v1"
                  onChange={(event) => setGroup('tts', { model: event.target.value })}
                />
              </label>
              <label className="field">
                <span>默认音色</span>
                <input
                  value={draft.tts.voice}
                  placeholder="longxiaochun"
                  onChange={(event) => setGroup('tts', { voice: event.target.value })}
                />
              </label>
            </div>

            <label className="field">
              <span>API Key</span>
              <input
                type="password"
                autoComplete="off"
                value={draft.tts.api_key}
                placeholder={apiKeyPlaceholder(saved.tts.has_key)}
                onChange={(event) => setGroup('tts', { api_key: event.target.value })}
              />
            </label>

            <div className="inline-actions">
              <button
                type="button"
                className="button button-small"
                disabled={testing !== null}
                onClick={() => void test('tts')}
              >
                {testing === 'tts' ? '测试中…' : '测试连接'}
              </button>
              {testMessage(testResults.tts)}
            </div>
          </section>

          <section className="panel">
            <h2>任务并发</h2>
            <label className="field">
              <span>并发数（1–16）</span>
              <input
                type="number"
                min={1}
                max={16}
                className="number-input"
                value={draft.concurrency}
                onChange={(event) =>
                  setDraft((current) =>
                    current
                      ? { ...current, concurrency: Number(event.target.value) }
                      : current
                  )
                }
              />
            </label>
            <p className="muted small">
              测试连接使用已保存的配置；如果刚改过参数，请先保存再测试。
            </p>
            <div className="form-actions">
              <Link to="/books" className="button button-small">
                返回绘本列表
              </Link>
              <button
                type="submit"
                className="button button-small button-primary"
                disabled={saving}
              >
                {saving ? '保存中…' : '保存配置'}
              </button>
            </div>
          </section>
        </form>
      )}
    </div>
  )
}
