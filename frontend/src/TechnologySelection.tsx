import { useState } from 'react'
import { AutoComplete, Button, Checkbox, Drawer, Input, Select } from 'antd'
import './technology-selection.css'

const groups = [
  ['storage_architecture', 'Storage and architecture', '数据存储与架构', ['storage','architecture']],
  ['integration', 'Data integration', '数据集成', []],
  ['compute_processing', 'Compute and processing', '数据计算与处理', ['compute','mode','language']],
  ['orchestration_deployment', 'Scheduling and deployment', '任务调度与部署', ['orchestration','deployment']],
  ['quality_monitoring', 'Quality and monitoring', '数据质量与监控', ['quality']],
] as const
const legacyDimensions = [
  ['storage','Storage','数据存储'], ['architecture','Architecture','架构'], ['compute','Engine','计算引擎'],
  ['mode','Processing mode','处理模式'], ['language','Development','开发方式'], ['orchestration','Orchestration','调度'],
  ['deployment','Deployment','部署'], ['quality','Quality','数据质量'],
] as const
const environment = [
  ['source', 'Source database', '源端数据库', ['MySQL','PostgreSQL','SQL Server','Oracle']],
  ['target', 'Target storage engine', '目标存储引擎', ['MySQL','PostgreSQL','ClickHouse','Hive','Iceberg']],
  ['scheduler', 'Existing scheduler', '现有调度平台', ['DolphinScheduler','Airflow','Dagster','Prefect']],
  ['deployment', 'Deployment environment', '部署环境', []],
  ['restrictions', 'Constraints and preferences', '技术限制及偏好', []],
  ['components', 'Other existing components', '其他现有组件', []],
] as const
const stages = [
  ['source','Source data','源数据'], ['change','Change detection','增量数据识别'], ['compute','Compute','数据计算'],
  ['target','Target storage','目标存储'], ['quality','Quality checks','数据质量校验'], ['recovery','Recovery','失败恢复'],
  ['other','Processing step','处理步骤'],
] as const
type Group = typeof groups[number][0]
type Dimension = Group | typeof legacyDimensions[number][0]
type Choice = { dimension: Dimension; state: 'RECOMMENDED' | 'NOT_APPLICABLE' | 'OPEN'; technology: string; detail?: string; rationale: string; evidence: string[] }
type Step = { action: string; title?: string; stage?: typeof stages[number][0]; pending?: boolean; dimensions: Dimension[]; targets: string[] }
type Alternative = { dimension: Dimension; technology: string; tradeoff: string; condition: string; evidence: string[] }
type Issue = { question: string; impact: string; blocking: boolean; decision_stage: 'selection' | 'design' | 'implementation'; evidence: string[]; resolution: string }
type Environment = Partial<Record<typeof environment[number][0], string>>
export type Technology = {
  environment: Environment; rationale?: string
  choices: Choice[]; route: Step[]; alternatives: Alternative[]; issues: Issue[]
}
export const emptyTechnology: Technology = {environment: {}, choices: [], route: [], alternatives: [], issues: []}
type Translate = (en: string, zh: string) => string
const emptyChoice = (dimension: Dimension): Choice => ({dimension, state:'OPEN', technology:'', rationale:'', evidence:[]})

const environmentCandidates: Record<Group, (keyof Environment)[]> = {
  storage_architecture:['target'], integration:['source'], compute_processing:['source','target'],
  orchestration_deployment:['scheduler','deployment'], quality_monitoring:[],
}

export function affectedGroups(value: Technology, saved?: Technology | null) {
  if (!saved?.route.length) return []
  const normalize = (text: string) => text.trim().toLowerCase().replace(/\s+/g,' ')
  const changed = groups.filter(([key,,,legacy]) => {
    const dimensions: Dimension[] = [key,...legacy]
    return dimensions.some(dimension => normalize(value.choices.find(item => item.dimension === dimension)?.technology ?? '')
      !== normalize(saved.choices.find(item => item.dimension === dimension)?.technology ?? ''))
  }).map(([key]) => key)
  if (environment.some(([key]) => normalize(value.environment[key] ?? '') !== normalize(saved.environment[key] ?? '')))
    return groups.map(([key]) => key)
  return changed
}

export function TechnologySelection({ value, saved, affected, constraints, evidenceLabels, inherited, schedule, readOnly, change, t }: {
  value: Technology; saved?: Technology | null; affected: string[]; constraints: string[]; evidenceLabels: Record<string,string>; inherited: Environment
  schedule: string[]; readOnly: boolean; change: (value: Technology) => void; t: Translate
}) {
  const [editRoute, setEditRoute] = useState(false)
  const dimensionOptions = [...groups, ...legacyDimensions].map(([value, en, zh]) => ({value, label:t(en, zh)}))
  const names = Object.fromEntries(dimensionOptions.map(item => [item.value, item.label]))
  function groupChoices(group: typeof groups[number]) {
    const direct = value.choices.find(item => item.dimension === group[0])
    return direct ? [direct] : group[3].flatMap(dimension => value.choices.filter(item => item.dimension === dimension))
  }
  function updateChoice(choice: Choice, updates: Partial<Choice>) {
    const exists = value.choices.some(item => item.dimension === choice.dimension)
    change({...value,choices: exists
      ? value.choices.map(item => item.dimension === choice.dimension ? {...item,...updates} : item)
      : [...value.choices,{...choice,...updates}]})
  }
  const updateStep = (index: number, updates: Partial<Step>) =>
    change({...value,route:value.route.map((step, i) => i === index ? {...step,...updates} : step)})
  function evidence(ids: string[]) {
    const sources = [...new Set(ids.flatMap(id => {
      const field = environment.find(([key]) => id === 'environment.' + key)
      const label = evidenceLabels[id] ?? (field && t(field[1],field[2]))
      return label ? [label] : []
    }))]
    return sources.length > 0 && <details><summary>{t('Evidence','查看依据')}</summary><ul>{sources.map(source => <li key={source}>{source}</li>)}</ul></details>
  }
  const edit = t('Edit','编辑')
  const open = t('Open','待确认')
  const na = t('Not applicable','不适用')
  return <article className="selection-document">
    <section>
      <h3>01 {t('Technology environment and constraints','技术环境与约束')}</h3>
      <div className="selection-environment">
        {environment.slice(0,5).map(([key,en,zh,options]) => {
          const label = t(en,zh)
          const stored = value.environment[key] ?? ''
          const update = (text: string) => change({...value,environment:{...value.environment,[key]:text}})
          return <label key={key} className={key === 'restrictions' ? 'selection-wide' : undefined}>
            <span>{label}</span>
            {key === 'restrictions'
              ? <Input.TextArea rows={2} value={stored} onChange={event => update(event.target.value)} readOnly={readOnly} maxLength={2000} />
              : options.length ? <AutoComplete aria-label={label} disabled={readOnly} value={stored}
                  placeholder={inherited[key] || open} options={options.map(value => ({value}))}
                  filterOption={(input, option) => (option?.value ?? '').toLowerCase().includes(input.toLowerCase())} onChange={update}>
                  <Input maxLength={2000} />
                </AutoComplete>
              : <Input value={stored} placeholder={t('Existing servers / cloud / K8s','现有服务器 / 云平台 / K8s')}
                  onChange={event => update(event.target.value)} readOnly={readOnly} maxLength={2000} />}
            {!stored && inherited[key] && <small>{t('Inherited from confirmed requirements','继承自已确认需求')}</small>}
          </label>
        })}
      </div>
      <details className="selection-more">
        <summary>{t('Inherited requirements and other components','继承的约束及其他组件')}</summary>
        {constraints.length > 0 && <ul>{constraints.map(constraint => <li key={constraint}>{constraint}</li>)}</ul>}
        <label>{t('Other existing components','其他现有组件')}
          <Input.TextArea rows={2} value={value.environment.components ?? ''} readOnly={readOnly} maxLength={2000}
            onChange={event => change({...value,environment:{...value.environment,components:event.target.value}})} />
        </label>
      </details>
    </section>
    <section>
      <header><h3>02 {t('Technology stack','技术栈选型')}</h3><small>{t('5 selection dimensions','5 个选型维度')}</small></header>
      <div className="selection-table-wrap">
        <table className="selection-table">
          <thead><tr><th>{t('Dimension','选型维度')}</th><th>{t('Recommended technology','推荐技术')}</th><th>{t('Rationale','选型依据')}</th></tr></thead>
          <tbody>{groups.map(group => {
            const choices = groupChoices(group)
            const label = t(group[1],group[2])
            const candidates = [...new Set([
              ...choices.map(item => item.technology),
              ...(saved?.choices ?? []).filter(item => item.dimension === group[0] || (group[3] as readonly string[]).includes(item.dimension)).map(item => item.technology),
              ...value.alternatives.filter(item => item.dimension === group[0] || (group[3] as readonly string[]).includes(item.dimension)).map(item => item.technology),
              ...environmentCandidates[group[0]].map(key => value.environment[key] || inherited[key] || ''),
              ...(value.environment.components ?? '').split(/[，、,；;\n]+/),
            ].map(item => item.trim()).filter(Boolean))]
            return <tr key={group[0]}><th scope="row">{label}
              {affected.includes(group[0]) && <small>{t('Needs reassessment','待重新评估')}</small>}</th>
              <td>{(choices.length ? choices : [emptyChoice(group[0])]).map(choice => {
                const name = choices.length > 1 ? names[choice.dimension] : ''
                const placeholder = choice.state === 'NOT_APPLICABLE' ? na : open
                return <div key={choice.dimension} className="selection-choice">
                  {name && <small>{name}</small>}
                  {readOnly ? <span>{choice.technology || placeholder}</span> :
                    <AutoComplete aria-label={name ? `${label} · ${name}` : label} value={choice.technology} placeholder={placeholder}
                      options={candidates.map(value => ({value}))}
                      filterOption={(input, option) => (option?.value ?? '').toLowerCase().includes(input.toLowerCase())}
                      onChange={technology => updateChoice(choice,{technology,
                        state: technology.trim() ? 'RECOMMENDED' : choice.state === 'NOT_APPLICABLE' ? 'NOT_APPLICABLE' : 'OPEN',
                      })}><Input maxLength={2000} /></AutoComplete>}
                  {choice.technology && choice.state === 'OPEN' && <small>{t('Some details still open','部分条件待确认')}</small>}
                </div>
              })}</td>
              <td>{choices.some(item => item.rationale || item.evidence.length) ? <details>
                <summary>{t('View rationale','查看选型依据')}</summary>
                {choices.map(item => <div key={item.dimension}>
                  {choices.length > 1 && <strong>{names[item.dimension]}</strong>}
                  {item.rationale && <p>{item.rationale}</p>}
                  {evidence(item.evidence)}
                </div>)}
              </details> : '—'}</td>
            </tr>
          })}</tbody>
        </table>
      </div>
    </section>
    <section>
      <header><h3>03 {t('Implementation route','技术实现路线')}</h3>
        {!readOnly && <Button type="link" onClick={() => setEditRoute(true)}>{edit}</Button>}</header>
      {value.route.length ? <ol className="selection-flow">
        {value.route.map((step,index) => {
          const stage = stages.find(item => item[0] === step.stage)
          const needsReview = affected.length > 0 && (!step.dimensions.length || groups.some(([key,,,legacy]) =>
            affected.includes(key) && step.dimensions.some(dimension => dimension === key || (legacy as readonly string[]).includes(dimension))))
          return <li key={index} className={step.pending || needsReview ? 'selection-node-pending' : undefined}>
            <strong>{step.title || (stage && stage[0] !== 'other' ? t(stage[1],stage[2]) : t('Step','步骤') + ' ' + (index+1))}
              {step.pending && `（${open}）`}</strong>
            <div>{step.action}</div>
            {needsReview && <small>{t('Needs compatibility review','兼容性待复核')}</small>}
            {!!step.targets.length && <small>{step.targets.join(' / ')}</small>}
          </li>
        })}
      </ol> : <p className="selection-empty">{t('No implementation route yet','暂无技术实现路线')}</p>}
      {!!schedule.length && <p className="selection-schedule">◷ {schedule.join(' · ')}</p>}
    </section>
    <Drawer open={editRoute} onClose={() => setEditRoute(false)} title={t('Implementation route','技术实现路线')} width="min(560px, 100vw)">
      <div className="selection-editor">
        {value.route.map((step,index) => <fieldset key={index}>
          <legend>{t('Step','步骤')} {index+1}</legend>
          <Select aria-label={t('Stage','阶段')} value={step.stage ?? 'other'} disabled={readOnly}
            options={stages.map(([value,en,zh]) => ({value,label:t(en,zh)}))}
            onChange={stage => updateStep(index,{stage})} />
          <label>{t('Title','标题')}<Input value={step.title ?? ''} readOnly={readOnly} maxLength={2000}
            onChange={event => updateStep(index,{title:event.target.value})} /></label>
          <label>{t('Description','说明')}<Input.TextArea rows={2} value={step.action} readOnly={readOnly} maxLength={2000}
            onChange={event => updateStep(index,{action:event.target.value})} /></label>
          <label>{t('Related dimensions','关联维度')}<Select mode="multiple" disabled={readOnly} value={step.dimensions}
            options={dimensionOptions} onChange={dimensions => updateStep(index,{dimensions})} /></label>
          <label>{t('Target tables, comma separated','目标表，逗号分隔')}
            <Input value={step.targets.join(',')} readOnly={readOnly}
              onChange={event => updateStep(index,{targets:event.target.value.split(',')})} /></label>
          <Checkbox checked={step.pending ?? false} disabled={readOnly} onChange={event => updateStep(index,{pending:event.target.checked})}>{open}</Checkbox>
          <Button disabled={readOnly} onClick={() => change({...value,route:value.route.filter((_,i) => i !== index)})}>{t('Remove step','删除步骤')}</Button>
        </fieldset>)}
        <Button disabled={readOnly || value.route.length >= 15}
          onClick={() => change({...value,route:[...value.route,{action:'',dimensions:[],targets:[]}]})}>{t('Add step','新增步骤')}</Button>
      </div>
    </Drawer>
  </article>
}
