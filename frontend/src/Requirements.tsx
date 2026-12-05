import { AcceptanceItem } from './AcceptanceChecklist'
import { useEffect, useState } from 'react'
import { Alert, Button, Card, Checkbox, Col, Input, Row, Select, Space, Tabs, Tag } from 'antd'
import { Project } from './api'
import { AIExecutionCostPanel, AIUsage } from './AICost'
import { Detail, DetailEditor, Metadata, TargetTable, RequirementModules, modules } from './RequirementModules'
import { useSessionDraft } from './useSessionDraft'

type Source = {
  source_id: string; version: number; name: string; kind: string; deleted: boolean
  content: { text?: string; tables?: Metadata[]; relationships?: string; change_characteristics?: string; fictional_sample?: string; sections?: { id: string; text: string }[] }
}

type Finding = {
  acceptance_items?: AcceptanceItem[]
  title: string; source_reference: string; source_text: string; ai_interpretation: string
  review_status: string; evidence_status: string; category: string; risk_level: string
  human_interpretation?: string; revised_interpretation?: string; business_rule?: string; acceptance_criteria: string[]
  proposal?: { requirement_id: string; version: number; before: Record<string, unknown>; after: Record<string, unknown> }
  follow_up_stage?: string; analysis_status?: string
  request?: { requirement_id?: string | null }; state?: string; error?: string; question?: string; answer?: string; resolution_status?: string
  blocking?: boolean; approver?: string; module?: string; detail?: Detail; target_fields?: string[]
  supplements?: Record<string, string>; clarification_answers?: Record<string, string>
  requirement_ids?: string[]; evidence?: {reference: string; text: string}[]; fields?: string[]; metrics?: string[]
  decision_type?: string; reason?: string; business_impact?: string; suggested_options?: string[]; recommendation?: string
  origin?: string; markdown?: string; owner?: string; missing_fields?: string[]; ambiguous_fields?: string[]
}

type Artifact = { artifact_id: string; created_at?: string; version: number; payload: Finding }

async function request<T>(url: string, method = 'GET', data?: unknown): Promise<T> {
  const multipart = data instanceof FormData
  const response = await fetch(url, {
    method, headers: data && !multipart ? { 'Content-Type': 'application/json' } : undefined,
    body: multipart ? data : data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    const error = await response.json()
    throw Error(typeof error.detail === 'string' ? error.detail : JSON.stringify(error.detail))
  }
  return response.status === 204 ? undefined as T : response.json()
}

function exportFile(name: string, body: string, type = 'text/markdown;charset=utf-8') {
  const href = URL.createObjectURL(new Blob([body], { type }))
  const link = document.createElement('a')
  link.href = href
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export function LLMSettings({ chinese }: { chinese: boolean }) {
  const t = (en: string, zh: string) => chinese ? zh : en
  const [configured, setConfigured] = useState<boolean>()
  const [result, setResult] = useState<{ ok: boolean; text: string }>()

  useEffect(() => {
    let active = true
    request<{ configured: boolean }>('/api/llm').then(status => {
      if (active) setConfigured(status.configured)
    }).catch(() => {
      if (active) setResult({ ok: false, text: t('Could not read model settings.', '无法读取模型设置。') })
    })
    return () => { active = false }
  }, [chinese])

  return <Card title={t('LLM Settings', '模型设置')}>
    <Space direction="vertical">
      {configured !== undefined && <Tag color={configured ? 'green' : 'orange'}>
        {configured ? t('Configured', '已配置') : t('API key or model missing', '缺少 API Key 或模型')}
      </Tag>}
      <p>{t('Configure the provider, model and API key in the backend environment.', '请在后端环境变量中配置服务商、模型和 API Key。')}</p>

      {result && <Alert type={result.ok ? 'success' : 'error'} message={result.text} showIcon />}
    </Space>
  </Card>
}

export function Requirements({ projects, chinese, initialTab }: {
  projects: Project[]; chinese: boolean; initialTab: string
}) {
  const [selectedProject, select] = useSessionDraft<string | undefined>('copilot:requirements:project', undefined)
  const project = projects.find(item => item.id === selectedProject)?.id ?? projects[0]?.id
  const t = (en: string, zh: string) => chinese ? zh : en
  if (!projects.length) return <Alert type="info" showIcon message={t(
    'Create a project in Projects to import requirements. Test your model connection in Settings.',
    '请先在「项目」中创建项目，再导入需求。可在「设置」中测试模型连接。',
  )} />
  return <>
    <Select value={project} onChange={select} style={{ width: 280, marginBottom: 16 }}
      placeholder={t('Select project', '选择项目')}
      options={projects.map(item => ({ value: item.id, label: item.name }))} />
    {project && projects.some(item => item.id === project) &&
      <ProjectRequirements key={project} project={project} initialTab={initialTab} t={t} />}
  </>
}

function ProjectRequirements({ project, initialTab, t }: {
  project: string; initialTab: string; t: (en: string, zh: string) => string
}) {
  const root = `/api/projects/${project}`
  const records = root + '/requirements'
  const sourceUrl = root + '/sources'
  const [sources, setSources] = useState<Source[]>([])
  const [requirements, setRequirements] = useState<Artifact[]>([])
  const [questions, setQuestions] = useState<Artifact[]>([])
  const [runs, setRuns] = useState<Artifact[]>([])
  const [baselines, setBaselines] = useState<Artifact[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [text, setText] = useState('')
  const [actor, setActor] = useState('')
  const [filter, setFilter] = useState('')
  const [category, setCategory] = useState<string>()
  const [reviewStatus, setReviewStatus] = useState<string>()
  const [risk, setRisk] = useState<string>()
  const [blocking, setBlocking] = useState(false)
  const [selected, setSelected] = useState<string>()
  const [sourceSelected, setSourceSelected] = useState<string>()
  const [history, setHistory] = useState<{ version: number; payload?: Record<string, unknown> }[]>([])
  const [historySelection, setHistorySelection] = useState('')
  const [baseline, setBaseline] = useState<Artifact>()
  const [selectedVersion, setSelectedVersion] = useState<number>()
  const [revised, setRevised] = useState('')
  const [interpretation, setInterpretation] = useState('')
  const [rule, setRule] = useState('')
  const [criteria, setCriteria] = useState('')
  const [notes, setNotes] = useState('')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [workflowState, setWorkflowState] = useState('')
  const [startedRun, setStartedRun] = useState<string>()
  const draftKey = `copilot:analysis:${project}`
  const [savedTab, setTab] = useSessionDraft(`${draftKey}:tab:${initialTab}:decision-workbench`, initialTab === 'review' ? 'questions' : initialTab)
  const allowedTabs = initialTab === 'documents' ? ['documents', 'metadata']
    : initialTab === 'review' ? ['review', 'questions'] : [initialTab]
  const tab = allowedTabs.includes(savedTab) ? savedTab : initialTab
  const [detail, setDetail] = useState<Detail>({})
  const [reviewModule, setReviewModule] = useState('overview')
  const [questionType, setQuestionType] = useState<string>()
  const [questionModule, setQuestionModule] = useState<string>()
  const [questionStatus, setQuestionStatus] = useState<string>()
  const [linkedQuestion, setLinkedQuestion] = useState<string>()
  const [preview, setPreview] = useState('')
  const [supplementTitle, setSupplementTitle] = useState('')
  const [supplementRule, setSupplementRule] = useState('')
  const [supplementModule, setSupplementModule] = useState('overview')
  const [focusedQuestion, setFocusedQuestion] = useState<string>()
  const [proposalTarget, setProposalTarget] = useState<{question: string; requirement: string}>()

  async function refresh() {
    const result = await Promise.all([
      request<Source[]>(sourceUrl), request<Artifact[]>(records + '/requirement'),
      request<Artifact[]>(records + '/question'), request<Artifact[]>(records + '/run'),
      request<Artifact[]>(records + '/baseline'), request<{ state: string }>(records + '/workflow/status'),
    ])
    setSources(result[0]); setRequirements(result[1]); setQuestions(result[2]); setRuns(result[3]); setBaselines(result[4]); setWorkflowState(result[5].state)
  }

  useEffect(() => {
    const load = () => void refresh().catch(reason => setError(String(reason.message)))
    load()
    const timer = setInterval(load, 3000)
    return () => clearInterval(timer)
  }, [project])

  async function act(operation: () => Promise<unknown>) {
    setError('')
    setBusy(true)
    try { await operation(); await refresh() }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)) }
    finally { setBusy(false) }
  }

  const filtered = requirements.filter(({ payload: item }) =>
    (!filter || JSON.stringify(item).toLowerCase().includes(filter.toLowerCase()))
    && (!category || category === item.category) && (!reviewStatus || reviewStatus === item.review_status)
    && (!risk || risk === item.risk_level))
  const latestFull = runs.filter(row => !row.payload.request?.requirement_id)
    .sort((a,b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))[0]
  const analysisRun = startedRun ? runs.find(row => row.artifact_id === startedRun) : latestFull
  const analysisPending = (!!startedRun && !analysisRun) || ['QUEUED','ANALYSIS_RUNNING','ANALYSIS_COMPLETED'].includes(analysisRun?.payload.state ?? '')
  const analysisFailed = ['FAILED','TRUNCATED'].includes(analysisRun?.payload.state ?? '')
  const clearAnalysis = analysisPending || analysisFailed
  const analysisRows = clearAnalysis ? [] : requirements
  const analysisQuestions = clearAnalysis ? [] : questions.filter(row => row.payload.resolution_status === 'OPEN')
  const active = requirements.find(row => row.artifact_id === selected)
  const finding = active?.payload
  const currentSource = sources.find(source => source.content.sections?.some(section => section.id === finding?.source_reference))
  const openQuestions = questions.filter(row => row.payload.resolution_status === 'OPEN')
  const questionLinks = Object.fromEntries(requirements.map(row => [row.artifact_id,
    questions.filter(item => item.payload.requirement_ids?.includes(row.artifact_id)).map(item => item.artifact_id)]))
  const metadata = sources.flatMap(source => source.content.tables ?? [])
  const format = (value: unknown) => JSON.stringify(value, null, 2)
  const showHistory = (path: string) => void act(async () => {
    setHistory(await request(path))
    setHistorySelection(path)
  })
  const identity = <Input value={actor} onChange={event => setActor(event.target.value)}
    placeholder={t('Reviewer or owner name', '审核人或负责人姓名')} />

  function choose(row: Artifact) {
    setSelected(row.artifact_id)
    setSelectedVersion(row.version)
    setRevised(row.payload.revised_interpretation ?? '')
    setInterpretation(row.payload.human_interpretation ?? '')
    setRule(row.payload.business_rule ?? '')
    setCriteria(row.payload.acceptance_criteria.join('\n'))
    setNotes('')
    setLinkedQuestion(undefined)
    setReviewModule(row.payload.module ?? 'overview')
    setDetail(row.payload.detail ?? {})
  }

  function review(decision: string, rows?: Artifact[]) {
    const selectedRows = rows ?? (active ? [active] : [])
    if (!selectedRows.length) return
    void act(() => request(records + '/reviews', 'POST', selectedRows.map(row => ({
      requirement_id: row.artifact_id, expected_version: rows ? row.version : selectedVersion, decision, reviewer: actor,
      ...(!rows ? { revised_interpretation: revised, human_interpretation: interpretation,
        business_rule: rule, acceptance_criteria: criteria.split('\n').filter(Boolean), notes, detail, module: reviewModule,
        question_id: decision === 'NEEDS_CLARIFICATION' ? linkedQuestion : undefined } : {}),
    }))))
  }

  function saveTargetTables(row: Artifact, tables: TargetTable[]) {
    void act(() => request(`${records}/requirement/${row.artifact_id}/target-tables`, 'PUT', {
      expected_version:row.version, reviewer:actor, target_tables:tables,
    }))
  }

  function addTargetTable(table: TargetTable) {
    void act(() => request(records + '/supplements', 'POST', {
      title: table.name, rule: table.description || table.name, module: 'calculation', author: actor,
      detail: {target_tables:[table]},
    }))
  }

  const acceptanceReferences = sources.flatMap(source => (source.content.sections ?? []).map(section => {
    const line = section.id.split(':').at(-1)
    return {
      id: section.id, text: section.text,
      location: `${source.name} · ${t(`Version ${source.version}, extracted text line ${line}`, `v${source.version} · 正文第 ${line} 行`)}`,
    }
  }))
  function saveAcceptance(changes: {row:Artifact; items:AcceptanceItem[]}[]) {
    void act(() => request(records + '/acceptance-checklist','PUT',changes.map(({row,items}) => ({
      requirement_id:row.artifact_id, expected_version:row.version, reviewer:actor, items,
    }))))
  }
  function addAcceptance(item: AcceptanceItem) {
    void act(() => request(records + '/supplements','POST',{
      title:item.criterion.slice(0,200), rule:item.criterion, module:'quality', author:actor,
      detail:{quality_checks:[item]},
    }))
  }

  function sourcePanel(metadata: boolean) {
    const selectedSource = sources.find(row => row.source_id === sourceSelected && (row.kind === 'METADATA') === metadata)
    const replacement = selectedSource ? `&source_id=${selectedSource.source_id}&expected_version=${selectedSource.version}` : ''
    return <Space direction="vertical" style={{ width: '100%' }}>
      <Select allowClear value={selectedSource?.source_id} onChange={value => {
          setSourceSelected(value)
          const source = sources.find(row => row.source_id === value)
          setName(source?.name ?? '')
          setText(source?.content.text ?? '')
        }} style={{ width: 320 }}
        placeholder={t('Select a source to edit', '选择要编辑的来源')}
        options={sources.filter(row => (row.kind === 'METADATA') === metadata)
          .map(row => ({ value: row.source_id, label: row.name }))} />
      <Input value={name} onChange={event => setName(event.target.value)} placeholder={t('Source name', '来源名称')} />
      <Input.TextArea rows={5} value={text} onChange={event => setText(event.target.value)}
        placeholder={metadata ? 'CREATE TABLE …' : t('Paste requirements', '粘贴需求')} />
      <Button disabled={!name.trim() || !text.trim() || busy} onClick={() => void act(() => request(
        sourceUrl + '/text?ddl=' + metadata + replacement, 'POST', { name, text },
      ))}>{t('Save text', '保存文本')}</Button>
      <input aria-label={t('Upload source', '上传来源')} type="file"
        accept={metadata ? '.sql' : '.pdf,.docx,.txt,.md,.html'} disabled={busy} onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (!file) return
          const data = new FormData()
          data.append('file', file)
          void act(() => request(sourceUrl + '/upload?' + replacement, 'POST', data))
        }} />
      {sources.filter(row => (row.kind === 'METADATA') === metadata).map(row => <Card key={row.source_id} title={row.name}>
        <details><summary>{t('Preview', '预览')} · v{row.version}</summary>
          <pre style={{ whiteSpace: 'pre-wrap' }}>{metadata ? format(row.content.tables) : row.content.text}</pre>
        </details>
        <Space wrap>
          <Button onClick={() => showHistory(`${sourceUrl}/${row.source_id}/versions`)}>{t('Versions', '版本')}</Button>
          <Button href={`${sourceUrl}/${row.source_id}/versions/${row.version}/original`}>{t('Original file', '原始文件')}</Button>
          <Button danger disabled={busy} onClick={() => void act(() => request(
            `${sourceUrl}/${row.source_id}?expected_version=${row.version}`, 'DELETE',
          ))}>{t('Delete', '删除')}</Button>
        </Space>
        {metadata && <SourceAnnotations key={row.version} source={row} t={t} save={data => void act(() => request(
          `${sourceUrl}/${row.source_id}/meaning`, 'PATCH', data,
        ))} />}
        {metadata && <MetadataMeaning source={row} save={data => void act(() => request(
          `${sourceUrl}/${row.source_id}/meaning`, 'PATCH', data,
        ))} t={t} />}
      </Card>)}
    </Space>
  }

  return <>
    {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'documents', label: t('Business Requirements', '业务需求'), children: sourcePanel(false) },
      { key: 'metadata', label: t('Data Source Definition', '数据源定义'), children: sourcePanel(true) },
      { key: 'analysis', label: t('AI Analysis', 'AI 分析'), children: <Space direction="vertical" style={{ width: '100%' }}>
        <Space wrap>
          <Tag>{t('Requirements', '需求')} {analysisRows.length}</Tag>
          <Tag>{t('Approved', '已确认')} {analysisRows.filter(row => row.payload.review_status === 'APPROVED').length}</Tag>
          <Tag>{t('Pending review', '待审核')} {analysisRows.filter(row => row.payload.review_status === 'PENDING_REVIEW').length}</Tag>
          <Tag>{t('Open questions', '待确认问题')} {analysisQuestions.length}</Tag>
          <Tag>{t('Blocking', '阻塞')} {analysisQuestions.filter(row => row.payload.blocking).length}</Tag>
          <Tag>{t('High risk', '高风险')} {analysisRows.filter(row => row.payload.risk_level === 'HIGH').length}</Tag>
          {['BUSINESS', 'DATA_ENGINEERING', 'RISK'].map(value => <Tag key={value}>{value} {analysisRows.filter(row => row.payload.category === value).length}</Tag>)}
          <Tag>{workflowState}</Tag>
        </Space>
        <AIExecutionCostPanel project={project} context={{}} t={t} onExecuted={() => void refresh()}
          onStarted={id => { setStartedRun(id); setHistorySelection(''); void refresh() }} />
        {analysisPending && <Alert type="info" showIcon message={t('Analysis in progress', '正在分析，等待新结果')} />}
        {analysisFailed && startedRun && <Alert type="error" showIcon message={analysisRun?.payload.error || t('Analysis failed', '分析失败')} />}
        {analysisFailed && !startedRun && <Alert type="info" showIcon message={t(
          'No results from the latest analysis. See Workflow History for details.',
          '最近一次分析没有生成结果，可在「工作流历史」查看详情。',
        )} />}
        <Space wrap>
          <Input value={filter} onChange={event => setFilter(event.target.value)} placeholder={t('Filter requirements', '搜索需求')} />
          <Select allowClear style={{ width: 160 }} value={category} onChange={setCategory} placeholder={t('Category', '类别')}
            options={['BUSINESS', 'DATA_ENGINEERING', 'RISK'].map(value => ({ value }))} />
          <Select allowClear style={{ width: 180 }} value={reviewStatus} onChange={setReviewStatus} placeholder={t('Review status', '审核状态')}
            options={['PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_CLARIFICATION', 'STALE'].map(value => ({ value }))} />
          <Select allowClear style={{ width: 120 }} value={risk} onChange={setRisk} placeholder={t('Risk', '风险')}
            options={['LOW', 'MEDIUM', 'HIGH'].map(value => ({ value }))} />
        </Space>
        <RequirementModules acceptanceReferences={acceptanceReferences} rows={clearAnalysis ? [] : filtered} questionLinks={questionLinks} questionTitles={Object.fromEntries(questions.map(row => [row.artifact_id, row.payload.question ?? row.artifact_id]))} metadata={clearAnalysis ? [] : metadata} t={t}
          onOpen={row => { choose(row); showHistory(`${records}/requirement/${row.artifact_id}/versions`) }} />
      </Space> },
      { key: 'review', label: t('Requirement Review', '需求审核'), children: <Space direction="vertical" style={{ width: '100%' }}>
        {identity}
        <details><summary>{t('Add missing requirement', '补充缺失需求')}</summary>
          <Space wrap>
            <Input value={supplementTitle} onChange={event => setSupplementTitle(event.target.value)} placeholder={t('Requirement title', '需求标题')} />
            <Select value={supplementModule} onChange={setSupplementModule}
              options={modules.map(([value, en, zh]) => ({value,label:t(en,zh)}))} />
            <Input.TextArea value={supplementRule} onChange={event => setSupplementRule(event.target.value)} placeholder={t('Confirmed input from reviewer', '人工补充内容')} />
            <Button disabled={busy || !actor.trim() || !supplementTitle.trim() || !supplementRule.trim()}
              onClick={() => void act(async () => {
                const row = await request<Artifact>(records + '/supplements', 'POST', {
                  title:supplementTitle, rule:supplementRule, module:supplementModule, author:actor,
                })
                choose(row); setSupplementTitle(''); setSupplementRule('')
              })}>{t('Save supplement', '保存补充需求')}</Button>
          </Space>
        </details>
        <RequirementModules acceptanceReferences={acceptanceReferences} onSaveAcceptance={saveAcceptance} onAddAcceptance={addAcceptance} rows={requirements} questionLinks={questionLinks} questionTitles={Object.fromEntries(questions.map(row => [row.artifact_id, row.payload.question ?? row.artifact_id]))} metadata={metadata} t={t} onOpen={choose}
          onApprove={rows => review('APPROVED', rows)} onSaveTables={saveTargetTables} onAddTable={addTargetTable} disabled={busy || !actor.trim()} />
        {active && active.version !== selectedVersion && <Alert type="warning"
          message={t('A newer version is available. Reload it before editing.', '已有更新版本，请重新加载后编辑。')}
          action={<Button onClick={() => choose(active)}>{t('Reload version', '重新加载版本')}</Button>} />}
        {finding && active && <Row gutter={[12, 12]}>
          <Col xs={24} lg={8}><Card title={t('Source evidence', '原文依据')}>
            <p><Tag>{(finding.origin === 'HUMAN_SUPPLEMENT' ? t('Human supplement', '人工补充') : t('Original requirement', '原文需求'))}</Tag> <code>{finding.source_reference}</code></p>
            {Object.entries(finding.supplements ?? {}).map(([key, value]) => <p key={key}><Tag>{t('Operator evidence', '用户补充证据')}</Tag>{key}: {value}</p>)}<p><mark>{finding.source_text}</mark></p>
            {currentSource && <details><summary>{currentSource.name}</summary>
              <pre style={{ whiteSpace: 'pre-wrap' }}>{currentSource.content.text}</pre>
            </details>}
          </Card></Col>
          <Col xs={24} lg={8}><Card title={t('AI interpretation', 'AI 理解')}>
            <Tag>{({
              EXPLICIT: t('Explicit', '已明确'), AI_SUGGESTION: t('AI suggestion', 'AI 建议'),
              NEEDS_CONFIRMATION: t('Needs confirmation', '待确认'), CONFIRMED: t('Confirmed', '已确认'),
              REMOVED: t('Removed', '已移除'),
            })[finding.analysis_status as 'EXPLICIT'] ?? finding.review_status}</Tag>
            {!!finding.missing_fields?.length && <Alert type="warning" message={t('Unverified source fields', '未核实的源字段')}
              description={finding.missing_fields.join(', ')} />}
            {!!finding.ambiguous_fields?.length && <Alert type="warning" message={t('Ambiguous source fields', '有歧义的源字段')}
              description={finding.ambiguous_fields.join(', ')} />}
            <p>{finding.ai_interpretation}</p>
            {finding.revised_interpretation && <p><Tag>{t('Human revision', '人工修订')}</Tag>{finding.revised_interpretation}</p>}
            {Object.values(finding.clarification_answers ?? {}).map((answer, index) =>
              <p key={index}><Tag>{t('Clarification answer', '澄清答复')}</Tag>{answer}</p>)}
            <details><summary>{t('Structured analysis', '结构化分析')}</summary>
              <pre style={{ whiteSpace: 'pre-wrap' }}>{format(finding)}</pre>
            </details>
            <Space wrap>

              <Button onClick={() => showHistory(`${records}/requirement/${active.artifact_id}/versions`)}>
                {t('Review history', '审核历史')}
              </Button>
            </Space>
            {!!questionLinks[active.artifact_id]?.length && <Button onClick={() => {
              setFocusedQuestion(active.artifact_id); setTab('questions')
            }}>{t('View linked clarifications', '查看关联待确认事项')}</Button>}
            {finding.origin !== 'HUMAN_SUPPLEMENT' && <AIExecutionCostPanel key={active.artifact_id} project={project} draftScope={active.artifact_id}
              context={{ requirement_id: active.artifact_id }} t={t} onExecuted={() => void refresh()} />}
          </Card></Col>
          <Col xs={24} lg={8}><Card title={t('Human review', '人工审核')}>
            <Space direction="vertical" style={{ width: '100%' }}>
              <Select aria-label={t('Module', '模块')} value={reviewModule} onChange={setReviewModule}
                options={modules.map(([value, en, zh]) => ({ value, label: t(en, zh) }))} />
              <DetailEditor key={active.artifact_id} module={reviewModule} value={detail} change={setDetail} t={t} />
              <Input.TextArea value={interpretation} onChange={e => setInterpretation(e.target.value)} placeholder={t('Human interpretation', '人工理解')} />
              <Input.TextArea value={revised} onChange={e => setRevised(e.target.value)} placeholder={t('Revised AI interpretation', '修订 AI 理解')} />
              <Input.TextArea value={rule} onChange={e => setRule(e.target.value)} placeholder={t('Business rule', '业务规则')} />
              <Input.TextArea value={criteria} onChange={e => setCriteria(e.target.value)} placeholder={t('Acceptance criteria, one per line', '验收标准，每行一条')} />
              <Input.TextArea value={notes} onChange={e => setNotes(e.target.value)} placeholder={t('Review notes', '审核意见')} />
              <Select allowClear value={linkedQuestion} onChange={setLinkedQuestion}
                placeholder={t('Link an open clarification', '关联待确认事项')}
                options={openQuestions.map(item => ({ value: item.artifact_id, label: item.payload.question }))} />
              <Space wrap>
                <Button type="primary" disabled={busy || !actor} onClick={() => review('APPROVED')}>{t('Approve', '确认')}</Button>
                <Button disabled={busy || !actor} onClick={() => review('NEEDS_CLARIFICATION')}>{t('Needs clarification', '待确认')}</Button>
                <Button danger disabled={busy || !actor} onClick={() => review('REJECTED')}>{t('Reject', '拒绝')}</Button>
              </Space>
            </Space>
          </Card></Col>
        </Row>}
      </Space> },
      { key: 'questions', label: t('Clarification Center', '待确认事项'), children: <Space direction="vertical" style={{ width: '100%' }}>
        {identity}
        <Space wrap>
          <Tag color="orange">{t('Needs confirmation', '待确认')} {openQuestions.length}</Tag>
          <Tag color="green">{t('Confirmed', '已确认')} {questions.filter(row => row.payload.resolution_status === 'RESOLVED').length}</Tag>
          <Tag>{t('Removed', '已移除')} {questions.filter(row => row.payload.resolution_status === 'REMOVED').length}</Tag>
          <Tag>{t('Decision progress', '确认进度')} {questions.filter(row => ['RESOLVED','REMOVED'].includes(row.payload.resolution_status ?? '')).length}
            /{questions.filter(row => row.payload.resolution_status !== 'SUPERSEDED').length}</Tag>
        </Space>
        {runs.filter(run => run.payload.state === 'PROPOSAL_READY' && run.payload.proposal).map(run => {
          const proposal = run.payload.proposal!
          const changes = Object.keys(proposal.after).filter(key => JSON.stringify(proposal.before[key]) !== JSON.stringify(proposal.after[key]))
          return <Card key={run.artifact_id} title={t('Scoped update awaiting confirmation', '局部更新待确认')}>
            <p>{requirements.find(row => row.artifact_id === proposal.requirement_id)?.payload.title}</p>
            {changes.length ? changes.map(key => <details key={key} open={key === 'ai_interpretation'}>
              <summary>{key}</summary>
              <Row gutter={[12, 12]}>
                <Col xs={24} md={12}><strong>{t('Before', '修改前')}</strong>
                  <pre style={{whiteSpace:'pre-wrap', overflowWrap:'anywhere'}}>{typeof proposal.before[key] === 'string' ? proposal.before[key] as string : format(proposal.before[key])}</pre></Col>
                <Col xs={24} md={12}><strong>{t('Proposed', '拟更新')}</strong>
                  <pre style={{whiteSpace:'pre-wrap', overflowWrap:'anywhere'}}>{typeof proposal.after[key] === 'string' ? proposal.after[key] as string : format(proposal.after[key])}</pre></Col>
              </Row>
            </details>) : <p>{t('No content changes', '暂无内容变更')}</p>}
            <Space>
              <Button type="primary" disabled={busy || !actor.trim()} onClick={() => void act(() => request(
                `${records}/run/${run.artifact_id}/proposal`, 'POST', {reviewer:actor, action:'APPLY'},
              ))}>{t('Apply proposal', '确认并应用更新')}</Button>
              <Button disabled={busy || !actor.trim()} onClick={() => void act(() => request(
                `${records}/run/${run.artifact_id}/proposal`, 'POST', {reviewer:actor, action:'DISMISS'},
              ))}>{t('Dismiss proposal', '忽略更新')}</Button>
            </Space>
          </Card>
        })}

        <Space wrap>
          <Checkbox checked={blocking} onChange={event => setBlocking(event.target.checked)}>{t('Blocking only', '仅阻塞问题')}</Checkbox>
          <Select allowClear style={{ width: 120 }} value={risk} onChange={setRisk} placeholder={t('Risk', '风险')}
            options={['LOW', 'MEDIUM', 'HIGH'].map(value => ({ value }))} />
          <Select allowClear style={{ width: 180 }} value={questionType} onChange={setQuestionType} placeholder={t('Decision type', '决策类型')}
            options={[{value:'BUSINESS',label:t('Business', '业务')}, {value:'DATA',label:t('Data', '数据')}, {value:'TECHNICAL',label:t('Technical design', '技术设计')}]} />
          <Select allowClear style={{ width: 200 }} value={questionModule} onChange={setQuestionModule} placeholder={t('Module', '模块')}
            options={modules.map(([value, en, zh]) => ({ value, label: t(en, zh) }))} />
          <Select allowClear style={{ width: 140 }} value={questionStatus} onChange={setQuestionStatus} placeholder={t('Status', '状态')}
            options={[{value:'OPEN',label:t('Needs confirmation','待确认')},{value:'RESOLVED',label:t('Confirmed','已确认')},{value:'REMOVED',label:t('Removed','已移除')} ]} />
          <Button onClick={() => exportFile('clarifications.md', questions.map(row =>
            `## ${row.payload.question}\n\n- ID: ${row.artifact_id}\n- Module: ${row.payload.module}\n- Category: ${row.payload.decision_type}\n- Impact: ${row.payload.business_impact}\n- Requirement IDs: ${row.payload.requirement_ids?.join(', ')}\n- Status: ${row.payload.resolution_status}\n- Answer: ${row.payload.answer ?? ''}\n`
          ).join('\n'))}>{t('Export Markdown', '导出 Markdown')}</Button>
        </Space>
        {focusedQuestion && <Button onClick={() => setFocusedQuestion(undefined)}>{t('Show all clarifications', '显示全部待确认事项')}</Button>}
        {questions.filter(row => row.payload.resolution_status !== 'SUPERSEDED' && (!focusedQuestion || row.payload.requirement_ids?.includes(focusedQuestion)) && (!blocking || row.payload.blocking) && (!risk || row.payload.risk_level === risk)
          && (!questionType || row.payload.decision_type === questionType) && (!questionModule || row.payload.module === questionModule)
          && (!questionStatus || row.payload.resolution_status === questionStatus)).map(row =>
          <Card size="small" key={row.artifact_id} title={row.payload.question}>
            <Tag>{row.payload.resolution_status === 'OPEN' ? t('Needs confirmation','待确认') :
              row.payload.resolution_status === 'REMOVED' ? t('Removed','已移除') : t('Confirmed','已确认')}</Tag>
            <Tag>{row.payload.risk_level}</Tag>
            {!row.payload.blocking && row.payload.resolution_status === 'OPEN' && <Tag>
              {row.payload.follow_up_stage === 'TECHNICAL_DESIGN' ? t('Technical design', '技术方案阶段') : t('Development review', '研发阶段')}
            </Tag>}
            <Tag>{row.payload.decision_type}</Tag><Tag>{row.payload.module}</Tag>{row.payload.blocking && <Tag color="error">{t('Blocking', '阻塞')}</Tag>}
            <p>{row.payload.reason} · {row.payload.business_impact}</p>
            {row.payload.owner && <p>{t('Owner', '负责人')} · {row.payload.owner}</p>}
            {!!row.payload.fields?.length && <p>{t('Fields', '字段')} · {row.payload.fields.join(', ')}</p>}
            {!!row.payload.metrics?.length && <p>{t('Metrics', '指标')} · {row.payload.metrics.join(', ')}</p>}
            <details><summary>{t('Linked requirements and evidence', '关联需求和原文依据')}</summary>
              {row.payload.requirement_ids?.map(id => <p key={id}><Button type="link" onClick={() => {
                const requirement = requirements.find(item => item.artifact_id === id)
                if (requirement) { choose(requirement); setTab('review') }
              }}>{requirements.find(item => item.artifact_id === id)?.payload.title ?? id}</Button></p>)}
              {row.payload.evidence?.map((item, index) => <blockquote key={index}>{item.text} <code>{item.reference}</code></blockquote>)}
            </details>
            {!!row.payload.suggested_options?.length && <p>{t('Options', '可选方案')} · {row.payload.suggested_options.join(' / ')}</p>}
            {row.payload.recommendation && <p>{t('AI recommendation', 'AI 建议')} · {row.payload.recommendation}</p>}
            {!!(row.payload.suggested_options?.length || row.payload.recommendation) && <Select allowClear
              placeholder={t('Use an AI suggestion', '选用 AI 建议')}
              options={[...new Set([...(row.payload.suggested_options ?? []), row.payload.recommendation].filter(Boolean))]
                .map(value => ({value, label:value}))} onChange={value => {
                  if (value) setAnswers({ ...answers, [row.artifact_id]: value })
                }} style={{width:'100%',marginBottom:8}} />}
            <Input value={answers[row.artifact_id] ?? row.payload.answer}
              onChange={event => setAnswers({ ...answers, [row.artifact_id]: event.target.value })} placeholder={t('Answer', '答复')} />
            <Button disabled={!actor || !answers[row.artifact_id]?.trim() || busy || row.payload.resolution_status === 'SUPERSEDED'} onClick={() => void act(() => request(
              `${records}/question/${row.artifact_id}`, 'PATCH',
              { expected_version: row.version, owner: actor, answer: answers[row.artifact_id] },
            ))}>{t('Save resolution', '保存确认结果')}</Button>
            <Button danger disabled={!actor.trim() || !answers[row.artifact_id]?.trim() || busy}
              onClick={() => void act(() => request(`${records}/question/${row.artifact_id}`, 'PATCH', {
                expected_version:row.version, owner:actor, answer:answers[row.artifact_id], disposition:'REMOVED',
              }))}>{t('Mark not applicable', '标记为不适用')}</Button>
            {row.payload.resolution_status === 'RESOLVED' && <div>
              <Select placeholder={t('Prepare a scoped update', '选择要局部更新的分析对象')} style={{width:'100%',marginTop:8}}
                options={requirements.filter(item => row.payload.requirement_ids?.includes(item.artifact_id)
                  && item.payload.origin !== 'HUMAN_SUPPLEMENT')
                  .map(item => ({value:item.artifact_id,label:item.payload.title}))}
                onChange={value => setProposalTarget({question:row.artifact_id, requirement:value})} />
              {proposalTarget?.question === row.artifact_id && <AIExecutionCostPanel
                key={proposalTarget.requirement} project={project} draftScope={proposalTarget.requirement}
                context={{ requirement_id:proposalTarget.requirement, preview_only:true }} t={t} onExecuted={() => void refresh()} />}
            </div>}
          </Card>)}
                <Space direction="vertical" style={{ width: '100%' }}>
        <Button disabled={!actor || busy || !requirements.some(row => row.payload.review_status !== 'REJECTED')
          || openQuestions.some(row => row.payload.blocking)}
          onClick={() => void act(() => request(records + '/review-completion', 'POST', {
          approver: actor, overall: true, requirement_versions: Object.fromEntries(requirements.map(row => [row.artifact_id, row.version])),
        }))}>{t('Confirm complete analysis', '整体确认分析')}</Button>
        <Button onClick={() => void act(async () => {
          const data = await request<{ markdown: string }>(records + '/specification/current')
          setBaseline(undefined); setPreview(data.markdown)
        })}>{t('Preview confirmed items', '预览已确认事项')}</Button>
        {preview && <Card>
          <Button onClick={() => exportFile('requirement-specification-draft.md', preview)}>{t('Export Markdown', '导出 Markdown')}</Button>
          <pre style={{ whiteSpace: 'pre-wrap' }}>{preview}</pre>
        </Card>}
        {baselines.map(row => <Button key={row.artifact_id} onClick={() => { setBaseline(row); setPreview('') }}>{row.artifact_id} · v{row.version} · {row.payload.approver}</Button>)}
        {baseline && <Card>
          <Button onClick={() => exportFile(`review-${baseline.artifact_id}.json`, format(baseline), 'application/json')}>
            {t('Export JSON', '导出 JSON')}
          </Button>
          <Button onClick={() => exportFile(`baseline-${baseline.artifact_id}.md`,
            baseline.payload.markdown ?? `# Baseline ${baseline.artifact_id}\n\n\`\`\`json\n${format(baseline)}\n\`\`\`\n`)}>{t('Export Markdown', '导出 Markdown')}</Button>
          <Button onClick={() => showHistory(`${records}/baseline/${baseline.artifact_id}/versions`)}>
            {t('Snapshot history', '快照版本历史')}
          </Button>
          <pre style={{ whiteSpace: 'pre-wrap' }}>{baseline.payload.markdown ?? format(baseline)}</pre>
        </Card>}
      </Space>
      </Space> },
      { key: 'usage', label: t('AI Usage & Cost', 'AI 用量与费用'), children: <AIUsage project={project} t={t} /> },
      { key: 'workflow', label: t('Workflow History', '工作流历史'), children: runs.map(row =>
        <Card key={row.artifact_id} size="small" title={row.payload.error === 'Output truncated' ? 'TRUNCATED' : row.payload.state}>
          <p>{row.artifact_id}</p>{row.payload.error && <Alert type="error" message={row.payload.error} />}
          <Button onClick={() => showHistory(`${records}/run/${row.artifact_id}/versions`)}>{t('Execution history', '执行历史')}</Button>
        </Card>) },
    ].filter(item => allowedTabs.includes(item.key))} tabBarStyle={allowedTabs.length === 1 ? { display: 'none' } : undefined} />
    {historySelection && <Card title={t('Version history', '版本记录')}
      extra={<Button onClick={() => setHistorySelection('')}>{t('Close', '关闭')}</Button>}>
      {history.map((entry, index) => {
        const previous = history[index + 1]?.payload
        const changes = previous && entry.payload && Object.entries(entry.payload)
          .filter(([key, value]) => format(previous[key]) !== format(value))
          .map(([field, value]) => ({ field, before: previous[field], after: value }))
        return <details key={entry.version} open={index === 0}>
          <summary>v{entry.version}{changes ? ` · ${changes.length} ${t('changed fields', '处字段变更')}` : ''}</summary>
          {changes && <pre style={{ whiteSpace: 'pre-wrap' }}>{format(changes)}</pre>}
          <details><summary>{t('Full snapshot', '完整快照')}</summary>
            <pre style={{ whiteSpace: 'pre-wrap' }}>{format(entry)}</pre>
          </details>
        </details>
      })}
    </Card>}
  </>
}

function MetadataMeaning({ source, save, t }: {
  source: Source; save: (data: object) => void; t: (en: string, zh: string) => string
}) {
  const [field, setField] = useState<string>()
  const [meaning, setMeaning] = useState('')
  const [enumValues, setEnumValues] = useState('')
  const tables = source.content.tables ?? []
  const options = tables.flatMap(table => table.columns.map(column => ({
    value: JSON.stringify({ database: table.database, table: table.name, column: column.name }),
    label: [table.database, table.name, column.name].filter(Boolean).join('.'),
    meaning: column.meaning ?? '', enumValues: (column.enum_values ?? []).join(', '),
  })))
  return <Space wrap style={{ marginTop: 12 }}>
    <Select value={field} style={{ width: 240 }} placeholder={t('Select field', '选择字段')} options={options}
      onChange={value => { setField(value); setMeaning(options.find(item => item.value === value)?.meaning ?? ''); setEnumValues(options.find(item => item.value === value)?.enumValues ?? '') }} />
    <Input value={meaning} onChange={e => setMeaning(e.target.value)} placeholder={t('Business meaning', '业务含义')} />
    <Input value={enumValues} onChange={e => setEnumValues(e.target.value)} placeholder={t('Enum values, comma separated', '枚举值，逗号分隔')} />
    <Button disabled={!field} onClick={() => field && save({
      ...JSON.parse(field), meaning, enum_values: enumValues.split(',').map(value => value.trim()).filter(Boolean), expected_version: source.version,
    })}>{t('Save meaning', '保存含义')}</Button>
  </Space>
}

function SourceAnnotations({ source, t, save }: {
  source: Source; t: (en: string, zh: string) => string; save: (body: object) => void
}) {
  const [relationships, setRelationships] = useState(source.content.relationships ?? '')
  const [changes, setChanges] = useState(source.content.change_characteristics ?? '')
  const [sample, setSample] = useState(source.content.fictional_sample ?? '')
  return <details><summary>{t('MySQL · source annotations', 'MySQL · 数据源说明')}</summary>
    <Input.TextArea value={relationships} onChange={event => setRelationships(event.target.value)} placeholder={t('Data relationships', '数据关联关系')} />
    <Input.TextArea value={changes} onChange={event => setChanges(event.target.value)} placeholder={t('Change characteristics', '数据变更特征')} />
    <Input.TextArea value={sample} onChange={event => setSample(event.target.value)} placeholder={t('Fictional or anonymized sample', '虚构或脱敏样例')} />
    <Button onClick={() => save({relationships, change_characteristics:changes, sample, expected_version:source.version})}>
      {t('Save source annotations', '保存数据源说明')}</Button>
  </details>
}
