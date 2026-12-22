export type Application = {
  id: number; job_id: number | null; date: string; company: string; role: string; link: string; source: string
  cv_used: string; status: string; follow_up_date: string; notes: string; gmail_thread: string; applied_by: string
  max_stage: string; score: number | null; has_prep?: boolean
}
export type Outreach = {
  id: number; app_id: number | null; job_id: number | null; company: string; role: string; kind: string; person: string
  person_title: string; profile_url: string; channel: string; message: string; status: string; due_date: string; why: string
  app_status?: string; applied_on?: string; gmail_thread?: string; score?: number | null
}
export type Stat = { n: number; replied: number; progressed: number; rejected: number; waiting: number; reply_rate: number; progress_rate: number }
export type Insights = {
  total: Stat; tables: Record<string, (Stat & { key: string })[]>; outreach: { kind: string; status: string; n: number }[]
  progressed: { id: number; company: string; role: string; status: string; max_stage: string; date: string; source: string }[]
}
export type CvInfo = { enabled: boolean; files: { name: string; use: string; exists: boolean }[]; sent: Record<string, number> }
export type Job = {
  id: number; source: string; company: string; role: string; location: string; link: string; apply_link: string | null
  posted: string; salary: string; years: number | null; stack: string; form: string; state: string; reason: string
  attempts: number; score: number | null; applicants: number | null; found_at: string; updated_at: string; body?: string
}
export type Run = { id: number; started_at: string; finished_at: string | null; status: string; summary: string }
export type Event = { id: number; ts: string; kind: string; message: string; company?: string; role?: string; link?: string; job_id?: number }
export type Summary = {
  by_status: Record<string, number>; by_state: Record<string, number>; last_run: Run | null; total: number
  per_day: { date: string; n: number }[]; by_source: { source: string; n: number; progressed: number; rejected: number }[]
  events: Event[]; follow_ups_due: Application[]; outreach_todo: number; progressed_ever: number
}
export type Settings = {
  run_times: string; outreach_daily_cap: string; cv_variants: string; linkedin_daily_cap: string; daily_apply_cap: string; lookback_hours: string; apply_model: string
  paused: string; gmail_synced_until: string; sources: Record<string, boolean>
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!r.ok) throw new Error(`${method} ${url}: ${r.status}`)
  const type = r.headers.get('content-type') || ''
  return (type.includes('json') ? r.json() : r.text()) as Promise<T>
}

export const api = {
  summary: () => req<Summary>('GET', '/api/summary'),
  applications: (status = '', q = '') =>
    req<Application[]>('GET', `/api/applications?status=${encodeURIComponent(status)}&q=${encodeURIComponent(q)}`),
  updateApplication: (id: number, patch: Partial<Application>) => req('PATCH', `/api/applications/${id}`, patch),
  addApplication: (a: { company: string; role: string; link: string; status: string; notes: string }) =>
    req('POST', '/api/applications', a),
  jobs: (state: string, q = '') => req<Job[]>('GET', `/api/jobs?state=${state}&q=${encodeURIComponent(q)}`),
  job: (id: number) => req<Job>('GET', `/api/jobs/${id}`),
  jobAction: (id: number, action: 'apply_anyway' | 'i_applied' | 'dismiss', note = '') =>
    req('POST', `/api/jobs/${id}/action`, { action, note }),
  answer: (id: number, question: string, answer: string) => req('POST', `/api/jobs/${id}/answer`, { question, answer }),
  runs: () => req<Run[]>('GET', '/api/runs'),
  runLog: (id: number) => req<string>('GET', `/api/runs/${id}/log`),
  runNow: () => req('POST', '/api/run-now'),
  answers: () => req<string>('GET', '/api/answers'),
  saveAnswers: (text: string) => req('PUT', '/api/answers', { text }),
  settings: () => req<Settings>('GET', '/api/settings'),
  saveSettings: (s: Partial<Settings>) => req<Settings>('PUT', '/api/settings', s),
  insights: () => req<Insights>('GET', '/api/insights'),
  outreach: (status = 'todo') => req<Outreach[]>('GET', `/api/outreach?status=${status}`),
  updateOutreach: (id: number, patch: Partial<Outreach>) => req('PATCH', `/api/outreach/${id}`, patch),
  prep: (appId: number) => req<string>('GET', `/api/prep/${appId}`),
  cv: () => req<CvInfo>('GET', '/api/cv'),
}

export const STATUSES = ['submitted', 'no_reply', 'assessment', 'interview', 'offer', 'rejected', 'closed', 'withdrawn']
