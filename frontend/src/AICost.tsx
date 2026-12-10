import { useSessionDraft } from './useSessionDraft'
import { useEffect, useState } from 'react'
import { Alert, Button, Card, Input, InputNumber, Select, Space, Table, Tag } from 'antd'

type Translate = (en: string, zh: string) => string
type Price = { provider: string; model: string; hit: string; miss: string; output: string; tier: string; source: string; thinking_supported: boolean; version?: string; effective_at?: string }
type Budget = { project: string; stage: string; request: string; maximum_requests: number; maximum_retries: number; warning_threshold: string }
type Attempt = { plan_id: string; attempt: number; model: string; operation: string; stage: string; status: string; cost?: string; created_at: string; usage?: Record<string, number> }
type Plan = {
  id: string; run_id?: string; status: string; operation: string; provider: string; model: string; thinking: string
  prompt_version: string; scope: string; context_breakdown: Record<string, number>
  estimated_input: number; estimated_output: number; max_output: number; attempts: number
  estimated_cost: string; reserved_cost: string; remaining_project_budget: string; remaining_stage_budget: string
  estimation_confidence: string; cache_source?: string; budget_blocked: boolean
  result?: { usage: Record<string, number | null>; usage_based_cost: string | null; uncertain_count: number; valid_output: boolean; request_count: number; retries: number
    duration_ms: number; error?: string; finish_reason?: string; estimated_saved_cost: string; estimated_saved_tokens: number }
}

async function ai<T>(path: string, method = 'GET', body?: object): Promise<T> {
  const response = await fetch('/api/ai' + path, {
    method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data
}

export function AIExecutionCostPanel({ project, context, t, onExecuted, onStarted, draftScope = 'full', fixedContext = false, initialEstimate = false }: {
  project: string; context: object; t: Translate; onExecuted: () => void; onStarted?: (runId: string) => void; draftScope?: string; fixedContext?: boolean; initialEstimate?: boolean
}) {
  const prefix = `/projects/${project}`
  const [options, setOptions] = useState<Price[]>([])
  const draftKey = `copilot:analysis:${project}:parameters:${draftScope}`
  const [model, setModel] = useSessionDraft<string | undefined>(`${draftKey}:model`, undefined)
  const [thinking, setThinking] = useSessionDraft(`${draftKey}:thinking`, 'disabled')
  const [scope, setScope] = useSessionDraft(`${draftKey}:scope`, 'focused')
  const [output, setOutput] = useSessionDraft(`${draftKey}:output`, 4096)
  const [attempts, setAttempts] = useSessionDraft(`${draftKey}:attempts`, 1)
  const [estimate, setEstimate] = useState<{ key: string; plan: Plan }>()
  const [execution, setExecution] = useState<Plan>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [enabled, setEnabled] = useState(initialEstimate)
  const signature = JSON.stringify(context)
  const contextScope = fixedContext ? 'focused' : scope
  const planKey = JSON.stringify([prefix, signature, model, thinking, contextScope, attempts, output])
  const plan = estimate?.key === planKey ? estimate.plan : undefined

  useEffect(() => {
    ai<{ provider: string; prices: Price[] }>('/pricing').then(data => {
      setOptions(data.prices.filter(price => price.provider === data.provider))
    }).catch(err => setError(err.message))
  }, [])

  useEffect(() => {
    if (!enabled) return
    setEstimate(undefined)
    setError('')
    let active = true
    const timer = setTimeout(() => {
      ai<Plan>(prefix + '/preflight', 'POST', {
        ...JSON.parse(signature), model, thinking, scope:contextScope, attempts, max_output: output,
      }).then(value => { if (active) setEstimate({ key: planKey, plan: value }) }).catch(err => { if (active) setError(err.message) })
    }, 250)
    return () => { active = false; clearTimeout(timer) }
  }, [prefix, signature, model, thinking, contextScope, attempts, output, enabled])

  useEffect(() => {
    if (!execution || !['QUEUED', 'RUNNING'].includes(execution.status)) return
    const timer = setInterval(() => {
      ai<Plan>(prefix + '/plans/' + execution.id).then(value => {
        setExecution(value)
        if (!['QUEUED', 'RUNNING'].includes(value.status)) onExecuted()
      }).catch(err => setError(err.message))
    }, 1500)
    return () => clearInterval(timer)
  }, [prefix, execution?.id, execution?.status])

  async function confirm() {
    if (!plan) return
    setBusy(true)
    try {
      const started = await ai<Plan>(`${prefix}/plans/${plan.id}/execute`, 'POST', { confirmed: true })
      setExecution(started)
      if (started.run_id) onStarted?.(started.run_id)
      setEnabled(false)
      setEstimate(undefined)
      setError('')
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }

  const result = execution?.result
  const actual = (name: string) => result?.usage[name] ?? t('Unknown', '未知')
  function ratio(part: string, total: string) {
    const value = result?.usage[part]
    const count = result?.usage[total]
    return value == null || !count ? t('Unknown', '未知') : (100 * value / count).toFixed(1) + '%'
  }
  const operation = plan?.operation ?? execution?.operation
  return <Card size="small" title={t('AI execution cost', 'AI 执行费用')}>
    <Space direction="vertical" style={{ width: '100%' }}>
      {operation && <strong>{operation}</strong>}
      <Space wrap>
        <Select aria-label={t('Model', '模型')} value={model} allowClear onChange={setModel}
          placeholder={t('Server default model', '服务端默认模型')} style={{ width: 180 }}
          options={[...new Set(options.map(price => price.model))].map(value => ({ value }))} />
        <Select aria-label={t('Thinking mode', '推理模式')} value={thinking} onChange={setThinking}
          options={[{ value: 'disabled', label: t('Thinking disabled', '关闭推理') },
            { value: 'enabled', label: t('Thinking enabled', '开启推理') },
            { value: 'provider_default', label: t('Provider default', '供应商默认') }]} />
        {!fixedContext && <Select aria-label={t('Context scope', '上下文范围')} value={scope} onChange={setScope}
          options={[{ value: 'focused', label: t('Focused', '聚焦上下文') }, { value: 'full', label: t('Full', '完整上下文') }]} />}
        <label>{t('Max output tokens', '最大输出 Token')} <InputNumber min={128} max={32768} value={output} onChange={value => value && setOutput(value)} /></label>
        <label>{t('Max attempts', '最多请求次数')} <InputNumber min={1} max={4} value={attempts} onChange={value => value && setAttempts(value)} /></label>
      </Space>
      {!enabled && <Button onClick={() => setEnabled(true)} disabled={!!execution && ['QUEUED', 'RUNNING'].includes(execution.status)}>
        {t('Estimate cost', '预估费用')}</Button>}
      {error && <Alert type="error" message={error} />}
      {plan && <>
        <div>{plan.provider} / {plan.model} · {plan.thinking} · {plan.prompt_version} · {plan.scope}</div>
        <div>{Object.entries(plan.context_breakdown).map(([key, value]) => <Tag key={key}>{key} {value}</Tag>)}</div>
        <div>{t('Estimated input / output', '预计输入 / 输出')} {plan.estimated_input} / {plan.estimated_output} · {t('Confidence', '置信度')} {plan.estimation_confidence}</div>
        <div>{t('Estimated / reserved USD', '预计 / 预留美元')} {plan.estimated_cost} / {plan.reserved_cost}</div>
        <div>{t('Stage / project budget remaining', '阶段 / 项目剩余预算')} {plan.remaining_stage_budget} / {plan.remaining_project_budget}</div>
        <div>{plan.cache_source ? `${t('Application cache available', '可使用应用缓存')} · ${plan.cache_source}` : t('No application cache entry', '暂无应用缓存')}</div>
        {plan.budget_blocked && <Alert type="warning" message="BUDGET_BLOCKED" />}
        <Button type="primary" loading={busy} disabled={plan.budget_blocked} onClick={() => void confirm()}>
          {t('Confirm & Generate', '确认并生成')}
        </Button>
      </>}
      {execution && <Tag>{execution.status}</Tag>}
      {result && execution && <>
        <div>{t('Estimated → actual input / output', '输入 / 输出 预计 → 实际')} {execution.estimated_input} → {actual('prompt_tokens')} / {execution.estimated_output} → {actual('completion_tokens')}</div>
        <div>{t('Estimated → measured USD', '费用预计 → 已测量美元')} {execution.estimated_cost} → {result.usage_based_cost ?? t('Unknown', '未知')}</div>
        <div>{t('Reasoning / provider cache hit', '推理 / 供应商缓存命中')} {ratio('reasoning_tokens', 'completion_tokens')} / {ratio('prompt_cache_hit_tokens', 'prompt_tokens')}</div>
        {result.uncertain_count > 0 && <Alert type="warning" message={t('Some provider charges are uncertain.', '部分供应商费用待确认。')} />}
        <div>{result.valid_output ? t('Valid output', '有效输出') : t('No valid output', '无有效输出')}</div>
        <div>{t('Requests / retries', '请求 / 重试')} {result.request_count} / {result.retries} · {result.duration_ms} ms · {result.finish_reason ?? '—'}</div>
        <div>{t('Project budget remaining', '项目剩余预算')} {execution.remaining_project_budget}</div>
        {execution.cache_source && <div>{t('Original execution and estimated savings', '原执行及节省估算')} {execution.cache_source} · {result.estimated_saved_tokens} Token · USD {result.estimated_saved_cost}</div>}
        {result.error && <Alert type="error" message={result.error} />}
      </>}
    </Space>
  </Card>
}

export function BudgetEditor({ path, t }: { path: string; t: Translate }) {
  const [budget, setBudget] = useState<Budget>()
  const [status, setStatus] = useState('')
  useEffect(() => { ai<Budget>(path).then(setBudget).catch(err => setStatus(err.message)) }, [path])
  const labels = { project: t('Project USD', '项目预算美元'), stage: t('Stage USD', '阶段预算美元'),
    request: t('Request USD', '单次预算美元'), maximum_requests: t('Maximum requests', '请求上限'),
    maximum_retries: t('Maximum retries', '重试上限'), warning_threshold: t('Warning threshold', '预警比例') }
  return <Card title={t('AI budget', 'AI 预算')} size="small"><Space wrap>
    {budget && Object.entries(labels).map(([key, label]) =>
      <label key={key}>{label} <InputNumber min={0} value={Number(budget[key as keyof Budget])}
        onChange={value => value !== null && setBudget({ ...budget, [key]: value })} /></label>)}
    {budget && <Button onClick={() => void ai(path, 'PUT', budget).then(() => setStatus(t('Saved', '已保存'))).catch(err => setStatus(err.message))}>
      {t('Save budget', '保存预算')}</Button>}
    {status && <span role="status">{status}</span>}
  </Space></Card>
}

export function ModelPricing({ t }: { t: Translate }) {
  const [price, setPrice] = useState<Price>({ provider: 'deepseek', model: '', hit: '', miss: '', output: '', tier: 'conservative', source: '', thinking_supported: true })
  const [effective, setEffective] = useState('')
  const [status, setStatus] = useState('')
  const [rows, setRows] = useState<Price[]>([])
  const load = () => ai<{ prices: Price[] }>('/pricing').then(data => setRows(data.prices)).catch(err => setStatus(err.message))
  useEffect(() => { void load() }, [])
  return <Card title={t('Model pricing · USD per 1M tokens', '模型定价 · 每百万 Token 美元')} size="small">
    <Space direction="vertical">
      <Space wrap>
        {(['provider', 'model', 'hit', 'miss', 'output', 'tier', 'source'] as const).map(key =>
          <Input key={key} aria-label={key} placeholder={key} value={price[key]}
            onChange={event => setPrice({ ...price, [key]: event.target.value })} />)}
        <label><input type="checkbox" checked={price.thinking_supported}
          onChange={event => setPrice({ ...price, thinking_supported: event.target.checked })} /> {t('Explicit thinking control', '支持显式推理配置')}</label>
        <label>{t('Effective time', '生效时间')} <Input type="datetime-local" value={effective}
          onChange={event => setEffective(event.target.value)} /></label>
        <Button onClick={() => void ai('/pricing', 'POST', {
          ...price, effective_at: effective ? new Date(effective).toISOString() : undefined,
        }).then(() => {
          setStatus(t('Price version saved', '价格版本已保存')); void load()
        }).catch(err => setStatus(err.message))}>{t('Save price version', '保存价格版本')}</Button>
      </Space>
      {status && <span role="status">{status}</span>}
      {rows.map(row => <Tag key={row.version}>{row.provider} / {row.model} · {row.hit} / {row.miss} / {row.output}</Tag>)}
    </Space>
  </Card>
}

export function AIUsage({ project, t }: { project: string; t: Translate }) {
  const prefix = `/projects/${project}`
  const [data, setData] = useState<{ budget: Budget; remaining: string; reserved: string; warning: boolean; attempts: Attempt[]; plans: Plan[] }>()
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    const load = () => void ai<typeof data>(prefix + '/usage').then(setData).catch(err => setError(err.message))
    load()
    const timer = setInterval(load, 4000)
    return () => clearInterval(timer)
  }, [prefix])
  const rows = (data?.attempts ?? []).filter(row =>
    [row.operation, row.stage, row.model, row.status, row.created_at].join(' ').toLowerCase().includes(filter.toLowerCase()))
  const paid = rows.reduce((total, row) => total + Number(row.cost ?? 0), 0)
  const successful = new Set(data?.plans.filter(plan => ['SUCCESS','CACHE_HIT'].includes(plan.status)).map(plan => plan.id))
  const distinctArtifacts = new Set(rows.filter(row => successful.has(row.plan_id)).map(row => row.plan_id)).size
  const count = (field: string) => {
    const values = rows.flatMap(row => row.usage?.[field] ?? [])
    if (!rows.length) return 0
    if (!values.length) return t('Unknown', '未知')
    const total = values.reduce((sum, value) => sum + value, 0)
    return values.length === rows.length ? total : t(`${total} known`, `${total}（已知）`)
  }
  const chart = (key: (row: Attempt) => string) => [...new Set(rows.map(key))].sort().map(label => ({
    label, value: rows.filter(row => key(row) === label).reduce((sum, row) => sum + Number(row.cost ?? 0), 0),
    tokens: rows.filter(row => key(row) === label).reduce((sum, row) =>
      sum + (row.usage?.prompt_tokens ?? 0) + (row.usage?.completion_tokens ?? 0), 0),
  }))
  const exportCsv = () => {
    const keys = ['plan_id', 'attempt', 'model', 'stage', 'status', 'created_at', 'cost'] as const
    const escape = (value: unknown) => '"' + String(value ?? '').replace(/"/g, '""').replace(/^[=+@-]/, "'$&") + '"'
    const text = [keys.join(','), ...rows.map(row => keys.map(key => escape(row[key])).join(','))].join('\n')
    const url = URL.createObjectURL(new Blob([text], { type: 'text/csv' }))
    const link = document.createElement('a'); link.href = url; link.download = 'ai-usage.csv'; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <Space direction="vertical" style={{ width: '100%' }}>
    <BudgetEditor path={prefix + '/budget'} t={t} />
    {error && <Alert type="error" message={error} />}
    {data && <>
      {data.warning && <Alert type="warning" message={t('Budget warning threshold reached', '已达到预算预警阈值')} />}
      <Card size="small">
        <div>{t('Project budget / reserved / remaining USD', '项目预算 / 预留 / 剩余美元')} {data.budget.project} / {data.reserved} / {data.remaining}</div>
        <div>{t('Measured USD / request count', '已测量费用美元 / 请求数')} {paid.toFixed(7)} / {rows.length}</div>
        <div>{t('Average measured cost per successful execution (USD)', '每次成功执行平均已测量费用（美元）')} {distinctArtifacts
           ? (rows.filter(row => successful.has(row.plan_id)).reduce((sum, row) => sum + Number(row.cost ?? 0), 0) / distinctArtifacts).toFixed(7) : '—'}</div>
        <div>{t('Input / output / reasoning / cache hit tokens', '输入 / 输出 / 推理 / 缓存命中 Token')} {count('prompt_tokens')} / {count('completion_tokens')} / {count('reasoning_tokens')} / {count('prompt_cache_hit_tokens')}</div>
        <div>{t('Successful / failed / uncertain requests', '成功 / 失败 / 费用待定请求')} {rows.filter(row => row.status === 'SUCCESS').length} / {rows.filter(row => ['FAILED','TRUNCATED'].includes(row.status)).length} / {rows.filter(row => row.status === 'UNCERTAIN_CHARGE' || row.cost == null && row.status === 'TRUNCATED').length}</div>
        <div>{t('Failed request cost / application cache savings USD', '失败请求费用 / 应用缓存节省美元')} {rows.filter(row => row.status !== 'SUCCESS').reduce((sum, row) => sum + Number(row.cost ?? 0), 0).toFixed(7)} / {data.plans.reduce((sum, plan) => sum + Number(plan.result?.estimated_saved_cost ?? 0), 0).toFixed(7)}</div>
      </Card>
      <Input placeholder={t('Filter module, model, UTC date or status', '筛选模块、模型、UTC 日期或状态')} value={filter} onChange={event => setFilter(event.target.value)} />
      <Button onClick={exportCsv}>{t('Export CSV', '导出 CSV')}</Button>
      {[{ title: t('Daily trend', '每日趋势'), items: chart(row => row.created_at.slice(0, 10)) },
        { title: t('Module costs', '模块成本'), items: chart(row => row.stage) }].map(({ title, items }) =>
        <Card size="small" title={title} key={title}>{items.map(item =>
          <div key={item.label}><span>{item.label} · {item.tokens} Token · USD {item.value.toFixed(7)}</span>{' '}
            <meter aria-label={item.label} min={0} max={Math.max(.0000001, ...items.map(value => value.value))} value={item.value} /></div>)}</Card>)}
      <Table size="small" rowKey={row => `${row.plan_id}:${row.attempt}`} dataSource={rows}
        columns={['created_at', 'model', 'operation', 'status', 'cost'].map(key => ({ title: key, dataIndex: key }))} />
    </>}
  </Space>
}
