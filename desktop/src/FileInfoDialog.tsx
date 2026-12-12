import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { EditorModal } from './EditorChat'
import { errorMessage } from './editorContract'
import type { EditorDocument } from './editorContract'

export interface QuestionFileInfo {
  path: string
  id: string
  sourceHash: string
  year: string
  paperType: string
  paper: string
  number: string
  subject: string
  tags: string
  methods: string
}

interface FileInfoResponse extends QuestionFileInfo {
  paperTypes: Record<string, string>
  chapters: string[]
}

interface SavedInfo {
  file: QuestionFileInfo
  document: EditorDocument
}

const knowledgeMethods = [
  '微圆元法', '微元法', '等效法', '整体法', '隔离法', '叠加法', '对称法',
  '假设法', '反证法', '极限法', '特殊值法', '临界分析法', '分类讨论法',
  '图像法', '几何法', '矢量合成与分解', '正交分解法', '相对运动法',
  '参考系转换法', '逆向思维法', '守恒法', '能量法', '递推法',
  '理想模型法', '类比法', '比值定义法', '控制变量法', '转换法',
  '等效替代法', '放大法', '累积法', '逐差法', '作图拟合法',
]

function splitValues(value: string, delimiter = /[,，;；]/) {
  return [...new Set(value.split(delimiter).map(item => item.trim()).filter(Boolean))]
}

function LabelItems({ label, values, onChange, children }: {
  label: string
  values: string[]
  onChange: (values: string[]) => void
  children: ReactNode
}) {
  return <div className="wb-metadata-items" role="group" aria-label={label}>
    <span className="wb-metadata-label">{label}</span>
    {values.length > 0 && <div className="wb-metadata-chips">
      {values.map(value => <span className="wb-metadata-chip" key={value}>
        {value}<button type="button" aria-label={`移除${label}「${value}」`} onClick={() => onChange(values.filter(item => item !== value))}>×</button>
      </span>)}
    </div>}
    {children}
  </div>
}

function AddChoice({ label, values, options, onChange, onCustom }: {
  label: string
  values: string[]
  options: string[]
  onChange: (values: string[]) => void
  onCustom?: () => void
}) {
  return <select aria-label={label} value="" onChange={event => {
    const value = event.target.value
    if (value === '/custom') onCustom?.()
    else onChange([...values, value])
  }}>
    <option value="" disabled>{label}</option>
    {options.filter(item => !values.includes(item)).map(item => <option key={item}>{item}</option>)}
    {onCustom && <option value="/custom">自定义板块…</option>}
  </select>
}

function FileInfoForm({ info, saving, onClose, onSubmit }: {
  info: FileInfoResponse
  saving: boolean
  onClose: () => void
  onSubmit: (fields: Record<string, FormDataEntryValue>) => void
}) {
  const storedChapters = splitValues(info.subject, /[,，]/)
  const [chapters, setChapters] = useState(storedChapters)
  const [customChapter, setCustomChapter] = useState<string>()
  const [methods, setMethods] = useState(() => splitValues(info.methods))
  const [tags, setTags] = useState(() => splitValues(info.tags))
  const [newTag, setNewTag] = useState('')
  const allTags = [...new Set([...tags, ...splitValues(newTag)])]
  const allChapters = [...new Set([...chapters, ...splitValues(customChapter ?? '', /[,，]/)])]
  const paperTypes = Object.entries(info.paperTypes)
  const storedMethods = splitValues(info.methods)

  function addTags() {
    setTags(allTags)
    setNewTag('')
  }

  function addChapters() {
    setChapters(allChapters)
    setCustomChapter(undefined)
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!allChapters.length || saving) return
    function serialize(values: string[], original: string, parsed = splitValues(original)) {
      const normalized = values.join('，')
      return normalized === parsed.join('，') ? original : normalized
    }
    onSubmit({
      ...Object.fromEntries(new FormData(event.currentTarget)),
      subject: serialize(allChapters, info.subject, storedChapters),
      tags: serialize(allTags, info.tags),
      methods: serialize(methods, info.methods),
    })
  }

  return <form className="wb-form question-file-info" onSubmit={submit}>
    <p className="filepath">{info.path}</p>
    <fieldset disabled={saving} className="wb-question-fields">
      <label>年份<input name="year" defaultValue={info.year} required /></label>
      <label>试卷类别<select name="paperType" defaultValue={info.paperType} required>
        <option value="" disabled>请选择试卷类别</option>
        {info.paperType && !Object.hasOwn(info.paperTypes, info.paperType) && <option>{info.paperType}</option>}
        {paperTypes.map(([code, label]) => <option key={code} value={code}>{code}（{label}）</option>)}
      </select></label>
      <label>试卷名称<input name="paper" defaultValue={info.paper} required /></label>
      <label>原卷题号<input name="number" defaultValue={info.number} required /></label>
      <div className="wb-question-wide">
        <LabelItems label="知识板块" values={chapters} onChange={setChapters}>
          <AddChoice label="选择知识板块" values={chapters} options={[...new Set([...info.chapters, ...storedChapters])]}
            onChange={setChapters} onCustom={() => setCustomChapter(value => value ?? '')} />
          {customChapter !== undefined && <div className="wb-metadata-add">
            <input aria-label="自定义知识板块" placeholder="输入板块名称" value={customChapter}
              onChange={event => setCustomChapter(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  addChapters()
                }
              }} />
            <button type="button" className="wb-btn" onClick={addChapters}>添加板块</button>
          </div>}
          <small>可选多个，首个板块用于归档。</small>
        </LabelItems>
      </div>
      <div className="wb-question-wide wb-metadata-tags">
        <LabelItems label="自由标签" values={tags} onChange={setTags}>
          <div className="wb-metadata-add">
            <input aria-label="新增自由标签" placeholder="输入任意标签，多个用逗号分隔" value={newTag}
              onChange={event => setNewTag(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  addTags()
                }
              }} />
            <button type="button" className="wb-btn" disabled={!splitValues(newTag).length} onClick={addTags}>添加</button>
          </div>
        </LabelItems>
        <LabelItems label="知识方法" values={methods} onChange={setMethods}>
          <AddChoice label="选择知识方法" values={methods} options={[...new Set([...knowledgeMethods, ...storedMethods])]} onChange={setMethods} />
        </LabelItems>
      </div>
    </fieldset>
    <div className="wb-form-actions">
      <button type="button" className="wb-btn" disabled={saving} onClick={onClose}>取消</button>
      <button type="submit" className="wb-btn wb-primary" disabled={saving || !allChapters.length}>{saving ? '正在保存…' : '保存文件信息'}</button>
    </div>
  </form>
}

export default function FileInfoDialog({
  path, document, onClose, onSaved,
}: {
  path: string
  document: EditorDocument
  onClose: () => void
  onSaved: (result: SavedInfo) => void
}) {
  const [info, setInfo] = useState<FileInfoResponse>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    window.utopia.call<FileInfoResponse>('workspace.fileInfo', { id: document.id, path })
      .then((value) => { if (active) setInfo(value) })
      .catch((error) => { if (active) setError(errorMessage(error)) })
    return () => { active = false }
  }, [document.id, path])

  async function submit(fields: Record<string, FormDataEntryValue>) {
    if (!info || saving) return
    setError('')
    setSaving(true)
    try {
      const result = await window.utopia.call<SavedInfo>('workspace.saveFileInfo', {
        id: document.id,
        revision: document.revision,
        path,
        expectedHash: info.sourceHash,
        fields,
      })
      onSaved(result)
    } catch (error) {
      setError(errorMessage(error))
      setSaving(false)
    }
  }

  return (
    <EditorModal title="修改文件信息" onClose={() => { if (!saving) onClose() }}>
      {error && <p className="wb-form-error" role="alert">{error}</p>}
      {info ? (
        <FileInfoForm info={info} saving={saving} onClose={onClose} onSubmit={fields => void submit(fields)} />
      ) : !error && <p role="status">正在读取文件信息…</p>}
    </EditorModal>
  )
}
