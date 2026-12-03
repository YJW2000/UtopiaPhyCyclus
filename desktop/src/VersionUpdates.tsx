import { useEffect, useRef, useState } from 'react'
import './version-updates.css'

export interface VersionStatus {
  currentVersion: string
  supported: boolean
  available: boolean
  latest: {version: string; notes: string; publishedAt: string; size: number} | null
  error: string
  prompt?: boolean
}

export function useVersionUpdates(prepare: () => Promise<void>) {
  const [status, setStatus] = useState<VersionStatus>()
  const [checking, setChecking] = useState(false)
  const [stage, setStage] = useState<'downloading' | 'restarting' | null>(null)
  const [progress, setProgress] = useState(0)
  const [failure, setFailure] = useState('')
  const [interacted, setInteracted] = useState(false)
  const started = useRef(false)
  const installing = useRef(false)
  const prepareLatest = useRef(prepare)
  prepareLatest.current = prepare

  async function install() {
    if (installing.current) return
    installing.current = true
    setInteracted(true)
    setFailure('')
    setProgress(0)
    setStage('downloading')
    try {
      await window.utopia.downloadUpdate()
      setStage('restarting')
      await prepareLatest.current()
      await window.utopia.restartForUpdate()
    } catch (error) {
      setFailure(String(error instanceof Error ? error.message : error).replace(/^Error invoking remote method '[^']+': Error: /, ''))
      setStage(null)
      installing.current = false
    }
  }

  async function check(startup = false) {
    setChecking(true)
    setFailure('')
    try {
      const result = await window.utopia.checkUpdate(startup)
      setStatus(result)
      if (result.prompt) void install()
    } catch {
      setFailure('无法连接版本更新服务，请重试。')
    } finally {
      setChecking(false)
    }
  }

  useEffect(() => {
    if (!window.utopia.checkUpdate) return
    const unsubscribe = window.utopia.onUpdateProgress(setProgress)
    if (!started.current) {
      started.current = true
      void check(true)
    }
    return unsubscribe
  }, [])

  return { status, checking, stage, progress, failure, interacted, check, install }
}

type Updates = ReturnType<typeof useVersionUpdates>

function UpdateProgress({ updates }: { updates: Updates }) {
  return <div role="status" className="version-update-progress">
    {updates.stage === 'restarting' ? '正在保存工作稿并重启…' : `正在下载更新 · ${updates.progress}%`}
    {updates.stage === 'downloading' && <progress aria-label="更新下载进度" max={100} value={updates.progress} />}
  </div>
}

export function VersionUpdateSettings({ updates }: { updates: Updates }) {
  const { status, stage, failure, checking, check, install } = updates
  const release = status?.latest
  return <section className="mc-card">
    <h2>版本更新</h2>
    {status && <p>当前版本　{status.currentVersion}
      {release && <>　·　最新发行版　{release.version} · {new Date(release.publishedAt).toLocaleDateString('zh-CN')}</>}
    </p>}
    {release?.notes && <details><summary>更新说明</summary><p className="version-update-notes">{release.notes}</p></details>}
    {checking && <p role="status">正在检查更新…</p>}
    {!checking && status?.supported && !status.available && !status.error &&
      <p role="status">{release ? '当前版本已是最新版。' : '暂无可用发行版。'}</p>}
    {status && !status.supported && <p>Windows 安装版支持应用内更新。</p>}
    {(failure || status?.error) && <p role="status">{failure || status?.error}</p>}
    {status?.available && <p>安装包大小约 {Math.ceil((release?.size || 0) / 1024 ** 2)} MB</p>}
    {stage && <UpdateProgress updates={updates} />}
    <div className="settings-row-actions">
      {status?.supported !== false && <button type="button" disabled={checking || Boolean(stage)} onClick={() => void check()}>检查更新</button>}
      {status?.available && <button type="button" disabled={checking || Boolean(stage)} onClick={() => void install()}>下载并重启</button>}
    </div>
  </section>
}

export function VersionUpdateNotice({ updates, showingSettings }: { updates: Updates; showingSettings: boolean }) {
  if (showingSettings || (!updates.stage && !(updates.interacted && updates.failure))) return null
  return <div className="version-update-notice">
    {updates.stage ? <UpdateProgress updates={updates} /> : <>
      <span role="status">{updates.failure}</span>
      <button type="button" onClick={() => void updates.install()}>重试更新</button>
    </>}
  </div>
}
