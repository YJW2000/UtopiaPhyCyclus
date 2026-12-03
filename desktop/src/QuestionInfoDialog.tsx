import { useEffect, useId, useState } from 'react'
import type { FormEvent } from 'react'
import { EditorModal } from './EditorChat'
import { editorCall, errorMessage } from './editorContract'
import type { EditorDocument } from './editorContract'

export interface QuestionInfo {
  year: string
  paperType: string
  paper: string
  number: string
  subject: string
  kind: string
  tags: string
}

interface InfoResponse {
  questions: QuestionInfo[]
  paperTypes: Record<string, string>
  questionTypes: string[]
}

export type QuestionInfoMode = 'edit' | 'export' | 'save-original'

interface Props {
  document: EditorDocument
  mode: QuestionInfoMode
  onSave: (questions: QuestionInfo[]) => Promise<void>
  onClose: () => void
}

const headerFields = ['year', 'paperType', 'paper', 'number', 'subject'] as const
const fieldLabels = { year: '年份', paperType: '试卷类别', paper: '试卷名称', number: '原卷题号', subject: '知识板块', kind: '题型', tags: '标签' }

function filenamePreview(question: QuestionInfo) {
  const chapters = question.subject.split(/[,，]/).map(value => value.trim()).filter(Boolean)
  const fields = { ...question, subject: [...new Set(chapters)].join('，') }
  return headerFields.map(field => fields[field].trim().replaceAll('-', '－') || fieldLabels[field]).join('-') + '.tex'
}

export default function QuestionInfoDialog({ document, mode, onSave, onClose }: Props) {
  const [info, setInfo] = useState<InfoResponse>()
  const [questions, setQuestions] = useState<QuestionInfo[]>([])
  const [chapters, setChapters] = useState<string[]>([])
  const [current, setCurrent] = useState(0)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const chapterList = useId()
  const confirming = mode !== 'edit'
  const action = mode === 'export' ? '确认另存入库' : mode === 'save-original' ? '确认保存原题' : '保存题目信息'

  useEffect(() => {
    let active = true
    editorCall<InfoResponse>('workspace.questionInfo', { id: document.id, revision: document.revision })
      .then(value => {
        if (!active) return
        setInfo(value)
        setQuestions(value.questions)
        if (!value.questions.length) setError('当前文稿中没有可编辑的题目。')
      })
      .catch(reason => { if (active) setError(errorMessage(reason)) })
    editorCall<string[]>('workspace.chapters').then(value => { if (active) setChapters(value) }).catch(() => {})
    return () => { active = false }
  }, [document.id, document.revision])

  const question = questions[current]
  function edit(field: keyof QuestionInfo, value: string) {
    setQuestions(items => items.map((item, index) => index === current ? { ...item, [field]: value } : item))
    setError('')
  }

  function changed(index: number) {
    const original = info?.questions[index]
    return original && (Object.keys(fieldLabels) as (keyof QuestionInfo)[]).some(field => questions[index][field] !== original[field])
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (saving || !info) return
    for (const [index, item] of questions.entries()) {
      if (!confirming && !changed(index)) continue
      const missing = ([...headerFields, 'kind'] as const).find(field => !item[field].trim())
      if (missing || !/^\d{4}$/.test(item.year.trim())) {
        setCurrent(index)
        setError(`第 ${index + 1} 道题${missing ? '请填写' + fieldLabels[missing] : '的年份应为四位数字'}。`)
        return
      }
      if (item.number !== info.questions[index].number && !/^\d+$/.test(item.number.trim())) {
        setCurrent(index)
        setError(`第 ${index + 1} 道题的原卷题号应为数字。`)
        return
      }
    }
    setError('')
    setSaving(true)
    try { await onSave(questions) }
    catch (reason) { setError(errorMessage(reason)); setSaving(false) }
  }

  return <EditorModal title={confirming ? '核对题目信息' : '编辑题目信息'} onClose={() => { if (!saving) onClose() }}>
    {info && question ? <form className="wb-form wb-question-info" onSubmit={submit} noValidate>
      {questions.length > 1 && <label>选择题目<select value={current} disabled={saving} onChange={event => { setCurrent(Number(event.target.value)); setError('') }}>
        {questions.map((item, index) => <option key={index} value={index}>第 {index + 1} 道 · {item.paper || '卷名待填'}{item.number && ` · 原卷第 ${item.number} 题`}</option>)}
      </select></label>}
      <fieldset disabled={saving} className="wb-question-fields">
        <label>年份<input name="year" inputMode="numeric" maxLength={4} autoFocus placeholder="四位年份" value={question.year} onChange={event => edit('year', event.target.value)} required /></label>
        <label>试卷类别<select name="paperType" value={question.paperType} onChange={event => edit('paperType', event.target.value)} required>
          <option value="" disabled>请选择类别</option>
          {Object.entries(info.paperTypes).map(([code, label]) => <option key={code} value={code}>{code}（{label}）</option>)}
        </select></label>
        <label>试卷名称<input name="paper" maxLength={120} value={question.paper} onChange={event => edit('paper', event.target.value)} required /></label>
        <label>原卷题号<input name="number" maxLength={120} value={question.number} onChange={event => edit('number', event.target.value)} required /></label>
        <label className="wb-question-wide">知识板块<input name="subject" list={chapterList} maxLength={120} placeholder="多个板块用中文逗号分隔，首个板块用于归档" value={question.subject} onChange={event => edit('subject', event.target.value)} required /></label>
        <datalist id={chapterList}>{chapters.map(value => <option key={value} value={value} />)}</datalist>
        <label>题型<select name="kind" value={question.kind} onChange={event => edit('kind', event.target.value)} required>
          <option value="" disabled>请选择题型</option>
          {info.questionTypes.map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>标签<input name="tags" maxLength={1000} placeholder="用逗号分隔，可留空" value={question.tags} onChange={event => edit('tags', event.target.value)} /></label>
      </fieldset>
      <small className="wb-question-filename">文件名　{filenamePreview(question)}</small>
      {error && <p className="wb-form-error" role="alert">{error}</p>}
      <div className="wb-form-actions">
        <button type="button" className="wb-btn" disabled={saving} onClick={onClose}>取消</button>
        <button type="submit" className="wb-btn wb-primary" disabled={saving || (!confirming && !questions.some((_, index) => changed(index)))}>{saving ? '正在保存…' : action}</button>
      </div>
    </form> : error ? <p className="wb-form-error" role="alert">{error}</p> : <p role="status">正在读取题目信息…</p>}
  </EditorModal>
}
