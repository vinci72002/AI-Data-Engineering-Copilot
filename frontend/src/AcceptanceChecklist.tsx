import { useState } from 'react'
import { Alert, Button, Descriptions, Drawer, Input, Popconfirm, Select, Space, Table, Tag } from 'antd'

export type AcceptanceReference = { id: string; text: string; location: string }

type Translate = (en: string, zh: string) => string
export type AcceptanceItem = {
  id: string; category: string; subject: string; criterion: string; verification: string;
  source_reference: string; source_text: string; origin: string; review_status: string
}
type Requirement = { artifact_id: string; version: number; payload: { acceptance_items?: AcceptanceItem[] } }

const categories = [
  ['QUALITY', 'Data quality', '数据质量'], ['FUNCTIONAL', 'Functional', '功能'],
  ['PERFORMANCE', 'Performance', '性能'], ['RELIABILITY', 'Reliability', '可靠性'],
] as const
const statuses = [
  ['PENDING_REVIEW', 'Pending review', '待审核'], ['APPROVED', 'Approved', '已确认'],
  ['NEEDS_CLARIFICATION', 'Needs clarification', '待确认'], ['REJECTED', 'Rejected', '已拒绝'],
] as const

export function AcceptanceChecklist<T extends Requirement>({ rows, t, disabled, references = [], save, add }: {
  rows: T[]; t: Translate; disabled?: boolean; references?: AcceptanceReference[]
  save?: (changes: {row: T; items: AcceptanceItem[]}[]) => void; add?: (item: AcceptanceItem) => void
}) {
  const [category, setCategory] = useState<string>()
  const [status, setStatus] = useState<string>()
  const [search, setSearch] = useState('')
  const [selection, setSelection] = useState<React.Key[]>([])
  const [draft, setDraft] = useState<AcceptanceItem>()
  const [activeId, setActiveId] = useState<string>()
  const [evidenceOnly, setEvidenceOnly] = useState(false)
  const all = rows.flatMap(row => (row.payload.acceptance_items ?? []).map(item => ({ row, item })))
    .map((entry, index) => ({ ...entry, code: 'QA' + String(index + 1).padStart(2, '0') }))
  const active = all.find(entry => entry.item.id === activeId)
  const filtered = all.filter(({ item, code }) => (!category || item.category === category)
    && (!status || item.review_status === status)
    && [code, item.subject, item.criterion, item.verification].join(' ').toLowerCase().includes(search.toLowerCase().trim()))
  const label = (value: string, options: readonly (readonly [string, string, string])[]) => {
    const option = options.find(item => item[0] === value)
    return option ? t(option[1], option[2]) : value
  }
  const options = (values: readonly (readonly [string, string, string])[]) => values.map(([value, en, zh]) =>
    ({ value, label: t(en, zh) }))
  const ready = (item: AcceptanceItem) => !!(item.subject.trim() && item.criterion.trim() && item.verification.trim())
  const selected = filtered.filter(entry => selection.includes(entry.item.id))
  const close = () => { setDraft(undefined); setActiveId(undefined); setEvidenceOnly(false) }
  const open = (id: string, evidence = false) => { setActiveId(id); setDraft(undefined); setEvidenceOnly(evidence) }
  const update = (item: AcceptanceItem) => {
    if (!active) add?.(item)
    else save?.([{row:active.row, items:(active.row.payload.acceptance_items ?? []).map(value => value.id === item.id ? item : value)}])
    close()
  }
  function approveSelected() {
    const ids = new Set(selected.map(entry => entry.item.id))
    const parents = [...new Map(selected.map(entry => [entry.row.artifact_id, entry.row])).values()]
    save?.(parents.map(row => ({row, items:(row.payload.acceptance_items ?? []).map(item =>
      ids.has(item.id) ? {...item,review_status:'APPROVED'} : item)})))
    setSelection([])
  }
  const value = draft ?? active?.item
  const source = references.find(reference => reference.id === value?.source_reference)
  const historicalPosition = value?.source_reference.match(/^[^:]+:(\d+):(\d+)$/)
  const location = source?.location || (historicalPosition
    ? t(`Document version ${historicalPosition[1]}, extracted text line ${historicalPosition[2]}`,
        `文档 v${historicalPosition[1]} · 正文第 ${historicalPosition[2]} 行`)
    : value?.source_reference)
  return <>
    <Space wrap style={{marginBottom:12}}>
      <Input allowClear placeholder={t('Search acceptance checklist', '搜索验收清单')} value={search} onChange={event => setSearch(event.target.value)} />
      <Select allowClear style={{width:140}} placeholder={t('Category', '类别')} value={category} options={options(categories)} onChange={setCategory} />
      <Select allowClear style={{width:140}} placeholder={t('Review status', '审核状态')} value={status} options={options(statuses)} onChange={setStatus} />
      {add && <Button disabled={disabled} onClick={() => {
        setActiveId(undefined); setEvidenceOnly(false); setDraft({id:'',category:'QUALITY',subject:'',criterion:'',verification:'',
          source_reference:'',source_text:'',origin:'HUMAN_SUPPLEMENT',review_status:'PENDING_REVIEW'})
      }}>{t('Add check', '新增验收项')}</Button>}
      {save && <Button disabled={disabled || !selected.length || selected.some(entry => !ready(entry.item))}
        onClick={approveSelected}>{t('Approve selected checks', '批量确认验收项')}</Button>}
    </Space>
    <Table className="calculation-table" size="small" rowKey={entry => entry.item.id} pagination={{pageSize:10}}
      dataSource={filtered} tableLayout="fixed" rowSelection={save ? {selectedRowKeys:selection,onChange:setSelection} : undefined}
      columns={[
        {title:t('ID','编号'),width:'8%',render:(_, entry)=><Button type="link" onClick={()=>open(entry.item.id)}>{entry.code}</Button>},
        {title:t('Category','类别'),width:'12%',render:(_,entry)=>label(entry.item.category,categories)},
        {title:t('Object','校验对象'),width:'14%',render:(_,entry)=>entry.item.subject || t('To confirm','待确认')},
        {title:t('Acceptance requirement','验收要求'),width:'27%',render:(_,entry)=><>
          <Button type="link" onClick={()=>open(entry.item.id)}>{entry.item.criterion}</Button>
          {entry.item.origin === 'AI_SUGGESTION' && <Tag>{t('AI suggestion','AI 补充建议')}</Tag>}
        </>},
        {title:t('Verification method','验证方式'),width:'18%',responsive:['md'],render:(_,entry)=>entry.item.verification || t('To confirm','待确认')},
        {title:t('Source reference','需求原文引用'),width:'11%',responsive:['lg'],render:(_,entry)=>entry.item.source_reference
          ? <Button type="link" onClick={()=>open(entry.item.id,true)}>{t('View source','查看原文')}</Button> : '—'},
        {title:t('Review status','审核状态'),width:'10%',render:(_,entry)=>label(entry.item.review_status,statuses)},
      ]} />
    <Drawer open={!!value} onClose={close} width="min(620px, 100vw)" title={active?.code || t('New acceptance check','新增验收项')}>
      {value && <>
        {value.origin === 'AI_SUGGESTION' && <Alert type="info" message={t('AI suggestion','AI 补充建议')} />}
        {!evidenceOnly && (draft ? <Space direction="vertical" style={{width:'100%',marginTop:12}}>
          <Select value={draft.category} options={options(categories)} onChange={category=>setDraft({...draft,category})} />
          <Input placeholder={t('Object','校验对象')} value={draft.subject} onChange={e=>setDraft({...draft,subject:e.target.value})} />
          <Input.TextArea placeholder={t('Acceptance requirement','验收要求')} value={draft.criterion} onChange={e=>setDraft({...draft,criterion:e.target.value})} />
          <Input.TextArea placeholder={t('Verification method','验证方式')} value={draft.verification} onChange={e=>setDraft({...draft,verification:e.target.value})} />
          <Select showSearch allowClear value={draft.source_reference || undefined} placeholder={t('Source reference','需求原文引用')}
            options={references.map(ref=>({value:ref.id,label:`${ref.location} · ${ref.text.slice(0,100)}`}))} optionFilterProp="label"
            onChange={reference=>setDraft({...draft,source_reference:reference ?? ''})} />
          <Button type="primary" disabled={disabled || !draft.criterion.trim()} onClick={()=>update({...draft,review_status:'PENDING_REVIEW'})}>
            {t('Save check','保存验收项')}</Button>
        </Space> : <Descriptions column={1} items={[
          {key:'subject',label:t('Object','校验对象'),children:value.subject},
          {key:'criterion',label:t('Acceptance requirement','验收要求'),children:value.criterion},
          {key:'verification',label:t('Verification method','验证方式'),children:value.verification},
          {key:'status',label:t('Review status','审核状态'),children:label(value.review_status,statuses)},
        ]} />)}
        {(value.source_reference || evidenceOnly) && <section>
          <h4>{t('Source reference','需求原文引用')}</h4>
          <p>{location}</p>
          <blockquote style={{whiteSpace:'pre-wrap'}}>{source?.text || value.source_text}</blockquote>
        </section>}
        {save && active && !draft && !evidenceOnly && <Space wrap>
          <Button disabled={disabled} onClick={()=>setDraft(value)}>{t('Edit','编辑')}</Button>
          {statuses.slice(1).map(([state,en,zh])=><Button key={state}
            disabled={disabled || (state === 'APPROVED' && !ready(value))}
            onClick={()=>update({...value,review_status:state})}>{t(en,zh)}</Button>)}
          <Popconfirm title={t('Delete this check?','删除此验收项？')} onConfirm={()=>{
            save([{row:active.row,items:(active.row.payload.acceptance_items ?? []).filter(item=>item.id!==value.id)}]); close()
          }}><Button danger disabled={disabled}>{t('Delete','删除')}</Button></Popconfirm>
        </Space>}
      </>}
    </Drawer>
  </>
}
