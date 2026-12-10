import { AcceptanceChecklist, AcceptanceItem, AcceptanceReference } from './AcceptanceChecklist'
import './calculation.css'
import { useEffect, useId, useState } from 'react'
import { Alert, Button, Card, Descriptions, Drawer, Input, Menu, Popconfirm, Progress, Select, Space, Table, Tag, Typography } from 'antd'

type Translate = (en: string, zh: string) => string
export const modules = [
  ['business_overview', 'Business Overview', '业务概要', 1, 'overview'],
  ['data_sources', 'Data Sources', '数据来源与关联', 1, 'sources'],
  ['target_data_models', 'Target Data Models', '目标数据模型', 2, 'calculation'],
  ['business_rules', 'Business Rules and Mappings', '业务规则与字段映射', 2, 'calculation'],
  ['data_processing', 'Data Processing', '数据处理与调度', 3, 'processing'],
  ['quality_and_acceptance', 'Quality and Acceptance', '数据质量与验收', 3, 'quality'],
  ['non_functional_requirements', 'Non-functional Requirements', '非功能性需求', 3, 'nonfunctional'],
  ['risks_and_open_questions', 'Risks and Open Questions', '风险与待确认事项', 4, 'risks'],
] as const
type Calculation = { id?: string; review_status?: string; ai_suggestion?: boolean; target: string; meaning?: string; sources: string[]; transformation: string; data_type: string
  formula?: string; filters?: string; time_basis?: string; source_type?: string; rule_ids?: string[]; dependency_ids?: string[] }
export type TargetTable = { id?: string; name: string; dataset?: string; description?: string; grain?: string
  unique_key?: string[]; dependencies?: string[]; rules?: Record<string,string>; mappings: Calculation[]
  review_status?: string; ai_suggestion?: boolean }
type BusinessSummary = { name?: string; background?: string; goal?: string; flow?: string[]; deliverables?: string }
export type Detail = {
  target_tables?: TargetTable[]
  business_summary?: BusinessSummary
  overview?: Record<string, string>; processing?: Record<string, string>; common_rules?: Record<string, string>
  target_dataset?: string; dataset_description?: string; target_table?: string; grain?: string; unique_key?: string[]
  mappings?: Calculation[]
  metrics?: { id?: string; target_field?: string; name: string; formula: string; filters: string; time_basis: string; rule_ids?: string[]; dependency_ids?: string[] }[]
  relationships?: { source: string; target: string; condition: string; origin?: string }[]
  decision_type?: string; impact?: string; suggested_options?: string[]; recommendation?: string
}
export type Metadata = { name: string; database?: string | null; columns: { name: string; type: string; primary_key?: boolean; meaning?: string; enum_values?: string[] }[] }
type Item = { artifact_id: string; version: number; payload: {
  title: string; module?: string; phase_module?: string; stage_state?: string; ai_interpretation: string; business_rule?: string; review_status: string;
  source_reference?: string; source_text?: string; risk_level?: string; open_questions?: string[]; evidence_status: string; target_fields?: string[]; supplements?: Record<string, string>; detail?: Detail;
  acceptance_items?: AcceptanceItem[]; acceptance_criteria: string[]; clarification_answers?: Record<string, string>;
} }

function Diagram({ edges }: { edges: NonNullable<Detail['relationships']> }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const [svg, setSvg] = useState('')
  const [failed, setFailed] = useState(false)
  const signature = JSON.stringify(edges)
  useEffect(() => {
    let active = true
    setSvg('')
    setFailed(false)
    const relationships: NonNullable<Detail['relationships']> = JSON.parse(signature)
    if (!relationships.length) return
    const names = [...new Set(relationships.flatMap(edge => [edge.source, edge.target]))]
    const safe = (value: string) => value.replace(/[^\p{L}\p{N}_. -]/gu, '_').slice(0, 120)
    const source = ['flowchart LR', ...names.map((name, index) => `n${index}["${safe(name)}"]`),
      ...relationships.map(edge => `n${names.indexOf(edge.source)} --> n${names.indexOf(edge.target)}`)].join('\n')
    import('mermaid').then(({ default: mermaid }) => {
      mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' })
      return mermaid.render(`flow${id}`, source)
    }).then(result => { if (active) setSvg(result.svg) }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [signature, id])
  if (failed) return <span>Mermaid · unavailable</span>
  return <div style={{ maxWidth: 640 }} dangerouslySetInnerHTML={{ __html: svg }} />
}

export function RequirementModules<T extends Item>({ rows, metadata, t, onOpen, onApprove, disabled, questionLinks = {}, questionTitles = {}, onSaveTables, onAddTable, onSaveAcceptance, onAddAcceptance, acceptanceReferences, overallConfirmed = false, phaseHeader }: {
  rows: T[]; metadata: Metadata[]; t: Translate; onOpen: (row: T) => void
  onApprove?: (rows: T[]) => void; disabled?: boolean; questionLinks?: Record<string, string[]>; questionTitles?: Record<string, string>
  onSaveTables?: (row: T, tables: TargetTable[]) => void; onAddTable?: (table: TargetTable) => void
  onSaveAcceptance?: (changes: {row:T; items:AcceptanceItem[]}[]) => void
  onAddAcceptance?: (item:AcceptanceItem) => void
  overallConfirmed?: boolean
  phaseHeader?: (stage: number) => React.ReactNode
  acceptanceReferences?: AcceptanceReference[]
}) {
  const [selectedModule, setModule] = useState<string>('business_overview')
  const [selection, setSelection] = useState<string[]>([])
  const title = modules.find(item => item[0] === selectedModule)!
  const module = title[4]
  const current = rows.filter(({payload}) => {
    if (module === 'nonfunctional') return payload.phase_module === selectedModule || (!payload.phase_module && !!payload.detail?.overview)
    if (module === 'processing' && payload.phase_module === 'non_functional_requirements') return false
    return (payload.module ?? 'overview') === module
  })
  const summaries = current.filter(row => row.payload.detail?.business_summary)
  const overviewItems = onApprove || !summaries.length ? current : summaries
  const approved = (items: T[]) => items.filter(row => row.payload.review_status === 'APPROVED').length
  const pending = current.filter(row => ['PENDING_REVIEW', 'NEEDS_CLARIFICATION'].includes(row.payload.review_status))
  const edges = [...new Map(current.flatMap(row => row.payload.detail?.relationships ?? []).map(edge =>
    [JSON.stringify([edge.source, edge.target, edge.condition.trim()]), edge])).values()]
  const missing = t('To confirm', '待确认')
  return <div style={{ display: 'grid', gridTemplateColumns: 'minmax(180px, 240px) minmax(0, 1fr)', gap: 12, width: '100%' }}>
    <Menu mode="inline" selectedKeys={[selectedModule]} onClick={({ key }) => { setModule(key); setSelection([]) }}
      items={[1,2,3,4].map(stage => ({ key:`phase-${stage}`, type:'group' as const,
        label:phaseHeader?.(stage) ?? `${t('Stage','阶段')} ${stage}`,
        children:modules.filter(item => item[3] === stage).map(([key,en,zh]) => ({key,label:t(en,zh)})),
      }))} />
    <Card size="small" title={t(title[1], title[2])}>
      <Space direction="vertical" style={{ width: '100%' }}>
        {onApprove && module !== 'quality' && <>
          <div>{t('Overall review progress', '整体审核进度')} {approved(rows)}/{rows.length}
            <Progress percent={rows.length ? Math.round(approved(rows) / rows.length * 100) : 0} size="small" /></div>
          <Space wrap>
            <Select showSearch value={undefined} style={{ width: 230 }} placeholder={t('Open requirement', '打开需求')}
              optionFilterProp="label" options={current.map(row => ({ value: row.artifact_id, label: row.payload.title }))}
              onChange={id => { const row = current.find(item => item.artifact_id === id); if (row) onOpen(row) }} />
            {module !== 'overview' && <Select mode="multiple" maxTagCount={1} style={{ width: 230 }} value={selection}
              placeholder={t('Select for batch review', '选择批量审核项')} optionFilterProp="label"
              options={pending.map(row => ({ value: row.artifact_id, label: row.payload.title }))}
              onChange={setSelection} />}
            <Button disabled={disabled || !pending.length} onClick={() => onApprove(pending)}>{module === 'overview' ? t('Approve business overview', '确认业务概要') : t('Approve module', '确认本模块')}</Button>
            {module !== 'overview' && <Button disabled={disabled || !pending.some(row => selection.includes(row.artifact_id))} onClick={() => onApprove(pending.filter(row => selection.includes(row.artifact_id)))}>
              {t('Approve selected', '确认所选')}</Button>}
          </Space>
        </>}
        {module === 'sources' && <>
          {metadata.map((table, index) => <details key={index} open>
            <summary>{[table.database, table.name].filter(Boolean).join('.')}</summary>
            <Table rowKey="name" pagination={false} size="small" dataSource={table.columns} columns={[
              { title: t('Column', '字段'), dataIndex: 'name' }, { title: t('Type', '类型'), dataIndex: 'type' },
              { title: t('Primary key', '主键'), render: (_, row) => row.primary_key ? '✓' : '—' },
            ]} />
          </details>)}
          <Table pagination={false} size="small" rowKey={(row, index) => `${index}:${row.source}:${row.target}`} dataSource={edges} columns={[
            { title: t('Source', '源表'), dataIndex: 'source' }, { title: t('Related table', '关联表'), dataIndex: 'target' },
            { title: t('Join condition', '关联条件'), render: (_, row) => <>{row.condition}
              {row.origin === 'DDL' && <Tag style={{ marginInlineStart: 8 }}>{t('DDL foreign key', 'DDL 外键')}</Tag>}</> },
          ]} />
          {!!edges.length && <Diagram edges={edges} />}
        </>}
        {current.some(row => row.payload.stage_state && row.payload.stage_state !== 'COMPLETED') &&
          <Alert type="warning" message={t('Previous stage results. They are currently unavailable for development.', '以下为上次阶段结果，当前不能用于研发。')} />}
        {selectedModule === 'target_data_models' && <Table size="small" pagination={false} rowKey="id"
          dataSource={current.flatMap(row => (row.payload.detail?.target_tables ?? []).filter(table => table.name)
            .map(table => ({...table, onOpen:() => onOpen(row)})))}
          columns={[
            {title:t('Target table','目标表'),dataIndex:'name',render:(name, row) => <Button type="link" onClick={row.onOpen}>{name}</Button>},
            {title:t('Grain','统计粒度'),dataIndex:'grain'},
            {title:t('Unique key','业务唯一键'),render:(_,row) => row.unique_key?.join('、')},
            {title:t('Fields','字段'),render:(_,row) => row.mappings.map(field => [field.target,field.data_type,field.meaning].filter(Boolean).join(' ')).join('；')},
          ]} />}
        {selectedModule === 'business_rules' && <CalculationPanel rows={current} t={t} onOpen={onOpen}
          onApprove={onApprove} disabled={disabled} questionLinks={questionLinks} questionTitles={questionTitles} onSaveTables={onSaveTables} onAddTable={onAddTable} overallConfirmed={overallConfirmed} />}
        {module === 'overview' && (overviewItems.length ? overviewItems.map(row => {
          const detail = row.payload.detail
          const summary = detail?.business_summary
          const flow = summary?.flow?.filter(step => step.trim()) ?? []
          const sections = [
            [t('Business background', '业务背景'), summary?.background],
            [t('Business goal', '需求目标'), summary?.goal || detail?.overview?.objective],
            [t('Expected deliverables', '预期交付成果'), summary?.deliverables],
          ]
          return <article key={row.artifact_id} style={{ maxWidth: 860 }}>
            <h3>{summary?.name || row.payload.title}</h3>
            {(!summary || row.payload.business_rule) && <p style={{ whiteSpace: 'pre-wrap' }}>{row.payload.business_rule || row.payload.ai_interpretation}</p>}
            {sections.slice(0, 2).map(([label, value]) => value?.trim() && <section key={label}>
              <h4>{label}</h4><p style={{ whiteSpace: 'pre-wrap' }}>{value}</p>
            </section>)}
            {!!flow.length && <section>
              <h4>{t('Core business flow', '核心业务流程')}</h4>
              <ol style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, padding: 0, listStyle: 'none' }}>
                {flow.map((step, index) => <li key={index} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  {index > 0 && <span aria-hidden="true">→</span>}
                  <span style={{ background: '#f2f6f8', borderRadius: 6, padding: '7px 11px' }}>{step}</span>
                </li>)}
              </ol>
            </section>}
            {sections[2][1]?.trim() && <section>
              <h4>{sections[2][0]}</h4><p style={{ whiteSpace: 'pre-wrap' }}>{sections[2][1]}</p>
            </section>}
          </article>
        }) : <p>{t('No business overview yet', '暂无业务概要')}</p>)}
        {module === 'processing' && <Table size="small" rowKey="id" pagination={false}
          dataSource={current.flatMap(row => Object.entries(row.payload.detail?.[module] ?? {}).map(([key, value]) =>
            ({ id: `${row.artifact_id}:${key}`, key, value })))}
          columns={[{title:t('Item', '项目'), dataIndex:'key'}, {title:t('Rule', '规则'), dataIndex:'value'}]} />}
        {module === 'risks' && <Table size="small" rowKey="artifact_id" pagination={false} tableLayout="fixed"
          className="calculation-table" locale={{ emptyText: t('No high or medium risks', '暂无高、中风险记录') }}
          dataSource={current.filter(row => ['HIGH', 'MEDIUM'].includes(row.payload.risk_level ?? ''))
            .sort((a,b) => Number(b.payload.risk_level === 'HIGH') - Number(a.payload.risk_level === 'HIGH'))}
          columns={[
            {title:t('Level', '等级'), width:85, render:(_,row) => row.payload.risk_level === 'HIGH'
              ? <Tag color="error">{t('High', '高风险')}</Tag> : <Tag color="warning">{t('Medium', '中风险')}</Tag>},
            {title:t('Dimension', '维度'), width:100, render:(_,row) => {
              const kind = row.payload.detail?.decision_type
              return kind === 'DATA' ? t('Data', '数据') : kind === 'TECHNICAL'
                ? t('Technical', '技术') : kind === 'BUSINESS' ? t('Business', '业务') : '—'
            }},
            {title:t('Risk and impact', '风险与影响'), render:(_,row) => <>
              <Button type="link" onClick={() => onOpen(row)}>{row.payload.title}</Button>
              <div>{row.payload.detail?.impact || row.payload.ai_interpretation}</div>
            </>},
            {title:t('Questions to confirm', '待确认事项'), responsive:['md'], render:(_,row) => {
              const questions = questionLinks[row.artifact_id]?.flatMap(id => questionTitles[id] ? [questionTitles[id]] : [])
              const items = questions?.length ? questions : row.payload.open_questions ?? []
              return items.length ? <ul>{[...new Set(items)].map(question => <li key={question}>{question}</li>)}</ul> : '—'
            }},
            {title:t('Source and analysis', '需求原文与对应分析'), width: '28%', render:(_,row) => {
              const reference = row.payload.source_reference
              const source = acceptanceReferences?.find(item => item.id === reference)
              const position = reference?.match(/^[^:]+:(\d+):(\d+)$/)
              const location = source?.location ?? (position
                ? t(`Document v${position[1]}, text line ${position[2]}`, `文档 v${position[1]} · 正文第 ${position[2]} 行`)
                : undefined)
              return <>
              {row.payload.source_text && row.payload.source_reference ? <>
                <blockquote style={{ margin: '0 0 6px', whiteSpace: 'pre-wrap' }}>{row.payload.source_text}</blockquote>
                {location && <Typography.Text type="secondary">{location}</Typography.Text>}
              </> : <Typography.Text type="secondary">{t('No source reference', '暂无原文引用')}</Typography.Text>}
              <div style={{ marginTop: 6 }}>{row.payload.ai_interpretation}</div>
            </> }},
          ]} />}
        {module === 'nonfunctional' && <Table size="small" pagination={false} rowKey="id"
          dataSource={current.flatMap(row => Object.entries(row.payload.detail?.overview ?? {})
            .filter(([key]) => ['scale','performance','freshness','security','reliability','retention','monitoring','cost','environment'].includes(key))
            .map(([key,value]) => ({id:`${row.artifact_id}:${key}`,key,value})))}
          columns={[{title:t('Constraint','约束'),dataIndex:'key'},
            {title:t('Requirement','要求'),dataIndex:'value',render:value => value === 'UNSPECIFIED' ? t('Unspecified','未明确') : value}]} />}
        {module === 'quality' && <AcceptanceChecklist rows={current} t={t} disabled={disabled}
          references={acceptanceReferences} save={onSaveAcceptance} add={onAddAcceptance} />}
      </Space>
    </Card>
  </div>
}

function mappingName(kind: string | undefined, t: Translate) {
  return ({
    DIRECT: t('Direct mapping', '直接映射'), LOOKUP: t('Lookup', '关联获取'),
    DERIVED: t('Derived', '派生计算'), AGGREGATE: t('Aggregate', '聚合计算'),
    SYSTEM: t('System generated', '系统生成'),
  })[kind as 'DIRECT'] ?? t('To confirm', '待确认')
}

function CalculationPanel<T extends Item>({ rows, t, onOpen, onApprove, disabled, questionLinks, questionTitles, onSaveTables, onAddTable, overallConfirmed }: {
  rows: T[]; t: Translate; onOpen: (row: T) => void; onApprove?: (rows: T[]) => void; disabled?: boolean
  questionLinks: Record<string, string[]>; questionTitles: Record<string, string>
  overallConfirmed: boolean
  onSaveTables?: (row: T, tables: TargetTable[]) => void; onAddTable?: (table: TargetTable) => void
}) {
  type Field = Calculation & { id: string; row: T }
  const [fieldId, setFieldId] = useState<string>()
  const [ruleId, setRuleId] = useState<string>()
  const missing = t('To confirm', '待确认')
  const na = t('Not applicable', '不适用')
  const [search, setSearch] = useState('')
  const [selection, select] = useState<string>()
  const [tableDraft, setTableDraft] = useState<TargetTable>()
  const [fieldDraft, setFieldDraft] = useState<Calculation>()
  const all = rows.flatMap(row => (row.payload.detail?.target_tables ?? []).map((table, index) => ({
    table, row, id: `${row.artifact_id}:${table.id ?? index}`,
  })))
  const named = all.filter(item => item.table.name.trim())
  const visible = named.filter(item => [item.table.name, item.table.dataset].join(' ').toLowerCase().includes(search.toLowerCase()))
  const active = visible.find(item => item.id === selection) ?? visible[0]
  const table = active?.table
  const isApproved = (value: { review_status?: string }) => overallConfirmed || value.review_status === 'APPROVED'
  const countApproved = (target: TargetTable) => target.mappings.filter(isApproved).length
  const fields: Field[] = active ? active.table.mappings.map((field, index) => ({
    ...field, row: active.row, id: field.id ?? `${active.id}:${index}`,
  })) : []
  const field = fields.find(item => item.id === fieldId)
  const projectRules = Object.assign({}, ...rows.map(row => row.payload.detail?.common_rules ?? {})) as Record<string, string>
  const rules = { ...projectRules, ...table?.rules }
  const blankTable = (): TargetTable => ({name:'', mappings:[], review_status:'PENDING_REVIEW'})
  function saveTable(value: TargetTable) {
    if (!active) return onAddTable?.(value)
    onSaveTables?.(active.row, (active.row.payload.detail?.target_tables ?? []).map(item => item.id === active.table.id ? value : item))
  }
  function saveField(value: Calculation) {
    if (!table) return
    saveTable({ ...table, review_status:'PENDING_REVIEW', mappings: field
      ? table.mappings.map(item => item.id === field.id ? value : item) : [...table.mappings, value] })
  }
  const status = (value: string) => ({
    APPROVED: t('Approved', '已确认'), PENDING_REVIEW: t('Pending review', '待审核'),
    NEEDS_CLARIFICATION: t('Needs clarification', '待确认'), REJECTED: t('Rejected', '已拒绝'), STALE: t('Stale', '需重新分析'),
  })[value as 'APPROVED'] ?? value
  const ruleLinks = (item: Field) => item.rule_ids?.map(id =>
    <Button key={id} type="link" size="small" onClick={() => setRuleId(id)}>{id}</Button>)
  const expression = (item: Field) => item.formula || item.transformation ||
    (item.rule_ids?.length ? '' : item.source_type === 'DIRECT' ? na : missing)
  const sectionTitle = (en: string, zh: string) => <h3 style={{ marginBottom: 8 }}>{t(en, zh)}</h3>
  return <div className="calculation-panel">
    <Space wrap style={{marginBottom:14}}>
      <Tag>{t('Target tables', '目标表')} {named.length}</Tag>
      <Tag>{t('Fields', '字段')} {named.reduce((sum, item) => sum + item.table.mappings.length, 0)}</Tag>
      <Tag>{t('Approved tables', '已审核表')} {named.filter(item => isApproved(item.table)).length}/{named.length}</Tag>
      {onAddTable && <Button disabled={disabled} onClick={() => { select('new'); setTableDraft(blankTable()) }}>{t('Add table', '新增目标表')}</Button>}
    </Space>
    <div className="target-workspace">
      <aside>
        <Input.Search placeholder={t('Search target table', '搜索目标表')} value={search} onChange={event => setSearch(event.target.value)} />
        <Menu mode="inline" selectedKeys={active ? [active.id] : []} onClick={({key}) => { select(key); setFieldId(undefined) }}
          items={visible.map(item => ({key:item.id,label:`${item.table.name || item.row.payload.title} · ${countApproved(item.table)}/${item.table.mappings.length}`}))} />
      </aside>
      <div className="target-detail">
    <section>
      {sectionTitle('Target data definition', '目标数据定义')}
      {table && active ? <>
        <Descriptions size="small" column={{ xs:1, sm:1, md:2 }} items={[
          {key:'dataset', label:t('Dataset', '目标数据集'), children:table.dataset || missing},
          {key:'table', label:t('Target table', '目标表名'), children:table.name || missing},
          {key:'grain', label:t('Grain', '统计粒度'), children:table.grain || missing},
          {key:'key', label:t('Business key', '业务唯一键'), children:table.unique_key?.join(', ') || missing},
          {key:'description', label:t('Description', '数据说明'), children:table.description || missing},
          {key:'dependencies', label:t('Table dependencies', '表间依赖'), children:table.dependencies?.join(', ') || '—'},
          {key:'review', label:t('Table review', '表级审核'), children:<>{status(isApproved(table) ? 'APPROVED' : table.review_status ?? 'PENDING_REVIEW')} · {countApproved(table)}/{table.mappings.length}{table.ai_suggestion && <Tag>{t('AI suggestion', 'AI 建议')}</Tag>}</>},
        ]} />
        {onSaveTables && <Space wrap>
          <Button disabled={disabled} onClick={() => setTableDraft(table)}>{t('Edit table', '编辑目标表')}</Button>
          <Popconfirm title={t('Confirm this table and all its fields?', '确认当前目标表及其全部字段？')}
            onConfirm={() => saveTable({...table, review_status:'APPROVED',
              mappings: table.mappings.map(item => ({...item, review_status:'APPROVED'}))})}>
            <Button disabled={disabled || !table.mappings.length || isApproved(table)}>
              {t('Approve table and fields', '确认目标表及字段')}
            </Button>
          </Popconfirm>
          <Popconfirm title={t('Delete this target table?', '删除此目标表？')} onConfirm={() =>
            onSaveTables(active.row, (active.row.payload.detail?.target_tables ?? []).filter(item => item.id !== table.id))}>
            <Button danger disabled={disabled}>{t('Delete table', '删除目标表')}</Button>
          </Popconfirm>
        </Space>}
      </> : <p>{t('Select or add a target table', '请选择或新增目标表')}</p>}
    </section>
    <section>
      {sectionTitle('Field mapping and calculations', '字段映射与计算规则')}
      {onSaveTables && table && <Button disabled={disabled} onClick={() => {
        setFieldId(undefined); setFieldDraft({target:'',sources:[],transformation:'',data_type:''})
      }}>{t('Add field', '新增字段')}</Button>}
      <Table className="calculation-table" pagination={false} size="small" tableLayout="fixed" rowKey="id" dataSource={fields}
        columns={[
          { title: t('Target field', '目标字段'), width: '16%', render: (_, item) =>
            <Button type="link" title={item.id} onClick={() => setFieldId(item.id)}>{item.target}</Button> },
          { title: t('Business meaning', '业务含义'), width: '19%', responsive: ['md'], render: (_, item) => item.meaning || missing },
          { title: t('Data type', '数据类型'), width: '10%', responsive: ['lg'], render: (_, item) => item.data_type || missing },
          { title: t('Data source', '数据来源'), width: '15%', responsive: ['lg'], render: (_, item) =>
            [...new Set(item.sources.map(value => value.includes('.') ? value.split('.').slice(0,-1).join('.') : value))].join(', ')
              || (item.source_type === 'SYSTEM' ? na : missing) },
          { title: t('Mapping method', '映射方式'), width: '12%', render: (_, item) => mappingName(item.source_type, t) },
          { title: t('Calculation rule', '计算规则'), width: '18%', responsive: ['sm'], render: (_, item) =>
            <>{expression(item)}{ruleLinks(item)}</> },
          { title: t('Review status', '审核状态'), width: '10%', render: (_, item) =>
            onSaveTables && !isApproved(item)
              ? <Button type="link" size="small" disabled={disabled}
                  onClick={() => setFieldId(item.id)}>{status(item.review_status ?? 'PENDING_REVIEW')}</Button>
              : status(isApproved(item) ? 'APPROVED' : item.review_status ?? 'PENDING_REVIEW') },
        ]} />
    </section>
    <section>
      {sectionTitle('Calculation rules', '计算规则')}
      {[{label:t('Project rules', '项目级公共规则'), values: projectRules},
        {label:t('Table rules', '表级计算规则'), values: table?.rules ?? {}}].map(({label, values}) =>
        <div key={label}><strong>{label}</strong>
          {Object.entries(values).length ? <ul>{Object.entries(values).map(([id, rule]) =>
            <li key={id}><Button type="link" onClick={() => setRuleId(id)}>{id}</Button>{rule}</li>)}</ul> : <p>—</p>}
        </div>)}
    </section>
      </div>
    </div>
    <Drawer open={!!tableDraft} onClose={() => setTableDraft(undefined)} title={t('Target table', '目标表')} width="min(520px, 100vw)">
      {tableDraft && <Space direction="vertical" style={{width:'100%'}}>
        {(['name','dataset','description','grain','unique_key','dependencies'] as const).map((key, index) => <Input key={key}
          placeholder={[t('Target table name', '目标表名'),t('Dataset','目标数据集'),t('Description','数据说明'),
            t('Grain','统计粒度'),t('Business keys','业务唯一键'),t('Target dependencies','依赖目标表')][index]}
          value={Array.isArray(tableDraft[key]) ? (tableDraft[key] as string[]).join(',') : tableDraft[key]}
          onChange={event => setTableDraft({...tableDraft,[key]:key === 'unique_key' || key === 'dependencies'
            ? event.target.value.split(',') : event.target.value})} />)}
        <Input.TextArea placeholder={t('Table rules, ID: rule per line', '表级规则，每行 ID: 规则')}
          defaultValue={Object.entries(tableDraft.rules ?? {}).map(([id,text]) => `${id}: ${text}`).join('\n')}
          onChange={event => setTableDraft({...tableDraft,rules:Object.fromEntries(event.target.value.split('\n').flatMap(line => {
            const i=line.indexOf(':'); return i > 0 ? [[line.slice(0,i).trim(),line.slice(i+1).trim()]] : []
          }))})} />
        <Button type="primary" disabled={disabled || !tableDraft.name.trim()} onClick={() => {
          const value={...tableDraft,review_status:'PENDING_REVIEW',
            unique_key:tableDraft.unique_key?.map(item=>item.trim()).filter(Boolean),
            dependencies:tableDraft.dependencies?.map(item=>item.trim()).filter(Boolean)}
          if (selection === 'new') onAddTable?.(value); else saveTable(value)
          setTableDraft(undefined)
        }}>{t('Save table', '保存目标表')}</Button>
      </Space>}
    </Drawer>
    <Drawer open={!!field || !!fieldDraft} onClose={() => { setFieldId(undefined); setFieldDraft(undefined) }} title={field?.target || t('Field', '字段')} width="min(640px, 100vw)">
      {fieldDraft && <Space direction="vertical" style={{width:'100%',marginBottom:16}}>
        {(['target','meaning','data_type','sources','transformation','formula','filters','time_basis','rule_ids','dependency_ids'] as const)
          .map((key,index) => <Input key={key} placeholder={[t('Field name','字段名'),t('Meaning','业务含义'),t('Data type','数据类型'),
            t('Source fields','源字段'),t('Transformation','转换表达式'),t('Formula','公式'),t('Filters','过滤条件'),
            t('Time semantics','时间口径'),t('Rule IDs','规则 ID'),t('Dependencies','依赖')][index]}
            value={Array.isArray(fieldDraft[key]) ? (fieldDraft[key] as string[]).join(',') : fieldDraft[key]}
            onChange={event => setFieldDraft({...fieldDraft,[key]:['sources','rule_ids','dependency_ids'].includes(key)
              ? event.target.value.split(',') : event.target.value})} />)}
        <Select value={fieldDraft.source_type ?? 'UNKNOWN'} onChange={value=>setFieldDraft({...fieldDraft,source_type:value})}
          options={['UNKNOWN','DIRECT','LOOKUP','DERIVED','AGGREGATE','SYSTEM'].map(value=>({value,label:mappingName(value,t)}))} />
        <Button type="primary" disabled={disabled || !fieldDraft.target.trim()} onClick={() => {
          saveField({...fieldDraft,review_status:'PENDING_REVIEW', sources:fieldDraft.sources.map(item=>item.trim()).filter(Boolean),
            rule_ids:fieldDraft.rule_ids?.map(item=>item.trim()).filter(Boolean),dependency_ids:fieldDraft.dependency_ids?.map(item=>item.trim()).filter(Boolean)})
          setFieldDraft(undefined)
        }}>{t('Save field','保存字段')}</Button>
      </Space>}
      {field && <>
        <Descriptions bordered size="small" column={1} items={[
          {key:'meaning', label:t('Business meaning', '业务含义'), children:field.meaning || missing},
          {key:'type', label:t('Data type', '数据类型'), children:field.data_type || missing},
          {key:'method', label:t('Mapping method', '映射方式'), children:mappingName(field.source_type,t)},
          {key:'sources', label:t('Full source fields', '完整源字段'), children:field.sources.join(', ') || (field.source_type === 'SYSTEM' ? na : missing)},
          {key:'conversion', label:t('Transformation expression', '转换表达式'), children:field.transformation || (field.formula ? na : expression(field) || ruleLinks(field))},
          {key:'formula', label:t('Formula', '计算公式'), children:field.formula || (field.source_type === 'DIRECT' || field.source_type === 'LOOKUP' ? na : expression(field) || ruleLinks(field))},
          {key:'filter', label:t('Filter conditions', '过滤条件'), children:field.filters || (field.rule_ids?.length ? ruleLinks(field) : t('None specified', '未指定'))},
          {key:'time', label:t('Time semantics', '时间口径'), children:field.time_basis || (field.rule_ids?.length ? ruleLinks(field) : t('None specified', '未指定'))},
          {key:'deps', label:t('Dependencies', '依赖关系'), children:field.dependency_ids?.join(', ') || t('None specified', '未指定')},
          {key:'rules', label:t('Referenced rules', '公共规则引用'), children:ruleLinks(field)?.length ? ruleLinks(field) : na},
          {key:'evidence', label:t('Requirement reference', '需求引用'), children:<>
            <div>{field.row.payload.title} · v{field.row.version}</div>
            <div>{field.row.payload.source_reference || field.row.artifact_id}</div>
            <div>{field.row.payload.source_text}</div>
          </>},
          {key:'issues', label:t('Linked questions', '关联问题'), children:questionLinks[field.row.artifact_id]?.length ?
            <ul>{questionLinks[field.row.artifact_id].map(id => <li key={id}>{questionTitles[id] || id}</li>)}</ul> : na},
          {key:'review', label:t('Review status', '审核状态'), children:<>{status(isApproved(field) ? 'APPROVED' : field.review_status ?? 'PENDING_REVIEW')}{field.ai_suggestion && <Tag>{t('AI suggestion', 'AI 建议')}</Tag>}</>},
        ]} />
        <Space wrap style={{ marginTop: 16 }}>
          <Button onClick={() => { onOpen(field.row); setFieldId(undefined) }}>
            {onApprove ? t('Edit and review requirement', '编辑并审核关联需求') : t('View requirement history', '查看关联需求历史')}
          </Button>
          {onSaveTables && table && <>
            <Button disabled={disabled} onClick={() => {
              const {row, ...value} = field; setFieldDraft(value)
            }}>{t('Edit field', '编辑字段')}</Button>
            <Button type="primary" disabled={disabled || isApproved(field)} onClick={() => {
              const {row, ...value} = field; saveField({...value, review_status:'APPROVED'})
            }}>{t('Approve field', '确认字段')}</Button>
            <Popconfirm title={t('Delete this field?', '删除此字段？')} onConfirm={() => {
              saveTable({...table,review_status:'PENDING_REVIEW',mappings:table.mappings.filter(item=>item.id!==field.id)})
              setFieldId(undefined)
            }}><Button danger disabled={disabled}>{t('Delete field', '删除字段')}</Button></Popconfirm>
          </>}
        </Space>
      </>}
    </Drawer>
    <Drawer open={!!ruleId} onClose={() => setRuleId(undefined)} title={ruleId} width="min(440px, 100vw)">
      <p style={{ whiteSpace: 'pre-wrap' }}>{ruleId ? rules[ruleId] || missing : ''}</p>
    </Drawer>
  </div>
}

export function DetailEditor({ module, value, change, t }: {
  module: string; value: Detail; change: (value: Detail) => void; t: Translate
}) {
  if (module === 'overview') {
    const summary = value.business_summary ?? {}
    return <Space direction="vertical" style={{ width: '100%' }}>
      {([
        ['name', t('Requirement name', '需求名称')],
        ['background', t('Business background', '业务背景')],
        ['goal', t('Business goal', '需求目标')],
        ['deliverables', t('Expected deliverables', '预期交付成果')],
      ] as const).map(([key, label]) => <label key={key} style={{ display: 'block' }}>{label}
        <Input.TextArea value={summary[key] ?? ''} onChange={event => change({
          ...value, business_summary: { ...summary, [key]: event.target.value },
        })} />
      </label>)}
      <label style={{ display: 'block' }}>{t('Core business flow, one step per line', '核心业务流程，每行一步')}
        <Input.TextArea value={summary.flow?.join('\n') ?? ''} onChange={event => change({
          ...value, business_summary: { ...summary, flow: event.target.value.split('\n') },
        })} />
      </label>
    </Space>
  }
  if (module === 'calculation') {
    const rows = value.mappings ?? []
    return <Space direction="vertical" style={{ width: '100%' }}>
      <Input placeholder={t('Target dataset', '目标数据集')} value={value.target_dataset} onChange={e => change({ ...value, target_dataset: e.target.value })} />
      <Input placeholder={t('Dataset description', '数据说明')} value={value.dataset_description} onChange={e => change({ ...value, dataset_description: e.target.value })} />
      <Input placeholder={t('Target table', '目标表')} value={value.target_table} onChange={e => change({ ...value, target_table: e.target.value })} />
      <Input placeholder={t('Grain', '统计粒度')} value={value.grain} onChange={e => change({ ...value, grain: e.target.value })} />
      <Input placeholder={t('Unique key, comma separated', '唯一键，逗号分隔')} value={value.unique_key?.join(',')} onChange={e => change({ ...value, unique_key: e.target.value ? e.target.value.split(',') : [] })} />
      {rows.map((row, index) => <Space wrap key={index}>
        {(['target', 'meaning', 'sources', 'data_type', 'transformation', 'formula', 'filters', 'time_basis', 'rule_ids', 'dependency_ids'] as const).map((key, i) => <Input key={key}
          placeholder={[t('Target field', '目标字段'), t('Business meaning', '业务含义'), t('Source fields', '源字段'), t('Type', '数据类型'), t('Transformation', '转换逻辑'), t('Formula', '公式'), t('Filters', '过滤条件'), t('Time basis', '时间口径'), t('Rule IDs', '公共规则 ID'), t('Dependency IDs', '依赖 ID')][i]}
          value={Array.isArray(row[key]) ? (row[key] as string[]).join(',') : row[key]} onChange={event => change({ ...value, mappings: rows.map((item, n) =>
            n === index ? { ...item, [key]: ['sources', 'rule_ids', 'dependency_ids'].includes(key) ? event.target.value.split(',') : event.target.value } : item) })} />)}
        <select aria-label={t('Source type', '来源类型')} value={row.source_type ?? 'UNKNOWN'}
          onChange={event => change({ ...value, mappings: rows.map((item, n) => n === index ? { ...item, source_type: event.target.value } : item) })}>
          {['UNKNOWN','DIRECT','LOOKUP','DERIVED','AGGREGATE','SYSTEM'].map(kind => <option key={kind} value={kind}>{mappingName(kind, t)}</option>)}
        </select>
      </Space>)}
      <Input.TextArea placeholder={t('Common rules, ID: rule per line', '公共规则，每行 ID: 规则')}
        defaultValue={Object.entries(value.common_rules ?? {}).map(([id, text]) => `${id}: ${text}`).join('\n')}
        onBlur={event => change({ ...value, common_rules: Object.fromEntries(event.target.value.split('\n').flatMap(line => {
          const separator = line.indexOf(':')
          return separator > 0 ? [[line.slice(0,separator).trim(), line.slice(separator+1).trim()]] : []
        })) })} />
      <Button onClick={() => change({ ...value, mappings: [...rows, { target: '', sources: [], data_type: '', transformation: '' }] })}>
        {t('Add field mapping', '添加字段映射')}</Button>
      {!!value.metrics?.length && <LegacyMetricEditor value={value} change={change} t={t} />}
    </Space>
  }
  return null
}

function LegacyMetricEditor({ value, change, t }: {
  value: Detail; change: (value: Detail) => void; t: Translate
}) {
  const rows = value.metrics ?? []
  return <Space direction="vertical" style={{ width: '100%' }}>
    {rows.map((row, index) => <Space wrap key={index}>
      {(['name', 'formula', 'filters', 'time_basis'] as const).map((key, i) => <Input key={key}
        placeholder={[t('Metric name', '指标名称'), t('Formula', '计算公式'), t('Filters', '过滤条件'), t('Time basis', '时间口径')][i]}
        value={row[key]} onChange={event => change({ ...value, metrics: rows.map((item, n) =>
          n === index ? { ...item, [key]: event.target.value } : item) })} />)}
    </Space>)}
    <Button onClick={() => change({ ...value, metrics: [...rows, { name: '', formula: '', filters: '', time_basis: '' }] })}>
      {t('Add metric', '添加指标')}</Button>
  </Space>
}
