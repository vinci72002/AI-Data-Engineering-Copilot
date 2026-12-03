export const statuses = ['DRAFT', 'ACTIVE', 'ARCHIVED'] as const
export type Status = typeof statuses[number]
export type ProjectInput = { ai_budget?: number; name: string; description: string; status: Status }
export type Project = ProjectInput & {
  id: string; version: number; created_at: string; updated_at: string; deleted_at: string | null
}
export type Revision = { version: number; operation: 'CREATE' | 'UPDATE' | 'DELETE'; snapshot: Project }

export async function api<T>(path = '', options?: RequestInit): Promise<T> {
  const response = await fetch('/api/projects' + path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options?.headers },
  })
  if (!response.ok) throw new Error(String(response.status))
  return response.status === 204 ? undefined as T : await response.json() as T
}
