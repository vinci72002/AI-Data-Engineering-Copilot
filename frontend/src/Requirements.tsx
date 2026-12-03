import { useEffect, useState } from 'react'
import { Alert, Button, Card, Checkbox, Col, Input, Row, Select, Space, Tabs, Tag } from 'antd'
import { Project } from './api'
import { AIExecutionCostPanel, AIUsage } from './AICost'

type Source = {
  source_id: string; version: number; name: string; kind: string; deleted: boolean
  content: { text?: string; tables?: unknown[]; sections?: { id: string; text: string }[] }
}

type Finding = {
  title: string; source_reference: string; source_text: string; ai_interpretation: string
  review_status: string; evidence_status: string; category: string; risk_level: string
  human_interpretation?: string; revised_interpretation?: string; business_rule?: string; acceptance_criteria: string[]
  state?: string; error?: string; question?: string; answer?: string; resolution_status?: string
  blocking?: boolean; approver?: string
}

type Artifact = { artifact_id: string; version: number; payload: Finding }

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

function exportFile(name: string, body: string) {
  const href = URL.createObjectURL(new Blob([body], { type: 'text/markdown;charset=utf-8' }))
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
  const [project, select] = useState(projects[0]?.id)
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
  const [background, setBackground] = useState('')
  const [scale, setScale] = useState('')
  const [performance, setPerformance] = useState('')
  const [constraints, setConstraints] = useState('')
  const [checked, setChecked] = useState<string[]>([])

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
  const active = requirements.find(row => row.artifact_id === selected)
  const finding = active?.payload
  const currentSource = sources.find(source => source.content.sections?.some(section => section.id === finding?.source_reference))
  const openQuestions = questions.filter(row => row.payload.resolution_status === 'OPEN')
  const running = runs.some(row => ['QUEUED', 'ANALYSIS_RUNNING'].includes(row.payload.state ?? ''))
  const format = (value: unknown) => JSON.stringify(value, null, 2)
  const showHistory = (path: string) => void act(async () => {
    setHistory(await request(path))
    setHistorySelection(path)
  })
  const identity = <Input value={actor} onChange={event => setActor(event.target.value)}
    placeholder={t('Reviewer or owner name', '审核人或负责人姓名')} />
  const analysisContext = { business_background: background, data_scale: scale,
    performance_constraints: performance, technical_constraints: constraints }

  function choose(row: Artifact) {
    setSelected(row.artifact_id)
    setSelectedVersion(row.version)
    setRevised(row.payload.revised_interpretation ?? '')
    setInterpretation(row.payload.human_interpretation ?? '')
    setRule(row.payload.business_rule ?? '')
    setCriteria(row.payload.acceptance_criteria.join('\n'))
    setNotes('')
  }

  function review(decision: string, batch = false) {
    const rows = batch ? requirements.filter(row => checked.includes(row.artifact_id)) : active ? [active] : []
    void act(() => request(records + '/reviews', 'POST', rows.map(row => ({
      requirement_id: row.artifact_id, expected_version: batch ? row.version : selectedVersion, decision, reviewer: actor,
      revised_interpretation: batch ? row.payload.revised_interpretation : revised,
      human_interpretation: batch ? row.payload.human_interpretation ?? '' : interpretation,
      business_rule: batch ? row.payload.business_rule ?? '' : rule,
      acceptance_criteria: batch ? row.payload.acceptance_criteria : criteria.split('\n').filter(Boolean), notes,
    }))))
  }

  function sourcePanel(metadata: boolean) {
    const selectedSource = sources.find(row => row.source_id === sourceSelected && (row.kind === 'METADATA') === metadata)
    const replacement = selectedSource ? `&source_id=${selectedSource.source_id}&expected_version=${selectedSource.version}` : ''
    return <Space direction="vertical" style={{ width: '100%' }}>
      <Select allowClear value={selectedSource?.source_id} onChange={setSourceSelected} style={{ width: 320 }}
        placeholder={t('Select a source to replace', '选择要更新的来源')}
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
        {metadata && <MetadataMeaning source={row} save={data => void act(() => request(
          `${sourceUrl}/${row.source_id}/meaning`, 'PATCH', data,
        ))} t={t} />}
      </Card>)}
    </Space>
  }

  return <>
    {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
    <Tabs defaultActiveKey={initialTab} items={[
      { key: 'documents', label: t('Requirement Documents', '需求文档'), children: sourcePanel(false) },
      { key: 'metadata', label: t('Database Metadata', '数据库元数据'), children: sourcePanel(true) },
      { key: 'analysis', label: t('AI Analysis', 'AI 分析'), children: <Space direction="vertical" style={{ width: '100%' }}>
        <Space wrap>
          <Tag>{t('Requirements', '需求')} {requirements.length}</Tag>
          <Tag>{t('Approved', '已确认')} {requirements.filter(row => row.payload.review_status === 'APPROVED').length}</Tag>
          <Tag>{t('Pending review', '待审核')} {requirements.filter(row => row.payload.review_status === 'PENDING_REVIEW').length}</Tag>
          <Tag>{t('Open questions', '待确认问题')} {openQuestions.length}</Tag>
          <Tag>{t('Blocking', '阻塞')} {openQuestions.filter(row => row.payload.blocking).length}</Tag>
          <Tag>{t('High risk', '高风险')} {requirements.filter(row => row.payload.risk_level === 'HIGH').length}</Tag>
          {['BUSINESS', 'DATA_ENGINEERING', 'RISK'].map(value => <Tag key={value}>{value} {requirements.filter(row => row.payload.category === value).length}</Tag>)}
          <Tag>{workflowState}</Tag>
        </Space>
        <Input value={background} onChange={event => setBackground(event.target.value)} placeholder={t('Business background', '业务背景')} />
        <Input value={scale} onChange={event => setScale(event.target.value)} placeholder={t('Data scale', '数据规模')} />
        <Input value={performance} onChange={event => setPerformance(event.target.value)} placeholder={t('Performance requirements', '性能要求')} />
        <Input value={constraints} onChange={event => setConstraints(event.target.value)} placeholder={t('Technical constraints', '技术约束')} />
        <AIExecutionCostPanel project={project} context={analysisContext} t={t} onExecuted={() => void refresh()} />
        <Space wrap>
          <Input value={filter} onChange={event => setFilter(event.target.value)} placeholder={t('Filter requirements', '搜索需求')} />
          <Select allowClear style={{ width: 160 }} value={category} onChange={setCategory} placeholder={t('Category', '类别')}
            options={['BUSINESS', 'DATA_ENGINEERING', 'RISK'].map(value => ({ value }))} />
          <Select allowClear style={{ width: 180 }} value={reviewStatus} onChange={setReviewStatus} placeholder={t('Review status', '审核状态')}
            options={['PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_CLARIFICATION', 'STALE'].map(value => ({ value }))} />
          <Select allowClear style={{ width: 120 }} value={risk} onChange={setRisk} placeholder={t('Risk', '风险')}
            options={['LOW', 'MEDIUM', 'HIGH'].map(value => ({ value }))} />
        </Space>
        {filtered.map(row => <Card key={row.artifact_id} size="small" title={row.payload.title}>
          <Tag>{row.payload.category}</Tag><Tag>{row.payload.review_status}</Tag><Tag>{row.payload.risk_level}</Tag>
          <p>{row.payload.ai_interpretation}</p>
        </Card>)}
      </Space> },
      { key: 'review', label: t('Human Review', '人工审核'), children: <Space direction="vertical" style={{ width: '100%' }}>
        {identity}
        <Select style={{ width: '100%' }} value={selected} placeholder={t('Open requirement', '打开需求')}
          onChange={value => { const row = requirements.find(item => item.artifact_id === value); if (row) choose(row) }}
          options={requirements.map(row => ({ value: row.artifact_id, label: row.payload.title }))} />
        <Space wrap>
          <Checkbox.Group options={requirements.map(row => ({ value: row.artifact_id, label: row.payload.title }))}
            value={checked} onChange={setChecked} />
          <Button disabled={busy || !actor || !checked.length || requirements.some(row =>
            checked.includes(row.artifact_id) && (!row.payload.business_rule || !row.payload.human_interpretation))}
            onClick={() => review('APPROVED', true)}>{t('Approve selected', '确认所选需求')}</Button>
          <Button disabled={busy || !actor || !checked.length} onClick={() => review('REJECTED', true)}>
            {t('Reject selected', '拒绝所选需求')}
          </Button>
        </Space>
        {active && active.version !== selectedVersion && <Alert type="warning"
          message={t('A newer version is available. Reload it before editing.', '已有更新版本，请重新加载后编辑。')}
          action={<Button onClick={() => choose(active)}>{t('Reload version', '重新加载版本')}</Button>} />}
        {finding && active && <Row gutter={[12, 12]}>
          <Col xs={24} lg={8}><Card title={t('Source evidence', '原文依据')}>
            <code>{finding.source_reference}</code><p><mark>{finding.source_text}</mark></p>
            {currentSource && <details><summary>{currentSource.name}</summary>
              <pre style={{ whiteSpace: 'pre-wrap' }}>{currentSource.content.text}</pre>
            </details>}
          </Card></Col>
          <Col xs={24} lg={8}><Card title={t('AI interpretation', 'AI 理解')}>
            <Tag>{finding.evidence_status}</Tag><Tag>{finding.review_status}</Tag>
            <p>{finding.ai_interpretation}</p>
            <details><summary>{t('Structured analysis', '结构化分析')}</summary>
              <pre style={{ whiteSpace: 'pre-wrap' }}>{format(finding)}</pre>
            </details>
            <Space wrap>

              <Button onClick={() => showHistory(`${records}/requirement/${active.artifact_id}/versions`)}>
                {t('Review history', '审核历史')}
              </Button>
            </Space>
            <AIExecutionCostPanel key={active.artifact_id} project={project}
              context={{ ...analysisContext, requirement_id: active.artifact_id }} t={t} onExecuted={() => void refresh()} />
          </Card></Col>
          <Col xs={24} lg={8}><Card title={t('Human review', '人工审核')}>
            <Space direction="vertical" style={{ width: '100%' }}>
              <Input.TextArea value={interpretation} onChange={e => setInterpretation(e.target.value)} placeholder={t('Human interpretation', '人工理解')} />
              <Input.TextArea value={revised} onChange={e => setRevised(e.target.value)} placeholder={t('Revised AI interpretation', '修订 AI 理解')} />
              <Input.TextArea value={rule} onChange={e => setRule(e.target.value)} placeholder={t('Business rule', '业务规则')} />
              <Input.TextArea value={criteria} onChange={e => setCriteria(e.target.value)} placeholder={t('Acceptance criteria, one per line', '验收标准，每行一条')} />
              <Input.TextArea value={notes} onChange={e => setNotes(e.target.value)} placeholder={t('Review notes', '审核意见')} />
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
          <Checkbox checked={blocking} onChange={event => setBlocking(event.target.checked)}>{t('Blocking only', '仅阻塞问题')}</Checkbox>
          <Select allowClear style={{ width: 120 }} value={risk} onChange={setRisk} placeholder={t('Risk', '风险')}
            options={['LOW', 'MEDIUM', 'HIGH'].map(value => ({ value }))} />
          <Button onClick={() => exportFile('clarifications.md', questions.map(row =>
            `## ${row.payload.question}\n\n- ID: ${row.artifact_id}\n- Status: ${row.payload.resolution_status}\n- Answer: ${row.payload.answer ?? ''}\n`
          ).join('\n'))}>{t('Export Markdown', '导出 Markdown')}</Button>
        </Space>
        {questions.filter(row => (!blocking || row.payload.blocking) && (!risk || row.payload.risk_level === risk)).map(row =>
          <Card size="small" key={row.artifact_id} title={row.payload.question}>
            <Tag>{row.payload.resolution_status}</Tag><Tag>{row.payload.risk_level}</Tag>
            <Input value={answers[row.artifact_id] ?? row.payload.answer}
              onChange={event => setAnswers({ ...answers, [row.artifact_id]: event.target.value })} placeholder={t('Answer', '答复')} />
            <Button disabled={!actor || !answers[row.artifact_id]?.trim() || busy} onClick={() => void act(() => request(
              `${records}/question/${row.artifact_id}`, 'PATCH',
              { expected_version: row.version, owner: actor, answer: answers[row.artifact_id] },
            ))}>{t('Save resolution', '保存确认结果')}</Button>
          </Card>)}
      </Space> },
      { key: 'baseline', label: t('Requirement Baseline', '需求基线'), children: <Space direction="vertical" style={{ width: '100%' }}>
        {identity}
        <Button disabled={!actor || busy} onClick={() => void act(() => request(records + '/baselines', 'POST', {
          approver: actor, requirement_versions: Object.fromEntries(requirements.map(row => [row.artifact_id, row.version])),
        }))}>{t('Lock baseline', '锁定基线')}</Button>
        {baselines.map(row => <Button key={row.artifact_id} onClick={() => setBaseline(row)}>{row.artifact_id} · {row.payload.approver}</Button>)}
        {baseline && <Card>
          <Button onClick={() => exportFile(`baseline-${baseline.artifact_id}.md`,
            `# Baseline ${baseline.artifact_id}\n\n\`\`\`json\n${format(baseline)}\n\`\`\`\n`)}>{t('Export Markdown', '导出 Markdown')}</Button>
          <pre style={{ whiteSpace: 'pre-wrap' }}>{format(baseline)}</pre>
        </Card>}
      </Space> },
      { key: 'usage', label: t('AI Usage & Cost', 'AI 用量与费用'), children: <AIUsage project={project} t={t} /> },
      { key: 'workflow', label: t('Workflow History', '工作流历史'), children: runs.map(row =>
        <Card key={row.artifact_id} size="small" title={row.payload.state}>
          <p>{row.artifact_id}</p>{row.payload.error && <Alert type="error" message={row.payload.error} />}
          <Button onClick={() => showHistory(`${records}/run/${row.artifact_id}/versions`)}>{t('Execution history', '执行历史')}</Button>
        </Card>) },
    ]} />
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
  const tables = (source.content.tables ?? []) as {
    name: string; database: string | null; columns: { name: string; meaning: string }[]
  }[]
  const options = tables.flatMap(table => table.columns.map(column => ({
    value: JSON.stringify({ database: table.database, table: table.name, column: column.name }),
    label: [table.database, table.name, column.name].filter(Boolean).join('.'),
    meaning: column.meaning,
  })))
  return <Space wrap style={{ marginTop: 12 }}>
    <Select value={field} style={{ width: 240 }} placeholder={t('Select field', '选择字段')} options={options}
      onChange={value => { setField(value); setMeaning(options.find(item => item.value === value)?.meaning ?? '') }} />
    <Input value={meaning} onChange={e => setMeaning(e.target.value)} placeholder={t('Business meaning', '业务含义')} />
    <Button disabled={!field} onClick={() => field && save({
      ...JSON.parse(field), meaning, expected_version: source.version,
    })}>{t('Save meaning', '保存含义')}</Button>
  </Space>
}
