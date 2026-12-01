import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import type { AgentId, AgentModel, LocalAgent, ModelCatalog, ModelChoice, ProviderStatus } from './settingsContract'
import './model-picker.css'

const antigravityOrchestratorModels: AgentModel[] = [
  { id: 'gemini-pro-orchestrator-neon', name: 'Orchestrator (Neon)' },
  { id: 'gemini-pro-orchestrator', name: 'Orchestrator (Carbon)' },
  { id: 'gemini-pro-orchestrator-argon', name: 'Orchestrator (Argon)' },
]

interface CatalogSnapshot {
  catalog: ModelCatalog
  pending: AgentId[]
}

const modelIdPattern = /^[a-zA-Z0-9][a-zA-Z0-9._:/@+\[\]\-]{0,199}$/

function validModelId(agent: AgentId | undefined, id: string) {
  if (agent === 'deepseek' && id.startsWith('[')) {
    try {
      const parts: unknown = JSON.parse(id)
      return Array.isArray(parts) && parts.length === 2 && JSON.stringify(parts) === id
        && parts.every(part => typeof part === 'string' && modelIdPattern.test(part))
    } catch { return false }
  }
  return modelIdPattern.test(id) && (agent !== 'pi' || /^.+\/.+/.test(id))
}

function agentModels(agent: AgentId, native?: ModelCatalog, papilot?: ModelCatalog) {
  const models = new Map<string, AgentModel>()
  for (const model of native?.[agent] ?? []) models.set(model.id, model)
  for (const model of papilot?.[agent] ?? []) {
    const existing = models.get(model.id)
    models.set(model.id, existing ? {
      id: model.id,
      name: existing.name === existing.id ? model.name : existing.name,
      images: existing.images ?? model.images,
    } : model)
  }
  if (agent === 'agy') {
    for (const model of antigravityOrchestratorModels) if (!models.has(model.id)) models.set(model.id, model)
  }
  return [...models.values()]
}

export default function ModelPicker({ value, onChange, disabled, images }: {
  value?: ModelChoice
  onChange: (choice: ModelChoice | undefined) => void
  disabled?: boolean
  images?: boolean
}) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState<CSSProperties>()
  const [status, setStatus] = useState<ProviderStatus>()
  const [native, setNative] = useState<CatalogSnapshot>()
  const [papilot, setPapilot] = useState<ModelCatalog>()
  const [refreshVersion, setRefreshVersion] = useState(0)
  const [connectionError, setConnectionError] = useState(false)
  const [catalogError, setCatalogError] = useState(false)
  const [query, setQuery] = useState('')
  const [customAgent, setCustomAgent] = useState<LocalAgent>()
  const [customModel, setCustomModel] = useState('')
  const active = open && !disabled
  const automatic = images ? '自动选择模型' : '默认模型'
  const title = images ? '选择图片识别模型' : '选择修订模型'
  const agentName = status?.agents.find(agent => agent.id === value?.agent)?.label ?? value?.agent
  const modelName = value?.modelName ?? (value?.model && agentModels(value.agent, native?.catalog, papilot).find(model => model.id === value.model)?.name) ?? value?.model
  const display = modelName ?? (agentName ? `${agentName} · 默认模型` : automatic)

  useLayoutEffect(() => {
    if (!active) return
    function place(event?: Event) {
      if (event?.target instanceof Node && popup.current?.contains(event.target)) return
      const bounds = trigger.current?.getBoundingClientRect()
      if (!bounds) return
      const width = Math.min(316, innerWidth - 20)
      const above = bounds.top > innerHeight - bounds.bottom && (!images || innerHeight - bounds.bottom < 320)
      const space = above ? bounds.top : innerHeight - bounds.bottom
      setPosition({
        left: Math.max(10, Math.min(bounds.left, innerWidth - width - 10)), width,
        maxHeight: Math.max(88, Math.min(390, space - 16)),
        ...(above ? { bottom: innerHeight - bounds.top + 6 } : { top: bounds.bottom + 6 }),
      })
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [active, images])

  useLayoutEffect(() => { if (active && !customAgent) search.current?.focus({ preventScroll: true }) }, [active, customAgent])

  useEffect(() => {
    if (!active) return
    let current = true
    let refresh: number | undefined
    function outside(event: PointerEvent | FocusEvent) {
      const target = event.target as Node
      if (!trigger.current?.contains(target) && !popup.current?.contains(target)) setOpen(false)
    }
    window.addEventListener('pointerdown', outside, true)
    window.addEventListener('focusin', outside, true)
    setCatalogError(false)
    setConnectionError(false)
    setNative(undefined)
    setPapilot(undefined)
    void window.utopia.call<ProviderStatus>('ui.providers').then(result => {
      if (current) { setStatus(result); setConnectionError(false) }
    }, () => { if (current) setConnectionError(true) })
    async function readPapilot() {
      let result: ModelCatalog = {}
      try { result = await window.utopia.papilotModels?.() ?? {} } catch { /* The workspace may be offline. */ }
      if (current) setPapilot(result)
    }
    void readPapilot()
    async function readModels(force = false) {
      try {
        const result = await window.utopia.call<CatalogSnapshot>('ui.models', force ? { refresh: true } : {})
        if (!current) return
        setNative(result)
        if (result.pending.length) refresh = window.setTimeout(readModels, 1000)
      } catch {
        if (current) setCatalogError(true)
      }
    }
    void readModels(refreshVersion > 0)
    return () => {
      current = false
      window.clearTimeout(refresh)
      window.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('focusin', outside, true)
    }
  }, [active, refreshVersion])

  function close() {
    setOpen(false)
    trigger.current?.focus()
  }

  function choose(choice?: ModelChoice) {
    onChange(choice)
    close()
  }

  function keyboard(event: KeyboardEvent) {
    if (event.key === 'Escape' && !event.nativeEvent.isComposing) {
      event.preventDefault()
      event.stopPropagation()
      close()
    }
  }

  const term = query.trim().toLocaleLowerCase()
  const words = term.split(/\s+/)
  const matchesQuery = (label: string) => {
    const haystack = label.toLocaleLowerCase()
    return words.every(word => haystack.includes(word))
  }
  const agents = active && !customAgent ? status?.agents.filter(agent => agent.installed) ?? [] : []
  if (images) agents.sort((a, b) => Number(b.images) - Number(a.images))
  const buttons = agents.map(agent => {
    const agentLabel = `${agent.label} ${agent.id}`
    const matchesAgent = matchesQuery(agentLabel)
    const textOnlyAgent = images && !agent.images
    const models = agentModels(agent.id, native?.catalog, papilot)
    const seenNames = new Set<string>()
    const duplicateNames = new Set<string>()
    for (const model of models) {
      if (seenNames.has(model.name)) duplicateNames.add(model.name)
      seenNames.add(model.name)
    }
    const matches = agent.modelSelection ? models.filter(model => matchesQuery(`${agentLabel} ${model.name} ${model.id}`)) : []
    const allowCustom = agent.modelSelection && !textOnlyAgent && matchesAgent
    if (!matchesAgent && !matches.length) return null
    return <div key={agent.id} className="model-picker-group" role="group" aria-label={agent.label}>
      <strong>{agent.label}{textOnlyAgent && ' · 仅文本'}</strong>
      {matchesAgent && <button type="button" disabled={textOnlyAgent} aria-pressed={value?.agent === agent.id && !value.model}
        onClick={() => choose({ agent: agent.id })}>默认模型</button>}
      {matches.map(model => <button key={model.id} type="button" title={model.id} disabled={textOnlyAgent || (images && model.images === false)}
        aria-pressed={value?.agent === agent.id && value.model === model.id}
        onClick={() => choose({ agent: agent.id, model: model.id, modelName: model.name })}>
        {model.name}{images && !textOnlyAgent && model.images === false && ' · 仅文本'}
        {duplicateNames.has(model.name) && model.id !== model.name && <small>{model.id}</small>}
      </button>)}
      {agent.modelSelection && !models.length && !catalogError && native && !native.pending.includes(agent.id) && papilot &&
        <p>此 Agent 未返回模型列表。</p>}
      {allowCustom && <button type="button" onClick={() => { setCustomAgent(agent); setCustomModel(value?.agent === agent.id ? value.model || '' : '') }}>
        输入模型 ID…
      </button>}
    </div>
  })

  const customId = customModel.trim()
  const customTextOnly = images && customAgent && agentModels(customAgent.id, native?.catalog, papilot).some(model => model.id === customId && model.images === false)
  const validCustomId = !customTextOnly && validModelId(customAgent?.id, customId)
  const loading = !catalogError && (!native || native.pending.length > 0)
  function chooseCustom() {
    if (customAgent && validCustomId) choose({ agent: customAgent.id, model: customId })
  }

  return <div className="model-picker">
    <button type="button" className={images ? 'model-picker-trigger' : 'model-picker-trigger wb-chrome-btn'} ref={trigger} aria-label={title}
      aria-expanded={active} aria-controls={active ? id : undefined} aria-haspopup="dialog"
      disabled={disabled} title={modelName && agentName ? `${modelName} · ${agentName}` : display}
      onClick={() => { setQuery(''); setCustomAgent(undefined); setRefreshVersion(0); setOpen(!active) }}>
      <span>{display}</span><span aria-hidden="true">⌄</span>
    </button>
    {active && createPortal(<div id={id} className="model-picker-popover" ref={popup} role="dialog" aria-label={title} style={position} onKeyDown={keyboard}>
      {customAgent ? <div className="model-picker-custom">
        <label>{customAgent.label} 模型 ID<input autoFocus value={customModel} maxLength={200} placeholder="输入模型 ID"
          onChange={event => setCustomModel(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); chooseCustom() }
          }} /></label>
        {customTextOnly && <p role="status">此模型仅支持文本。</p>}
        <div><button type="button" onClick={() => setCustomAgent(undefined)}>返回</button>
          <button type="button" disabled={!validCustomId} onClick={chooseCustom}>使用模型</button></div>
      </div> : <>
        <div className="model-picker-search">
          <input ref={search} type="search" placeholder="搜索模型或 Agent" aria-label="搜索模型或 Agent" value={query} onChange={event => setQuery(event.target.value)} />
          <button type="button" aria-label="刷新模型列表" onClick={() => setRefreshVersion(n => n + 1)}>刷新</button>
        </div>
        {connectionError ? <p role="alert">读取模型连接失败。</p> : !status ? <p role="status">正在读取模型连接…</p>
          : catalogError ? <p role="status">本机模型列表读取失败，可点击刷新重试。</p>
            : loading && <p role="status">正在读取可选模型…</p>}
        <div className="model-picker-list">
          {!term && <button type="button" aria-pressed={!value} onClick={() => choose()}>{automatic}</button>}
          {buttons}
          {status && !connectionError && !loading && papilot && !buttons.some(Boolean) &&
            <p>{term ? '没有匹配的模型。' : '没有可用的模型连接。'}</p>}
        </div>
      </>}
    </div>, document.body)}
  </div>
}
