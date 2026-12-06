import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  App as AntApp, Alert, Button, Card, ConfigProvider, Drawer, Form, Input, InputNumber, Layout,
  Menu, Modal, Popconfirm, Segmented, Select, Space, Statistic, Table, Tag, Typography,
} from 'antd'
import enUS from 'antd/locale/en_US'
import zhCN from 'antd/locale/zh_CN'
import {
  ApiOutlined, ApartmentOutlined, AuditOutlined, BarChartOutlined, CodeOutlined,
  DatabaseOutlined, FileTextOutlined, FolderOpenOutlined, HistoryOutlined, LinkOutlined,
  PlusOutlined, SettingOutlined, ThunderboltOutlined,
} from '@ant-design/icons'
import { api, Project, ProjectInput, Revision, Status, statuses } from './api'
import 'antd/dist/reset.css'
import './style.css'
import { BudgetEditor, ModelPricing } from './AICost'
import { Development } from './Development'
import { LLMSettings, Requirements } from './Requirements'

const navigation = [
  [FileTextOutlined, 'Requirement Input', '需求输入', 'documents'],
  [ThunderboltOutlined, 'AI Analysis', 'AI 分析', 'analysis'],
  [AuditOutlined, 'Human Review', '人工审核', 'review'],
  [ApartmentOutlined, 'Technology Selection', '技术选型设计', 'selection'],
  [FileTextOutlined, 'Technical Design', '技术方案生成', 'design'],
  [CodeOutlined, 'Code Generation', '代码生成', 'code'],
  [AuditOutlined, 'Test Plan Generation', '测试方案生成', 'tests'],
  [BarChartOutlined, 'AI Usage & Cost', 'AI 用量与费用', 'usage'],
  [HistoryOutlined, 'Workflow History', '工作流历史', 'workflow'],
] as const
const utilityPages = [['Dashboard', '仪表盘'], ['Projects', '项目'], ['Settings', '设置']] as const
const statusColor: Record<Status, string> = { DRAFT: 'default', ACTIVE: 'cyan', ARCHIVED: 'purple' }

function Workbench({ chinese, setChinese }: { chinese: boolean; setChinese: (value: boolean) => void }) {
  const t = (english: string, chineseText: string) => chinese ? chineseText : english
  const { message } = AntApp.useApp()
  const [page, setPage] = useState('Dashboard')
  const [projects, setProjects] = useState<Project[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [editor, setEditor] = useState<Project | 'new' | null>(null)
  const [saving, setSaving] = useState(false)
  const [history, setHistory] = useState<Project | null>(null)
  const [revisions, setRevisions] = useState<Revision[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState(false)
  const [form] = Form.useForm<ProjectInput>()

  async function refresh() {
    setLoading(true)
    setError(false)
    try { setProjects(await api<Project[]>()) }
    catch { setError(true) }
    finally { setLoading(false) }
  }

  useEffect(() => { void refresh() }, [])
  useEffect(() => {
    if (!history) return
    let current = true
    setHistoryLoading(true)
    setHistoryError(false)
    setRevisions([])
    api<Revision[]>(`/${history.id}/revisions`)
      .then(values => { if (current) setRevisions(values) })
      .catch(() => { if (current) setHistoryError(true) })
      .finally(() => { if (current) setHistoryLoading(false) })
    return () => { current = false }
  }, [history])

  function openEditor(project: Project | 'new') {
    form.setFieldsValue(project === 'new' ? { name: '', description: '', status: 'DRAFT', ai_budget: undefined } : project)
    setEditor(project)
  }

  async function save(values: ProjectInput) {
    if (!editor) return
    setSaving(true)
    try {
      await api(editor === 'new' ? '' : `/${editor.id}`, {
        method: editor === 'new' ? 'POST' : 'PATCH', body: JSON.stringify(values),
      })
      setEditor(null)
      message.success(t('Project saved', '项目已保存'))
      await refresh()
    } catch { message.error(t('Could not save project', '无法保存项目')) }
    finally { setSaving(false) }
  }

  async function remove(project: Project) {
    try {
      await api(`/${project.id}`, { method: 'DELETE' })
      message.success(t('Project deleted', '项目已删除'))
      await refresh()
    } catch { message.error(t('Could not delete project', '无法删除项目')) }
  }

  function statusLabel(status: Status) {
    return { DRAFT: t('Draft', '草稿'), ACTIVE: t('Active', '进行中'), ARCHIVED: t('Archived', '已归档') }[status]
  }

  const showProjects = page === 'Projects' || page === 'Dashboard'
  const current = navigation.find(([, key]) => key === page)
  const utility = utilityPages.find(([key]) => key === page)
  const language = <Segmented value={chinese ? '中文' : 'English'} options={['English', '中文']}
    onChange={value => setChinese(value === '中文')} />

  function menuItem([Icon, key, label]: typeof navigation[number]) {
    return { key, icon: <Icon aria-hidden="true" />, label:t(key,label) }
  }

  return <Layout className="workbench">
    <Layout.Sider width={238} breakpoint="md" collapsedWidth={56}>
      <div className="brand"><span className="brand-icon"><DatabaseOutlined /></span>
        <div><strong>Data Copilot</strong><small>{t('Engineering workspace', '数据工程工作台')}</small></div>
      </div>
      <Menu theme="dark" mode="inline" selectedKeys={[page]} onClick={({ key }) => setPage(key)}
        items={[
          {type:'group', label:t('Requirement Analysis', '需求分析'), children:navigation.slice(0,3).map(menuItem)},
          {type:'group', label:t('Design and Development', '技术设计与研发'), children:navigation.slice(3,7).map(menuItem)},
          {type:'group', label:t('System Management', '系统管理'), children:navigation.slice(7).map(menuItem)},
        ]} />
    </Layout.Sider>
    <Layout>
      <Layout.Header className="topbar"><span><ApiOutlined /> {t('Data Engineering', '数据工程')}</span><Space>{utilityPages.map(([key, label]) =>
        <Button key={key} type={page === key ? 'primary' : 'text'} onClick={() => setPage(key)}>{t(key, label)}</Button>)}{language}</Space></Layout.Header>
      <Layout.Content className="content">
        <div className="page-heading">
          <div><Typography.Title level={1}>{current ? t(current[1], current[2]) : utility ? t(utility[0], utility[1]) : page}</Typography.Title>
          {showProjects && <Typography.Text type="secondary">
            {page === 'Dashboard' ? t('Track project activity and status.', '跟踪项目活动和状态。')
              : t('Manage projects and inspect their revision history.', '管理项目并查看历史版本。')}
          </Typography.Text>}</div>
          {showProjects && <Button type="primary" icon={<PlusOutlined />} onClick={() => openEditor('new')}>
            {t('New project', '新建项目')}
          </Button>}
        </div>
        {page === 'Dashboard' && <div className="metrics">
          <Card><Statistic title={t('Total projects', '项目总数')} value={error || loading ? '—' : projects.length} /></Card>
          {statuses.map(status => <Card key={status}><Statistic title={statusLabel(status)}
            value={error || loading ? '—' : projects.filter(project => project.status === status).length} /></Card>)}
        </div>}
        {showProjects && <>
          {error && <Alert className="load-error" type="error" showIcon
            message={t('Could not load projects', '无法加载项目')}
            action={<Button onClick={() => void refresh()}>{t('Retry', '重试')}</Button>} />}
          <Card title={page === 'Dashboard' ? t('Recent projects', '最近更新的项目') : undefined} className="table-card">
            <Table rowKey="id" loading={loading} dataSource={page === 'Dashboard' ? projects.slice(0, 5) : projects}
              scroll={{ x: 700 }} pagination={page === 'Projects' ? { pageSize: 10 } : false}
              locale={{ emptyText: error ? t('Project data unavailable', '项目数据不可用') : t('No projects yet', '暂无项目') }}
              columns={[
                { title: t('Project', '项目'), render: (_, project) => <div className="project-cell">
                  <strong>{project.name}</strong><Typography.Text type="secondary" ellipsis>{project.description}</Typography.Text>
                </div> },
                { title: t('Status', '状态'), render: (_, project) => <Tag color={statusColor[project.status]}>{statusLabel(project.status)}</Tag> },
                { title: t('Version', '版本'), dataIndex: 'version' },
                { title: t('Updated', '更新时间'), render: (_, project) => new Date(project.updated_at).toLocaleString(chinese ? 'zh-CN' : 'en') },
                { title: t('Actions', '操作'), render: (_, project) => <Space>
                  <Button type="link" onClick={() => openEditor(project)}>{t('Edit', '编辑')}</Button>
                  <Button type="link" icon={<HistoryOutlined />} onClick={() => setHistory(project)}>{t('History', '历史')}</Button>
                  <Popconfirm title={t('Delete this project?', '删除此项目？')} onConfirm={() => remove(project)}>
                    <Button type="link" danger>{t('Delete', '删除')}</Button>
                  </Popconfirm>
                </Space> },
              ]} />
          </Card>
        </>}
        {page === 'Settings' && <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Card title={t('Interface language', '界面语言')}>{language}</Card>
          <LLMSettings chinese={chinese} />
          <ModelPricing t={t} />
          <BudgetEditor path="/budget/default" t={t} />
        </Space>}
        {current && (current[3] === 'selection' || current[3] === 'design' || current[3] === 'code' || current[3] === 'tests'
          ? <Development key={page} projects={projects} stage={current[3]} t={t} />
          : <Requirements key={page} projects={projects} chinese={chinese} initialTab={current[3]} />)}
      </Layout.Content>
    </Layout>
    <Modal forceRender open={editor !== null} title={editor === 'new' ? t('New project', '新建项目') : t('Edit project', '编辑项目')}
      onCancel={() => { if (!saving) setEditor(null) }} onOk={() => form.submit()} confirmLoading={saving} okText={t('Save', '保存')}>
      <Form form={form} layout="vertical" onFinish={save} disabled={saving}>
        <Form.Item name="name" label={t('Project name', '项目名称')}
          rules={[{ required: true, whitespace: true, message: t('Enter a project name', '请输入项目名称') }]}>
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="description" label={t('Description', '描述')}><Input.TextArea rows={4} maxLength={10000} /></Form.Item>
        {editor === 'new' && <Form.Item name="ai_budget" label={t('AI project budget (USD)', '项目 AI 预算（美元）')}>
          <InputNumber min={0} placeholder={t('Use default budget', '使用默认预算')} />
        </Form.Item>}
        <Form.Item name="status" label={t('Status', '状态')}>
          <Select options={statuses.map(value => ({ value, label: statusLabel(value) }))} />
        </Form.Item>
      </Form>
    </Modal>
    <Drawer title={t('Revision history', '版本历史')} open={history !== null} onClose={() => setHistory(null)} width="min(460px, 100vw)">
      {historyError && <Alert type="error" message={t('Could not load revisions', '无法加载历史版本')} />}
      {historyLoading && <p>{t('Loading revisions…', '正在加载历史版本…')}</p>}
      {revisions.map(revision => <Card size="small" key={revision.version} className="revision"
        title={`v${revision.version} · ${{ CREATE: t('Created', '创建'), UPDATE: t('Updated', '更新'), DELETE: t('Deleted', '删除') }[revision.operation]}`}>
        <strong>{revision.snapshot.name}</strong><p>{revision.snapshot.description}</p>
        <Tag color={statusColor[revision.snapshot.status]}>{statusLabel(revision.snapshot.status)}</Tag>
        <Typography.Text type="secondary">{new Date(revision.snapshot.updated_at).toLocaleString(chinese ? 'zh-CN' : 'en')}</Typography.Text>
      </Card>)}
    </Drawer>
  </Layout>
}

function Root() {
  const [chinese, setChinese] = useState(() => localStorage.getItem('copilot-language') === 'zh')
  function changeLanguage(value: boolean) {
    localStorage.setItem('copilot-language', value ? 'zh' : 'en')
    setChinese(value)
  }
  useEffect(() => { document.documentElement.lang = chinese ? 'zh-CN' : 'en' }, [chinese])
  return <ConfigProvider locale={chinese ? zhCN : enUS} theme={{
    token: { colorPrimary: '#126d65', borderRadius: 8, fontSize: 14 },
    components: { Layout: { siderBg: '#12293a', bodyBg: '#f2f6f8' }, Menu: {
      darkItemBg: '#12293a', darkItemSelectedBg: '#18534f', darkItemColor: '#c5d5df',
    } },
  }}><AntApp><Workbench chinese={chinese} setChinese={changeLanguage} /></AntApp></ConfigProvider>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><Root /></React.StrictMode>)
