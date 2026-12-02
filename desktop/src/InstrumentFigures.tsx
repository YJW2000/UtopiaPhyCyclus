import { useEffect, useRef, useState } from 'react'
import { editorCall, errorMessage, pollEditorTask } from './editorContract'

type Mode = 'inherit' | 'original' | 'tikz'
type ProjectMode = 'auto' | Exclude<Mode, 'inherit'>
type Figure = { id: string; kind?: string; previewOnly?: boolean; readingSha256?: string; mode: Mode; status: string; original: string; tikz: string }
const labels: Record<Mode, string> = { inherit: '跟随项目', original: '原图', tikz: '重绘图' }

type Measurement = {
  passed: boolean; message: string; dimensions?: number[]
  originalPreview?: string; candidatePreview?: string; overlayPreview?: string
}
type Reading = { preview: string; width: number; height: number; name: string }
function ReadingPreview({ source, figure, documentId, initiallyEnhanced }: {
  source: string; figure: string; documentId: string; initiallyEnhanced: boolean
}) {
  const [open, setOpen] = useState(false)
  const [enhanced, setEnhanced] = useState(initiallyEnhanced)
  const [data, setData] = useState<Reading>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const lifetime = useRef<AbortController | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => controller.abort()
  }, [source, figure, documentId])
  useEffect(() => {
    setData(undefined)
    setError('')
    if (!open) return
    const controller = new AbortController()
    let taskId: string | undefined
    async function load() {
      try {
        const task = await editorCall<{ taskId: string }>('figures.preview', { source, figure, id: documentId, enhanced })
        taskId = task.taskId
        if (controller.signal.aborted) {
          await editorCall('task.cancel', { id: taskId })
          return
        }
        const result = await pollEditorTask<Reading>(taskId, controller.signal)
        if (controller.signal.aborted) return
        if (!result.result || result.status !== 'succeeded') throw new Error(result.error || '无法预览题图。')
        setData(result.result)
      } catch (e) { if (!controller.signal.aborted) setError(errorMessage(e)) }
    }
    void load()
    return () => {
      controller.abort()
      if (taskId) void editorCall('task.cancel', { id: taskId }).catch(() => {})
    }
  }, [open, enhanced, source, figure, documentId])
  async function save() {
    const signal = lifetime.current?.signal
    if (!signal || !data || saving) return
    setSaving(true)
    setError('')
    try {
      const path = await window.utopia.saveFile('png', data.name)
      if (!path || signal.aborted) return
      const { taskId } = await editorCall<{ taskId: string }>('figures.export_png', { source, figure, id: documentId, path })
      const result = await pollEditorTask(taskId, signal)
      if (!signal.aborted && result.status !== 'succeeded') throw new Error(result.error || 'PNG 导出失败。')
    } catch (e) { if (!signal.aborted) setError(errorMessage(e)) }
    finally { setSaving(false) }
  }
  return <details className="lab-review lab-reading" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>题图预览</summary>
    <div role="group" aria-label="显示题图">
      <button type="button" className="wb-btn" aria-pressed={!enhanced} onClick={() => setEnhanced(false)}>原图</button>
      <button type="button" className="wb-btn" aria-pressed={enhanced} onClick={() => setEnhanced(true)}>清晰化预览</button>
      {enhanced && data && <button type="button" className="wb-btn" disabled={saving} onClick={() => void save()}>
        {saving ? '正在导出…' : '下载清晰化 PNG'}</button>}
    </div>
    {open && (data ? <figure><img src={data.preview} alt={enhanced ? '清晰化预览' : '原图'} />
      <figcaption>{data.width} × {data.height}</figcaption></figure> : !error && <p role="status">正在读取题图…</p>)}
    {error && <span role="alert">{error}</span>}
  </details>
}

function Review({ source, figure, documentId, onSource }: {
  source: string; figure: string; documentId: string
  onSource: (value: string, previous: string) => void
}) {
  const [bounds, setBounds] = useState('')
  const [result, setResult] = useState<{ compared: string; bounds: string; data: Measurement }>()
  const [confirmed, setConfirmed] = useState(false)
  const [running, setRunning] = useState(false)
  const [failure, setFailure] = useState('')
  const alive = useRef<AbortController | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    alive.current = controller
    return () => controller.abort()
  }, [])
  const current = result?.compared === source && result.bounds === bounds ? result.data : undefined
  async function run(verify: boolean) {
    const signal = alive.current?.signal
    if (!signal || running) return
    setRunning(true)
    setFailure('')
    try {
      const boxes = bounds.trim().split(/\n+/).filter(Boolean).map(line => {
        const fields = line.trim().split(/[,，\s]+/)
        if (fields.length !== 4 || fields.some(n => !/^\d+$/.test(n))) throw new Error('每行请输入左、上、右、下四个像素坐标。')
        return fields.map(Number)
      })
      const mode = verify ? 'verify' : 'compare'
      const { taskId } = await editorCall<{ taskId: string }>('figures.' + mode, {
        id: documentId, source, figure, roi: boxes.length ? boxes : null, confirmed,
      })
      const task = await pollEditorTask<Measurement & { source?: string }>(taskId, signal)
      if (signal.aborted) return
      if (task.status !== 'succeeded' || !task.result) throw new Error(task.error || '仪器图比对未完成。')
      if (verify && task.result.source) onSource(task.result.source, source)
      else {
        setResult({ compared: source, bounds, data: task.result })
        setConfirmed(false)
      }
    } catch (e) { if (!signal.aborted) setFailure(errorMessage(e)) }
    finally { if (!signal.aborted) setRunning(false) }
  }
  return <details className="lab-review"><summary>对照与验收</summary>
    <label>关键局部像素框（每行一组 左,上,右,下）
      <textarea value={bounds} rows={2} onChange={e => setBounds(e.target.value)} /></label>
    <button type="button" className="wb-btn" disabled={running} onClick={() => void run(false)}>
      {running ? '正在比对…' : '对照两幅图'}</button>
    {current && <>
      <p role="status">{current.message} {current.dimensions?.join(' × ')}</p>
      <div className="lab-preview-strip">
        {([['原图', current.originalPreview], ['重绘图', current.candidatePreview], ['叠图', current.overlayPreview]] as const)
          .map(([label, url]) => url && <figure key={label}><img alt={label} src={url} /><figcaption>{label}</figcaption></figure>)}
      </div>
      {current.passed && <>
        <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
          已核对刻度、读数、端子、标注及选项差异</label>
        <button type="button" className="wb-btn" disabled={!confirmed || running} onClick={() => void run(true)}>核准重绘图</button>
      </>}
    </>}
    {failure && <span role="alert">{failure}</span>}
  </details>
}

export function InstrumentSettings() {
  const [mode, setMode] = useState<ProjectMode>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    editorCall<{ mode: ProjectMode }>('figures.settings')
      .then(next => { if (active) setMode(next.mode) })
      .catch(e => { if (active) setError(errorMessage(e)) })
    return () => { active = false }
  }, [])
  async function save(choice: ProjectMode) {
    setBusy(true)
    try {
      const result = await editorCall<{ mode: ProjectMode }>('figures.settings', { mode: choice })
      setMode(result.mode)
      setError('')
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  return <section className="mc-card" aria-label="仪器图默认版本">
    <h2>仪器图默认版本</h2>
    <div className="settings-row-actions" role="group" aria-label="项目图版">
      {(['auto', 'original', 'tikz'] as const).map(value => <button type="button" key={value}
        aria-pressed={mode === value} disabled={busy} onClick={() => void save(value)}>
        {mode === value ? '✓ ' : ''}{value === 'auto' ? '自动（线稿用重绘，实物用原图）' : labels[value]}</button>)}
    </div>
    {error && <p role="alert">{error}</p>}
  </section>
}

export function InstrumentFigures({ source, documentId, onSource }: {
  source: string; documentId: string; onSource: (source: string, original: string) => void
}) {
  const [figures, setFigures] = useState<Figure[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const latest = useRef(source)
  latest.current = source
  useEffect(() => {
    let active = true
    if (!source.includes('\\includegraphics') && !source.includes('%<utopia-instrument ')) { setFigures([]); setError(''); return }
    const timer = window.setTimeout(() => {
      editorCall<Figure[]>('figures.list', { source, id: documentId })
        .then(items => { if (active) { setFigures(items); setError('') } })
        .catch(e => { if (active) setError(errorMessage(e)) })
    }, 150)
    return () => { active = false; window.clearTimeout(timer) }
  }, [source, documentId])

  async function select(figure: string, choice: { mode: Mode } | { kind: string }) {
    setBusy(true)
    try {
      const result = await editorCall<{ source: string }>('figures.select', { source, figure, ...choice })
      if (source === latest.current) onSource(result.source, source)
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  if ((!source.includes('\\includegraphics') && !source.includes('%<utopia-instrument ')) || (!figures.length && !error)) return null
  return <div className="lab-figure-controls" aria-label="仪器图版本">
    {figures.map((item, i) => <div className="lab-figure-row" key={item.id}>
      <strong>{item.previewOnly ? '题图' : '仪器图'} {i + 1}</strong>
      {item.previewOnly || <><div role="group" aria-label={'仪器图 ' + (i + 1) + ' 版本'}>
        {(['inherit', 'original', 'tikz'] as const).map(value => <button type="button" key={value}
          className="wb-btn" aria-pressed={value === item.mode} disabled={busy || (value === 'tikz' && !item.tikz)}
          onClick={() => void select(item.id, { mode: value })}>{labels[value]}</button>)}
      </div>
      <span>{!item.tikz ? '只有原图' : item.status === 'verified' ? '像素核验通过' : '已保存重绘 · 像素待核验'}</span>
      {item.tikz && <select aria-label={'仪器图 ' + (i + 1) + ' 类型'} value={item.kind || 'photo'} disabled={busy}
        onChange={e => void select(item.id, { kind: e.target.value })}>
        <option value="diagram">可复刻线稿</option><option value="photo">实物图</option>
        <option value="unreproducible">无法可靠复刻</option>
      </select>}
      {item.tikz && <Review source={source} figure={item.id} documentId={documentId} onSource={onSource} />}</>}
      <ReadingPreview key={item.readingSha256 || item.id} source={source} figure={item.id}
        documentId={documentId} initiallyEnhanced={Boolean(item.readingSha256)} />
    </div>)}
    {error && <span role="alert">{error}</span>}
  </div>
}
