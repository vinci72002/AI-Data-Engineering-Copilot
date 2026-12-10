import { useEffect, useState } from 'react'
import { Alert, Button, Card, Checkbox, Col, Drawer, Input, Row, Select, Space, Spin, Tag, Tree, Typography } from 'antd'
import { Project } from './api'
import { AIExecutionCostPanel } from './AICost'
import { affectedGroups, emptyTechnology, Technology, TechnologySelection } from './TechnologySelection'
import { useSessionDraft } from './useSessionDraft'

export type Stage = 'selection' | 'design' | 'code' | 'tests'
type State = 'NOT_STARTED' | 'GENERATING' | 'PENDING_CONFIRMATION' | 'CONFIRMED' | 'GENERATION_FAILED' | 'STALE'
type Blocker = 'ANALYSIS_REQUIRED' | 'SELECTION_REQUIRED' | 'DESIGN_REQUIRED'
type CodeFile = { path: string; content: string }
type Revision = {
  id: string; version: number; state: State; analysis_version_id: string; analysis_version: number
  upstream_version?: number; reviewer?: string; reassessment_dimensions?: string[]
  content: { stage: Stage; files?: CodeFile[]; technology?: Technology | null; [key: string]: CodeFile[] | Technology | string | null | undefined }
}
type StageView = { stage: Stage; state: State; blocker: Blocker | null; analysis_version_id: string | null; revision: Revision | null
  generation_available: boolean; generation_error?: string; blocker_detail?: string; inherited_constraints: string[]; evidence_labels: Record<string,string>
  inherited_environment?: Technology['environment']; confirmed_schedule?: string[]; analysis_version?: number }
type Translate = (en: string, zh: string) => string

const labels = {
  NOT_STARTED: ['Not started', '未开始'], GENERATING: ['Generating', '生成中'],
  PENDING_CONFIRMATION: ['Pending confirmation', '待确认'], CONFIRMED: ['Confirmed', '已确认'],
  GENERATION_FAILED: ['Generation failed', '生成失败'], STALE: ['Update required', '待更新'],
} as const

const blockers = {
  ANALYSIS_REQUIRED: ['Confirm the requirement analysis in Human Review.', '请先在人工审核中整体确认需求分析。'],
  SELECTION_REQUIRED: ['Confirm the current technology selection first.', '请先确认当前版本的技术选型。'],
  DESIGN_REQUIRED: ['Confirm the current technical design first.', '请先确认当前版本的技术方案。'],
} as const

const sections = {
  selection: [
    ['environment', 'Technical environment', '技术环境'], ['stack', 'Technology stack', '技术栈'],
    ['processing', 'Processing mode', '处理模式'], ['recommendation', 'Selection recommendation', '选型建议'],
  ],
  design: [
    ['architecture', 'Data architecture', '数据架构'], ['physical_model', 'Physical model', '物理模型'],
    ['processing', 'Processing flow', '处理流程'], ['scheduling', 'Scheduling', '调度'],
    ['error_handling', 'Error handling', '异常处理'], ['deployment', 'Deployment', '部署方案'],
  ],
  code: [],
  tests: [
    ['scenarios', 'Test scenarios', '测试场景'], ['cases', 'Test cases', '测试用例'],
    ['fixtures', 'Test data', '测试数据'], ['validation_sql', 'Validation SQL', '验证 SQL'],
    ['acceptance_matrix', 'Acceptance matrix', '验收矩阵'],
  ],
} as const

async function request<T>(url: string, method = 'GET', body?: object): Promise<T> {
  const response = await fetch(url, {
    method, headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data
}

export function Development({ projects, stage, t }: { projects: Project[]; stage: Stage; t: Translate }) {
  const [selected, setSelected] = useSessionDraft<string | undefined>('copilot:requirements:project', undefined)
  const project = projects.find(item => item.id === selected)?.id ?? projects[0]?.id
  if (!project) return <Alert type="info" message={t('Create a project to start.', '请先创建项目。')} />
  return <>
    <Select value={project} onChange={setSelected} style={{ width: 280, marginBottom: 16 }}
      options={projects.map(item => ({ value: item.id, label: item.name }))} />
    <DevelopmentStage key={`${project}:${stage}`} project={project} stage={stage} t={t} />
  </>
}

function DevelopmentStage({ project, stage, t }: { project: string; stage: Stage; t: Translate }) {
  const base = `/api/projects/${project}/development`
  const url = `${base}/${stage}`
  const [view, setView] = useState<StageView>()
  const [history, setHistory] = useState<Revision[]>([])
  const [historical, chooseVersion] = useState<number>()
  const [draft, setDraft] = useState<Revision['content']>({ stage })
  const [reviewer, setReviewer] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [snapshot, setSnapshot] = useState<{id:string; markdown?:string; error?:string}>()
  const [reviewBlockers, setReviewBlockers] = useState(false)
  const [showReassessment, setShowReassessment] = useState(false)
  const [reviewedReassessment, setReviewedReassessment] = useState(false)

  function load() {
    return Promise.all([request<StageView[]>(base), request<Revision[]>(url + '/versions')])
  }
  function populate([views, versions]: [StageView[], Revision[]]) {
    const current = views.find(item => item.stage === stage)
    setView(current)
    setHistory(versions)
    setDraft(current?.revision?.content ?? { stage })
    setReviewedReassessment(false)
  }
  useEffect(() => {
    let active = true
    load().then(result => { if (active) populate(result) })
      .catch(reason => { if (active) setError(reason.message) })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [base, stage])

  async function mutate(action: () => Promise<Revision>) {
    setBusy(true)
    setError('')
    try {
      await action()
      populate(await load())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally { setBusy(false) }
  }

  const archived = history.find(item => item.version === historical)
  const displayed = archived ?? view?.revision
  const content = archived?.content ?? draft
  const dirty = JSON.stringify(draft) !== JSON.stringify(view?.revision?.content ?? { stage })
  const readOnly = busy || !!view?.blocker || !!archived
  const generating = view?.state === 'GENERATING'
  const shownState = archived?.state ?? view?.state
  const snapshotId = displayed?.analysis_version_id ?? view?.analysis_version_id
  const snapshotVersion = displayed?.analysis_version ?? view?.analysis_version
  const currentSnapshot = !displayed || displayed.analysis_version_id === view?.analysis_version_id
  const technology = content.technology ?? emptyTechnology
  const pendingBlockers = technology.issues.filter(issue => issue.blocking && !issue.resolution?.trim()).length
  const savedTechnology = view?.revision?.content.technology
  const savedAffected = view?.revision?.reassessment_dimensions ?? []
  const affected = archived ? archived.reassessment_dimensions ?? [] : [...new Set([
    ...savedAffected, ...affectedGroups(technology,savedTechnology),
  ])]
  const canConfirm = view?.state === 'PENDING_CONFIRMATION' ||
    (stage === 'selection' && currentSnapshot && view?.state === 'STALE' && savedAffected.length > 0)
  const structuredReady = !!technology.route.length && technology.choices.some(choice =>
    choice.state !== 'NOT_APPLICABLE' && !!choice.technology.trim())

  useEffect(() => {
    if (!generating) return
    let active = true
    const timer = setInterval(() => {
      load().then(result => { if (active) populate(result) })
        .catch(reason => { if (active) setError(reason.message) })
    }, 1500)
    return () => { active = false; clearInterval(timer) }
  }, [generating, base])

  async function showSnapshot(id: string) {
    setSnapshot({id})
    try {
      const versions = await request<{payload:{markdown?:string}}[]>(`/api/projects/${project}/requirements/baseline/${id}/versions`)
      setSnapshot(current => current?.id === id ? {...current,markdown:versions[0]?.payload.markdown ?? ''} : current)
    } catch (reason) {
      setSnapshot(current => current?.id === id ? {...current,error:(reason as Error).message} : current)
    }
  }

  return <Space direction="vertical" size="middle" style={{width:'100%'}}>
    {error && <Alert type="error" showIcon message={error} />}
    {!view ? (busy && <Spin />) : <>
      <div className="selection-stage-meta">
        <Space wrap>
        {stage === 'selection' && snapshotId && <Button type="link" onClick={() => void showSnapshot(snapshotId)}>
          {t('Linked confirmed requirements', '关联已确认需求分析版本')}{snapshotVersion && ` · V${snapshotVersion}`}
        </Button>}
        {stage !== 'selection' && shownState && <Tag color={shownState === 'CONFIRMED' ? 'green' : shownState === 'STALE' ? 'orange' : undefined}>
          {t(labels[shownState][0],labels[shownState][1])}
        </Tag>}
        {stage !== 'selection' && displayed?.version && <Tag>v{displayed.version}</Tag>}
        {displayed?.reviewer && <Typography.Text>{t('Confirmed by', '确认人')} · {displayed.reviewer}</Typography.Text>}
        <Select value={historical} allowClear onChange={chooseVersion} placeholder={t('Revision history', '版本历史')}
          style={{width:190}} options={history.map(row => ({value:row.version,label:`v${row.version} · ${t(labels[row.state][0], labels[row.state][1])}`}))} />
        </Space>
        {stage === 'selection' && shownState && <Typography.Text type="secondary">
          {displayed?.version && `V${displayed.version} · `}{t(labels[shownState][0],labels[shownState][1])}
        </Typography.Text>}
      </div>
      {view.blocker && <Alert showIcon type="warning" message={view.blocker_detail || t(blockers[view.blocker][0], blockers[view.blocker][1])} />}
      {view.state === 'STALE' && !savedAffected.length && <Alert showIcon type="warning"
        message={t('Upstream input changed. Review this artifact and save a new draft when the prerequisites are confirmed.',
          '上游版本已变化。前置条件确认后，请检查当前成果并保存为新草稿。')} />}
      {stage !== 'selection' && (displayed?.analysis_version_id || view.analysis_version_id) && <Typography.Text type="secondary">
        {t('Requirement analysis version', '需求分析版本')} · {displayed?.analysis_version_id ?? view.analysis_version_id}
        {displayed?.upstream_version && ` · ${t('Upstream revision', '上游版本')} v${displayed.upstream_version}`}
      </Typography.Text>}
      {stage === 'selection' ? <>
        {view.generation_error && <Alert type="error" showIcon message={view.generation_error} />}
        <TechnologySelection key={historical ?? 'draft'} value={technology} saved={archived ? archived.content.technology : savedTechnology}
          affected={affected} t={t} readOnly={readOnly || generating}
          constraints={currentSnapshot ? view.inherited_constraints : []}
          evidenceLabels={currentSnapshot ? view.evidence_labels : {}}
          inherited={currentSnapshot ? view.inherited_environment ?? {} : {}}
          schedule={currentSnapshot ? view.confirmed_schedule ?? [] : []}
          change={technology => setDraft({...draft, technology})} />
        <Drawer open={!!snapshot} onClose={() => setSnapshot(undefined)}
          title={t('Confirmed requirement analysis', '已确认需求分析')} width="min(800px, 100vw)">
          {snapshot?.error ? <Alert type="error" message={snapshot.error} /> : snapshot?.markdown === undefined ? <Spin />
            : <div style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{snapshot.markdown}</div>}
        </Drawer>
        {sections.selection.some(([key]) => content[key]) && <details>
          <summary>{t('Phase 3.0 selection notes', 'Phase 3.0 选型记录')}</summary>
          {sections.selection.map(([key, en, zh]) => content[key] && <div key={key}>
            <strong>{t(en, zh)}</strong><p style={{whiteSpace:'pre-wrap'}}>{String(content[key])}</p>
          </div>)}
        </details>}
        {!archived && !!affected.length && <Alert showIcon type="warning"
          message={t('Technology changes affect the marked choices, route and related risks.',
            '技术变更影响已标记的选型、实现路线及相关风险。')}
          description={t('Reassess through the budget panel or review compatibility and risk manually before confirming.',
            '可通过预算面板重新评估，也可人工核对技术兼容性、路线和风险后确认。')} />}
        {!archived && !!affected.length && technology.issues.length > 0 && <details>
          <summary>{t('Risks to review', '需复核的风险')}</summary>
          <ul>{technology.issues.map((issue, index) => <li key={index}>
            {issue.question} · {issue.impact}
            {!issue.blocking && ` · ${t('Can be deferred', '可延后处理')}`}
          </li>)}</ul>
        </details>}
      </> : stage === 'code' ? <CodeWorkspace key={historical ?? 'draft'} files={content.files ?? []} readOnly={readOnly}
        change={files => setDraft({...draft,files})} t={t} /> :
        <Row gutter={[12,12]}>{sections[stage].map(([key, en, zh]) => <Col xs={24} lg={12} key={key}>
          <Card title={t(en, zh)} size="small">
            <Input.TextArea aria-label={t(en,zh)} rows={4} value={typeof content[key] === 'string' ? content[key] : ''}
              readOnly={readOnly} onChange={event=>setDraft({...draft,[key]:event.target.value})} />
          </Card>
        </Col>)}</Row>}
      <Space wrap>
        <Button type="primary" disabled={readOnly || generating || (!dirty && view.state !== 'STALE')}
          onClick={()=>void mutate(()=>request(url,'PUT',{expected_version:view.revision?.version ?? 0,
            expected_analysis_version_id:view.analysis_version_id,content:stage === 'selection' && draft.technology ? {
              ...draft, technology:{...draft.technology, route:draft.technology.route.map(step => ({
                ...step, targets:step.targets.map(target => target.trim()).filter(Boolean),
              }))},
            } : draft}))}>
          {t('Save draft', '保存草稿')}</Button>
        {stage === 'selection' ? !archived && <Button
          disabled={!view.generation_available || busy || dirty || generating}
          onClick={() => setShowReassessment(current => !current)}>{t('Reassess', '重新评估')}</Button>
          : <Input value={reviewer} onChange={event=>setReviewer(event.target.value)}
              placeholder={t('Reviewer', '确认人')} style={{width:150}} />}
        <Button disabled={readOnly || dirty || !canConfirm
          || (stage !== 'selection' && !reviewer.trim())
          || (stage === 'selection' && ((!!content.technology && (pendingBlockers > 0 || !structuredReady))
            || (savedAffected.length > 0 && !reviewedReassessment)))}
          onClick={()=>void mutate(()=>request(url+'/confirm','POST',{
            expected_version:view.revision?.version,reviewer:stage === 'selection' ? view.revision?.reviewer || 'Local reviewer' : reviewer,
            reviewed_reassessment:stage === 'selection' && reviewedReassessment,
          }))}>
          {stage === 'selection' ? t('Confirm technology selection', '确认技术选型') : t('Confirm revision', '确认版本')}</Button>
        {stage === 'selection' && !archived && pendingBlockers > 0 &&
          <Button onClick={() => setReviewBlockers(true)}>
            {t(`Resolve blockers (${pendingBlockers})`, `处理阻塞事项（${pendingBlockers}）`)}
          </Button>}
        {stage === 'code' && displayed && <Button href={`${url}/versions/${displayed.version}/archive`}>
          {t('Export saved ZIP', '导出已保存代码 ZIP')}</Button>}
      </Space>
      {stage === 'selection' && !archived && !dirty && !!savedAffected.length && canConfirm &&
        <Checkbox disabled={readOnly || generating} checked={reviewedReassessment}
          onChange={event => setReviewedReassessment(event.target.checked)}>
          {t('I reviewed the affected compatibility, route and risks', '我已核对受影响的技术兼容性、实现路线和风险')}
        </Checkbox>}
      {stage === 'selection' && !archived && showReassessment && view.generation_available && (dirty
        ? <Typography.Text type="secondary">{t('Save the current edits before reassessing.', '请先保存当前修改，再重新评估。')}</Typography.Text>
        : <AIExecutionCostPanel project={project} draftScope="selection" t={t} fixedContext
            context={{ operation:'selection', selection_version:view.revision?.version ?? 0 }}
            onStarted={() => setView(current => current && {...current,state:'GENERATING'})}
            onExecuted={() => { void load().then(populate).catch(reason => setError(reason.message)) }} />)}
      {stage === 'selection' && !archived && <Drawer open={reviewBlockers} onClose={() => setReviewBlockers(false)}
        title={t('Resolve blocking decisions', '处理阻塞事项')} width="min(520px, 100vw)">
        <div className="selection-editor">
          {technology.issues.map((issue, index) => issue.blocking && <fieldset key={index}>
            <legend>{issue.question}</legend>
            <p>{issue.impact}</p>
            <label>{t('Confirmed answer', '人工确认结果')}
              <Input.TextArea rows={2} maxLength={2000} readOnly={readOnly || generating} value={issue.resolution ?? ''}
                onChange={event => {
                  const resolution = event.target.value
                  setDraft(current => ({...current, technology: {...technology, issues: technology.issues.map(
                    (item, i) => i === index ? {...item, resolution} : item,
                  )}}))
                }} />
            </label>
          </fieldset>)}
          <Button onClick={() => setReviewBlockers(false)}>{t('Done', '完成')}</Button>
        </div>
      </Drawer>}
      {stage !== 'selection' && <Typography.Text type="secondary">
        {t('This page supports manual drafts and confirmation.', '当前支持手动草稿和人工确认。')}
      </Typography.Text>}
    </>}
  </Space>
}

type TreeNode = {key:string; title:string; children?:TreeNode[]}

function CodeWorkspace({ files, change, readOnly, t }: {
  files: CodeFile[]; change: (files: CodeFile[]) => void; readOnly: boolean; t: Translate
}) {
  const [selection, select] = useState<string>()
  const [path, setPath] = useState('')
  const active = files.find(file => file.path === selection) ?? files[0]
  const tree: TreeNode[] = []
  for (const file of files) {
    let nodes = tree
    const segments = file.path.split('/')
    segments.forEach((part,index) => {
      const key = segments.slice(0,index+1).join('/')
      const node = nodes.find(item => item.key === key) ?? { key, title:part }
      if (!nodes.includes(node)) nodes.push(node)
      if (index < segments.length-1) nodes = node.children ??= []
    })
  }
  function add() {
    const relative = path.trim()
    if (!relative || files.some(file => file.path === relative)) return
    change([...files, {path:relative,content:''}])
    select(relative)
    setPath('')
  }
  return <Row gutter={[12,12]}>
    <Col xs={24} md={8}>
      <Card size="small" title={t('Project files', '项目文件')}>
        <Tree treeData={tree} defaultExpandAll selectedKeys={active ? [active.path] : []}
          onSelect={keys => { if (files.some(file => file.path === keys[0])) select(String(keys[0])) }} />
        {!readOnly && <Space.Compact block style={{marginTop:12}}>
          <Input aria-label={t('File path', '文件路径')} placeholder="src/report.sql" value={path} onChange={event=>setPath(event.target.value)} />
          <Button disabled={!path.trim()} onClick={add}>{t('Add', '添加')}</Button>
        </Space.Compact>}
      </Card>
    </Col>
    <Col xs={24} md={16}>
      <Card size="small" title={active?.path ?? t('Code preview', '代码预览')}
        extra={active && !readOnly && <Button type="link" danger onClick={()=>change(files.filter(file=>file.path!==active.path))}>
          {t('Remove', '移除')}</Button>}>
        {active ? <Input.TextArea aria-label={t('File content', '文件内容')} rows={14} value={active.content} readOnly={readOnly}
          style={{fontFamily:'monospace'}} onChange={event=>change(files.map(file=>file.path === active.path ? {...file,content:event.target.value} : file))} />
          : <Typography.Text type="secondary">{t('No files yet', '暂无文件')}</Typography.Text>}
      </Card>
    </Col>
  </Row>
}
