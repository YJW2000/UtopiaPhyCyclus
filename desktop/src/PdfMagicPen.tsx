import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { resolveQuickNotes } from './MagicPenSettings'
import './pdf-magic-pen.css'

export type InkPoint = { x: number; y: number }
export type InkRect = [number, number, number, number]
export type PdfMark = { id: string; page: number; points: InkPoint[]; note: string; kind?: 'note' | 'mark'; rects?: InkRect[]; quote?: string }
export type NoteMode = 'choose' | 'note' | 'magic'

const MAX_PATHS = 4
const MAX_MARKS = 40
export const MAX_INK_POINTS = 240
const NOTE_LIMIT = 4000

type MarkStore = { path: string; marks: PdfMark[] }[]

function isPoint(point: unknown): point is InkPoint {
  if (!point || typeof point !== 'object') return false
  const { x, y } = point as InkPoint
  return Number.isFinite(x) && x >= 0 && x <= 1 && Number.isFinite(y) && y >= 0 && y <= 1
}

export function readMarks(key: string | undefined): MarkStore {
  if (!key) return []
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    if (!Array.isArray(value)) return []
    return value.slice(-MAX_PATHS).filter(entry => entry && typeof entry.path === 'string' && Array.isArray(entry.marks))
      .map(entry => ({
        path: entry.path,
        marks: entry.marks.slice(-MAX_MARKS).filter((mark: PdfMark) => mark && typeof mark.id === 'string' &&
          Number.isInteger(mark.page) && mark.page > 0 && typeof mark.note === 'string' && mark.note.length <= NOTE_LIMIT && Array.isArray(mark.points) &&
          mark.points.length > 0 && mark.points.length <= MAX_INK_POINTS && mark.points.every(isPoint)),
      }))
  } catch {
    return []
  }
}

export function saveMarks(key: string | undefined, path: string, store: MarkStore, marks: PdfMark[]): MarkStore {
  const next = store.filter(item => item.path !== path)
  if (marks.length) next.push({ path, marks: marks.slice(-MAX_MARKS) })
  if (next.length > MAX_PATHS) next.shift()
  try {
    if (key) localStorage.setItem(key, JSON.stringify(next))
  } catch {
    // Keep current annotations available if the profile's quota is full.
  }
  return next
}

export function inkBounds(points: InkPoint[], width: number, height: number): InkRect {
  const xs = points.map(point => point.x), ys = points.map(point => point.y)
  // Give a tap or short underline enough text context for source mapping.
  const padX = 18 / width, padY = 14 / height
  return [Math.max(0, Math.min(...xs) - padX), Math.max(0, Math.min(...ys) - padY),
    Math.min(1, Math.max(...xs) + padX), Math.min(1, Math.max(...ys) + padY)]
}

export function inkSnapshot(context: CanvasRenderingContext2D, points: InkPoint[], bounds: InkRect, highlight = false) {
  const [left, top, right, bottom] = bounds
  const renderPoint = ({ x, y }: InkPoint): [number, number] => [
    (x - left) * context.canvas.width / (right - left), (y - top) * context.canvas.height / (bottom - top),
  ]
  const start = renderPoint(points[0])
  context.strokeStyle = context.fillStyle = highlight ? 'rgba(255, 198, 38, .5)' : '#b54128'
  context.lineWidth = highlight ? 10 : Math.max(2, Math.min(4, context.canvas.width / 100))
  context.lineCap = 'round'
  context.lineJoin = 'round'
  context.beginPath()
  if (points.length === 1) {
    context.arc(...start, context.lineWidth * 1.7, 0, Math.PI * 2)
    context.fill()
    return
  }
  context.moveTo(...start)
  for (const point of points.slice(1)) context.lineTo(...renderPoint(point))
  context.stroke()
}

function stroke(points: InkPoint[]) {
  const segments = points.map((point, index) => `${index ? 'L' : 'M'}${point.x} ${point.y}`)
  // A round-capped tiny segment paints a dot without stretching it with the page.
  if (points.length === 1) segments.push(`l0.000001 0`)
  return segments.join(' ')
}

export function InkOverlay({ marks, drawing, highlight, onPick }: {
  marks: PdfMark[]; drawing: InkPoint[]; highlight: boolean; onPick: (mark: PdfMark, anchor: InkPoint) => void
}) {
  if (!marks.length && !drawing.length) return null
  return <>
    <svg className="wb-ink-layer" viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
      {marks.map(mark => mark.rects?.length ? <g key={mark.id} className="wb-text-mark">{mark.rects.map(([x,y,r,b],i) => <rect key={i} x={x} y={y} width={r-x} height={b-y} />)}</g>
        : <path key={mark.id} className={mark.kind === 'mark' ? 'wb-ink-highlight' : undefined} d={stroke(mark.points)} vectorEffect="non-scaling-stroke" />)}
      {drawing.length > 0 && <path className={`wb-ink-active${highlight ? ' wb-ink-highlight' : ''}`} d={stroke(drawing)} vectorEffect="non-scaling-stroke" />}
    </svg>
    {marks.filter(mark => mark.kind !== 'mark' || mark.note).map((mark, index) => {
      const { x, y } = mark.points.at(-1)!
      return <button key={mark.id} type="button" className="wb-ink-pin"
        title={mark.note} aria-label={`批注 ${index + 1}：${mark.note}`}
        style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
        onPointerDown={event => event.stopPropagation()}
        onClick={event => {
          const rect = event.currentTarget.getBoundingClientRect()
          onPick(mark, { x: rect.left + rect.width / 2, y: rect.bottom })
        }}>{index + 1}</button>
    })}
  </>
}

export function MagicNote({ anchor, initial, error, mode: initialMode, onClose, onSave }: {
  anchor: InkPoint; initial: string; error?: string; mode: NoteMode;
  onClose: () => void; onSave: (note: string) => void
}) {
  const [mode, setMode] = useState(initialMode)
  const [note, setNote] = useState(initial)
  const [options, setOptions] = useState<ReturnType<typeof resolveQuickNotes>>()
  const [active, setActive] = useState(0)
  const [loadError, setLoadError] = useState(false)
  const dialog = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (mode !== 'choose') return
    const outside = (event: globalThis.PointerEvent) => {
      if (!dialog.current?.contains(event.target as Node)) onClose()
    }
    const cancel = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('pointerdown', outside, true)
    window.addEventListener('keydown', cancel)
    return () => { window.removeEventListener('pointerdown', outside, true); window.removeEventListener('keydown', cancel) }
  }, [mode, onClose])
  useEffect(() => {
    if (mode !== 'magic') return
    let mounted = true
    void window.utopia.papilotQuickNotes().then(notes => {
      if (mounted) setOptions(resolveQuickNotes(notes))
    }).catch(() => {
      if (mounted) { setOptions(resolveQuickNotes(null)); setLoadError(true) }
    })
    return () => { mounted = false }
  }, [mode])

  useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return
    const place = () => {
      const gap = 8
      const width = element.offsetWidth, height = element.offsetHeight
      const x = mode === 'magic' ? anchor.x - width / 2 : anchor.x + gap
      const y = mode === 'magic' ? anchor.y - 100 : anchor.y + gap
      element.style.left = `${Math.max(gap, Math.min(x, window.innerWidth - width - gap))}px`
      element.style.top = `${Math.max(gap, Math.min(y, window.innerHeight - height - gap))}px`
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(element)
    window.addEventListener('resize', place)
    const focusTarget = mode === 'note' ? input.current : element
    if (mode !== 'choose') focusTarget?.focus({ preventScroll: true })
    return () => { observer.disconnect(); window.removeEventListener('resize', place) }
  }, [anchor, mode])

  const title = mode === 'magic' ? '魔法笔' : mode === 'note' ? 'PDF 批注' : '选中文字'
  return createPortal(<div className={`wb-magic-shade${mode === 'choose' ? ' wb-selection-actions' : ''}`} onPointerDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className={`wb-magic-note wb-magic-${mode}`} ref={dialog} role="dialog" aria-label={title} tabIndex={-1}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing || event.keyCode === 229) return
        if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onClose() }
        else if (mode === 'magic' && /^[1-8]$/.test(event.key)) {
          const option = options?.[Number(event.key) - 1]
          if (option) { event.preventDefault(); onSave(option.instruction) }
        }
      }}>
      {mode === 'choose' ? <div className="wb-magic-note-actions">
        <button type="button" onClick={() => setMode('note')}>添加批注</button>
        <button type="button" onClick={() => setMode('magic')}>魔法笔</button>
      </div> : mode === 'note' ? <form onSubmit={event => { event.preventDefault(); if (note.trim()) onSave(note.trim()) }}>
        <textarea ref={input} rows={2} maxLength={NOTE_LIMIT} aria-label="批注内容" placeholder="写下修改要求…" value={note} onChange={event => setNote(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
              event.preventDefault()
              if (note.trim()) onSave(note.trim())
            }
          }} />
        <button type="submit" className="wb-magic-primary" disabled={!note.trim()} aria-label="加入修改任务" title="加入修改任务（Enter）">↑</button>
      </form> : <>
        {options ? <>
          <div className="wb-action-wheel" aria-label="魔法笔指令">
            {options.map((option, index) => {
              const angle = -Math.PI / 2 + index * 2 * Math.PI / options.length
              return <button type="button" key={option.id} className={index === active ? 'is-active' : ''}
                style={{ left: `${50 + 37 * Math.cos(angle)}%`, top: `${50 + 36 * Math.sin(angle)}%` }}
                aria-keyshortcuts={String(index + 1)} title={option.instruction}
                onMouseEnter={() => setActive(index)} onFocus={() => setActive(index)} onClick={() => onSave(option.instruction)}>
                <kbd>{index + 1}</kbd>{option.label}
              </button>
            })}
            <button type="button" className="wb-wheel-custom" onClick={() => setMode('note')}>自定义</button>
          </div>
          <p className="wb-wheel-hint">{options[active]?.instruction}</p>
        </> : <p role="status">正在读取魔法笔指令…</p>}
        {loadError && <small>当前使用内置语句，自定义设置暂时无法读取。</small>}
      </>}
      {error && <p className="wb-magic-error" role="alert">{error}</p>}
    </div>
  </div>, document.body)
}
