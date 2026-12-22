import { useCallback, useEffect, useState } from 'react'
import { api, STATUSES, type Application, type CvInfo, type Insights, type Job, type Outreach, type Run, type Settings, type Summary } from './api'

const PAGES = ['today', 'needs-you', 'messages', 'applications', 'insights', 'jobs', 'runs', 'answers', 'settings'] as const
type Page = (typeof PAGES)[number]
const LABEL: Record<Page, string> = {
  today: 'Today', 'needs-you': 'Needs you', messages: 'Messages to send', applications: 'Applications', insights: 'Insights',
  jobs: 'Found jobs', runs: 'Runs', answers: 'Answers', settings: 'Settings',
}

function usePage(): [Page, (p: Page) => void] {
  const read = () => (PAGES.find(p => `#${p}` === location.hash) ?? 'today') as Page
  const [page, setPage] = useState<Page>(read)
  useEffect(() => {
    const on = () => setPage(read())
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])
  return [page, p => { location.hash = p }]
}

const gmailUrl = (t: string) => `https://mail.google.com/mail/u/0/#all/${t}`
const fmt = (s: string | null | undefined) => (s ? s.replace('T', ' ').slice(0, 16) : '')

export default function App() {
  const [page, go] = usePage()
  const [summary, setSummary] = useState<Summary | null>(null)
  const refresh = useCallback(() => { api.summary().then(setSummary).catch(() => setSummary(null)) }, [])
  useEffect(() => { refresh(); const t = setInterval(refresh, 30000); return () => clearInterval(t) }, [refresh])
  const needs = summary?.by_state.needs_you ?? 0

  return (
    <div className="shell">
      <nav>
        <div className="brand">Job hunt</div>
        {PAGES.map(p => (
          <a key={p} href={`#${p}`} className={page === p ? 'on' : ''}>
            {LABEL[p]}
            {p === 'needs-you' && needs > 0 && <span className="badge">{needs}</span>}
            {p === 'messages' && (summary?.outreach_todo ?? 0) > 0 && <span className="badge">{summary?.outreach_todo}</span>}
          </a>
        ))}
      </nav>
      <main>
        {page === 'today' && <Today s={summary} onChange={refresh} go={go} />}
        {page === 'needs-you' && <NeedsYou onChange={refresh} />}
        {page === 'messages' && <Messages onChange={refresh} />}
        {page === 'applications' && <Applications counts={summary?.by_status ?? {}} onChange={refresh} />}
        {page === 'insights' && <InsightsPage />}
        {page === 'jobs' && <Jobs onChange={refresh} />}
        {page === 'runs' && <Runs />}
        {page === 'answers' && <Answers />}
        {page === 'settings' && <SettingsPage />}
      </main>
    </div>
  )
}

function Today({ s, onChange, go }: { s: Summary | null; onChange: () => void; go: (p: Page) => void }) {
  const [starting, setStarting] = useState(false)
  if (!s) return <p className="muted">Loading… (is the server running?)</p>
  const progressed = (s.by_status.assessment ?? 0) + (s.by_status.interview ?? 0) + (s.by_status.offer ?? 0)
  void progressed
  const today = new Date().toISOString().slice(0, 10)
  const sentToday = s.per_day.find(d => d.date === today)?.n ?? 0
  const max = Math.max(1, ...s.per_day.map(d => d.n))
  const run = s.last_run
  return (
    <>
      <h1>Today</h1>
      <div className="tiles">
        <Tile n={sentToday} label="sent today" />
        <Tile n={s.by_state.needs_you ?? 0} label="need you" warn onClick={() => go('needs-you')} />
        <Tile n={s.by_state.fit ?? 0} label="queued for next run" onClick={() => go('jobs')} />
        <Tile n={s.outreach_todo} label="messages to send" warn onClick={() => go('messages')} />
        <Tile n={s.progressed_ever} label="reached assessment or interview" good onClick={() => go('insights')} />
        <Tile n={s.total} label="applications in total" onClick={() => go('applications')} />
      </div>

      <section className="card">
        <div className="row between">
          <div>
            <h2>Last run</h2>
            {run ? (
              <p>
                <span className={`pill ${run.status}`}>{run.status}</span> {fmt(run.started_at)}
                {run.finished_at && ` → ${fmt(run.finished_at).slice(11)}`}
                <br /><span className="muted">{run.summary}</span>
              </p>
            ) : <p className="muted">No run yet.</p>}
          </div>
          <button disabled={starting || run?.status === 'running'} onClick={async () => {
            setStarting(true); await api.runNow(); setTimeout(() => { setStarting(false); onChange() }, 2000)
          }}>{run?.status === 'running' ? 'Running…' : starting ? 'Starting…' : 'Run now'}</button>
        </div>
      </section>

      {s.follow_ups_due.length > 0 && (
        <section className="card">
          <h2>Follow-ups due</h2>
          <ul className="plain">
            {s.follow_ups_due.map(a => (
              <li key={a.id}><b>{a.company}</b> · {a.role} <span className="muted">(due {a.follow_up_date}, {a.status})</span></li>
            ))}
          </ul>
        </section>
      )}

      <div className="two">
        <section className="card">
          <h2>Applications per day (last 14 days)</h2>
          <div className="bars">
            {s.per_day.map(d => (
              <div key={d.date} className="bar" title={`${d.date}: ${d.n}`}>
                <span className="num">{d.n}</span>
                <div style={{ height: `${(d.n / max) * 100}%` }} />
                <span className="day">{d.date.slice(8)}</span>
              </div>
            ))}
          </div>
        </section>
        <section className="card">
          <h2>By source</h2>
          <table>
            <thead><tr><th>Source</th><th className="r">Sent</th><th className="r">Progressed</th><th className="r">Rejected</th></tr></thead>
            <tbody>
              {s.by_source.map(r => (
                <tr key={r.source}><td>{r.source}</td><td className="r">{r.n}</td><td className="r">{r.progressed}</td><td className="r">{r.rejected}</td></tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <section className="card">
        <h2>Activity today</h2>
        {s.events.length === 0 ? <p className="muted">Nothing yet today.</p> : (
          <ul className="feed">
            {s.events.map(e => (
              <li key={e.id}>
                <span className="time">{e.ts.slice(11, 16)}</span>
                <span className={`kind k-${e.kind}`}>{e.kind}</span>
                {e.company && <b>{e.company} </b>}{e.role && <span>{e.role} · </span>}
                <span className="muted">{e.message}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  )
}

function Tile({ n, label, warn, good, onClick }: { n: number; label: string; warn?: boolean; good?: boolean; onClick?: () => void }) {
  return (
    <button className={`tile ${warn && n > 0 ? 'warn' : ''} ${good && n > 0 ? 'good' : ''}`} onClick={onClick}>
      <span className="n">{n}</span><span className="l">{label}</span>
    </button>
  )
}

function NeedsYou({ onChange }: { onChange: () => void }) {
  const [jobs, setJobs] = useState<Job[]>([])
  const load = () => api.jobs('needs_you').then(setJobs)
  useEffect(() => { load() }, [])
  const act = async (j: Job, action: 'apply_anyway' | 'i_applied' | 'dismiss') => {
    const note = action === 'dismiss' ? prompt('Why dismiss? (optional)') ?? '' : ''
    await api.jobAction(j.id, action, note)
    load(); onChange()
  }
  return (
    <>
      <h1>Needs you <span className="muted small">{jobs.length}</span></h1>
      <p className="muted">These jobs need something only you can do, such as a password, an account, a CAPTCHA, or an answer missing from answers.md. Apply by hand, then press “I applied”. “Answer &amp; retry” saves your answer to answers.md (used for every future form) and puts the job back in the queue.</p>
      {jobs.length === 0 && <p className="card muted">Nothing waiting for you.</p>}
      {jobs.map(j => (
        <section key={j.id} className="card job">
          <div className="row between">
            <div>
              <h3><Score n={j.score} /> {j.company} · {j.role}</h3>
              <p className="muted">{j.location} · {j.source} · found {j.found_at.slice(0, 10)}</p>
            </div>
            <a className="button" href={j.apply_link || j.link} target="_blank" rel="noreferrer">Open ↗</a>
          </div>
          <p className="reason">{j.reason}</p>
          <div className="row gap">
            <button className="primary" onClick={() => act(j, 'i_applied')}>I applied</button>
            <button onClick={async () => {
              const question = prompt('Which question needs an answer? (copy it from the reason above)', '')
              if (!question) return
              const answer = prompt(`Your answer to: ${question}`, '')
              if (!answer) return
              await api.answer(j.id, question, answer); load(); onChange()
            }}>Answer &amp; retry</button>
            <button onClick={() => act(j, 'apply_anyway')}>Retry tomorrow</button>
            <button className="ghost" onClick={() => act(j, 'dismiss')}>Dismiss</button>
          </div>
        </section>
      ))}
    </>
  )
}

function Applications({ counts, onChange }: { counts: Record<string, number>; onChange: () => void }) {
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [apps, setApps] = useState<Application[]>([])
  const [adding, setAdding] = useState(false)
  const [prep, setPrep] = useState<{ a: Application; text: string } | null>(null)
  const load = useCallback(() => { api.applications(status, q).then(setApps) }, [status, q])
  useEffect(() => { load() }, [load])
  const save = async (a: Application, patch: Partial<Application>) => {
    await api.updateApplication(a.id, patch); load(); onChange()
  }
  return (
    <>
      <div className="row between">
        <h1>Applications</h1>
        <button onClick={() => setAdding(!adding)}>{adding ? 'Cancel' : '+ Add manually'}</button>
      </div>
      {adding && <AddApplication done={() => { setAdding(false); load(); onChange() }} />}
      <div className="chips">
        <button className={status === '' ? 'on' : ''} onClick={() => setStatus('')}>All {Object.values(counts).reduce((a, b) => a + b, 0)}</button>
        {STATUSES.filter(s => counts[s]).map(s => (
          <button key={s} className={status === s ? 'on' : ''} onClick={() => setStatus(s)}>{s.replace('_', ' ')} {counts[s]}</button>
        ))}
        <input placeholder="Search company, role, notes" value={q} onChange={e => setQ(e.target.value)} />
      </div>
      <table className="apps">
        <thead><tr><th>Date</th><th>Company / role</th><th>Status</th><th>Follow up</th><th>Notes</th><th></th></tr></thead>
        <tbody>
          {apps.map(a => (
            <tr key={a.id}>
              <td className="nowrap">{a.date}</td>
              <td>
                <b>{a.company}</b><br />
                {a.link ? <a href={a.link} target="_blank" rel="noreferrer">{a.role}</a> : a.role}
                <div className="muted small">{[a.source, a.applied_by, a.cv_used?.replace('AndreiNeagoe-', '').replace('.pdf', '')].filter(Boolean).join(' · ')}</div>
                {a.max_stage && a.max_stage !== a.status && <span className="pill reached">reached {a.max_stage}</span>}
                {a.has_prep && <button className="ghost small-btn" onClick={() => api.prep(a.id).then(text => setPrep({ a, text }))}>Prep pack</button>}
              </td>
              <td>
                <select className={`st st-${a.status}`} value={a.status} onChange={e => save(a, { status: e.target.value })}>
                  {STATUSES.map(s => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
                </select>
              </td>
              <td><input type="date" value={a.follow_up_date || ''} onChange={e => save(a, { follow_up_date: e.target.value })} /></td>
              <td className="notes">
                <textarea defaultValue={a.notes} rows={2} onBlur={e => e.target.value !== a.notes && save(a, { notes: e.target.value })} />
              </td>
              <td>{a.gmail_thread && <a href={gmailUrl(a.gmail_thread)} target="_blank" rel="noreferrer" title="Open in Gmail">✉</a>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {prep && (
        <div className="modal" onClick={() => setPrep(null)}>
          <div className="card" onClick={e => e.stopPropagation()}>
            <div className="row between"><h3>Prep: {prep.a.company}</h3><button className="ghost" onClick={() => setPrep(null)}>Close</button></div>
            <div className="md">{md(prep.text)}</div>
          </div>
        </div>
      )}
    </>
  )
}

/** Tiny Markdown renderer for prep packs: headings, lists, bold, links, code blocks, paragraphs. */
function md(text: string) {
  const inline = (t: string) => t.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\)|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith('**')) return <b key={i}>{part.slice(2, -2)}</b>
    if (part.startsWith('`')) return <code key={i}>{part.slice(1, -1)}</code>
    const m = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/)
    if (m) return <a key={i} href={m[2]} target="_blank" rel="noreferrer">{m[1]}</a>
    return part
  })
  const out: React.ReactNode[] = []
  let list: string[] = [], ordered = false, code: string[] | null = null
  const flush = () => {
    if (!list.length) return
    const items = list.map((l, i) => <li key={i}>{inline(l)}</li>)
    out.push(ordered ? <ol key={out.length}>{items}</ol> : <ul key={out.length}>{items}</ul>)
    list = []
  }
  for (const line of text.split('\n')) {
    if (line.startsWith('```')) {
      if (code) { out.push(<pre key={out.length}>{code.join('\n')}</pre>); code = null } else { flush(); code = [] }
      continue
    }
    if (code) { code.push(line); continue }
    const h = line.match(/^(#{1,3})\s+(.*)/)
    const li = line.match(/^\s*[-*]\s+(.*)/)
    const ol = line.match(/^\s*\d+[.)]\s+(.*)/)
    if (h) { flush(); out.push(h[1].length === 1 ? <h2 key={out.length}>{inline(h[2])}</h2> : <h3 key={out.length}>{inline(h[2])}</h3>) }
    else if (li || ol) { if (list.length && ordered !== !!ol) flush(); ordered = !!ol; list.push((li ?? ol)![1]) }
    else if (line.trim()) { flush(); out.push(<p key={out.length}>{inline(line)}</p>) }
    else flush()
  }
  flush()
  return out
}

const KIND_LABEL: Record<string, string> = {
  intro: 'Intro (after applying)', follow_up_1: 'Follow-up, day 7', follow_up_2: 'Follow-up, day 14', feedback: 'Ask for feedback',
}

function Messages({ onChange }: { onChange: () => void }) {
  const [tab, setTab] = useState('todo')
  const [items, setItems] = useState<Outreach[]>([])
  const [copied, setCopied] = useState<number | null>(null)
  const load = useCallback(() => { api.outreach(tab).then(setItems) }, [tab])
  useEffect(() => { load() }, [load])
  const mark = async (o: Outreach, status: string) => { await api.updateOutreach(o.id, { status }); load(); onChange() }
  return (
    <>
      <h1>Messages to send <span className="muted small">{tab === 'todo' ? items.length : ''}</span></h1>
      <p className="muted">Drafts for you to send yourself. Nothing here is ever sent automatically. A short message to the hiring manager or a recruiter is the best way past the CV screen. Edit the text if you like, copy it, open the profile, send it, then press <b>Sent</b>. When they answer, press <b>Replied</b>, so Insights can show what works. LinkedIn notes are limited to 300 characters; on a free account, send a connection request first if a note isn't allowed.</p>
      <div className="chips">
        {[['todo', 'To send'], ['sent', 'Sent'], ['replied', 'Replied'], ['skipped', 'Skipped']].map(([k, l]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {items.length === 0 && <p className="card muted">Nothing here.</p>}
      {items.map(o => (
        <section key={o.id} className="card job">
          <div className="row between">
            <div>
              <h3>{o.person || 'A recruiter'} <span className="muted">· {o.person_title}</span></h3>
              <p className="muted">{KIND_LABEL[o.kind] ?? o.kind} · <b>{o.company}</b> · {o.role}{o.applied_on ? ` · applied ${o.applied_on}` : ''}{o.app_status ? ` · ${o.app_status}` : ''}</p>
            </div>
            <div className="row gap">
              {o.profile_url && <a className="button" href={o.profile_url} target="_blank" rel="noreferrer">{o.person ? 'Open profile ↗' : 'Find recruiter ↗'}</a>}
              {o.gmail_thread && <a className="button" href={gmailUrl(o.gmail_thread)} target="_blank" rel="noreferrer">Gmail ↗</a>}
            </div>
          </div>
          {o.why && <p className="muted small">{o.why}</p>}
          <textarea className="message" defaultValue={o.message} rows={4}
            onBlur={e => e.target.value !== o.message && api.updateOutreach(o.id, { message: e.target.value }).then(load)} />
          <div className="row gap">
            <span className={`muted small ${o.message.length > 300 ? 'over' : ''}`}>{o.message.length} characters</span>
            <button onClick={async () => { await navigator.clipboard.writeText(o.message); setCopied(o.id); setTimeout(() => setCopied(null), 1500) }}>{copied === o.id ? 'Copied' : 'Copy'}</button>
            {o.status !== 'sent' && <button className="primary" onClick={() => mark(o, 'sent')}>Sent</button>}
            {o.status !== 'replied' && <button onClick={() => mark(o, 'replied')}>Replied</button>}
            {o.status === 'todo' && <button className="ghost" onClick={() => mark(o, 'skipped')}>Skip</button>}
            {o.status !== 'todo' && <button className="ghost" onClick={() => mark(o, 'todo')}>Back to “to send”</button>}
          </div>
        </section>
      ))}
    </>
  )
}

function InsightsPage() {
  const [d, setD] = useState<Insights | null>(null)
  useEffect(() => { api.insights().then(setD) }, [])
  if (!d) return <p className="muted">Loading…</p>
  const t = d.total
  const sent = d.outreach.filter(o => o.status === 'sent' || o.status === 'replied').reduce((a, o) => a + o.n, 0)
  const replied = d.outreach.filter(o => o.status === 'replied').reduce((a, o) => a + o.n, 0)
  return (
    <>
      <h1>Insights</h1>
      <div className="tiles">
        <Tile n={t.n} label="applications" />
        <Tile n={t.replied} label={`got any reply (${t.reply_rate}%)`} />
        <Tile n={t.progressed} label={`reached assessment or interview (${t.progress_rate}%)`} good />
        <Tile n={t.waiting} label="still waiting" />
        <Tile n={sent} label={`messages sent${sent ? `, ${replied} replied` : ''}`} />
      </div>
      <p className="muted">“Reply” means any answer, rejections included. “Reached” counts every application that got to an assessment or interview, even if it was rejected later. Cold applications average about 3% interviews; referrals about 40% (Ashby data). Compare the rows below to see where your time pays off.</p>
      <div className="two">
        {Object.entries(d.tables).map(([name, rowsT]) => (
          <section key={name} className="card">
            <h2>By {name.toLowerCase()}</h2>
            <table>
              <thead><tr><th>{name}</th><th className="r">Sent</th><th className="r">Reply %</th><th className="r">Reached %</th><th className="r">Waiting</th></tr></thead>
              <tbody>
                {rowsT.map(r => (
                  <tr key={r.key}>
                    <td>{r.key}</td><td className="r">{r.n}</td>
                    <td className="r"><Rate v={r.reply_rate} n={r.n} /></td>
                    <td className="r"><Rate v={r.progress_rate} n={r.n} good /></td>
                    <td className="r">{r.waiting}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      </div>
      <section className="card">
        <h2>Applications that reached a human stage</h2>
        <ul className="plain">
          {d.progressed.map(p => <li key={p.id}><b>{p.company}</b> · {p.role} <span className="muted">— reached {p.max_stage}, now {p.status} · {p.date} · {p.source}</span></li>)}
        </ul>
      </section>
    </>
  )
}

function Rate({ v, n, good }: { v: number; n: number; good?: boolean }) {
  if (n < 5) return <span className="muted" title="too few to judge">{v}%</span>
  return <span className={good && v > 0 ? 'rate good' : v === 0 ? 'rate zero' : 'rate'}>{v}%</span>
}

function AddApplication({ done }: { done: () => void }) {
  const [f, setF] = useState({ company: '', role: '', link: '', status: 'submitted', notes: '' })
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  return (
    <form className="card add" onSubmit={async e => { e.preventDefault(); await api.addApplication(f); done() }}>
      <input required placeholder="Company" value={f.company} onChange={set('company')} />
      <input required placeholder="Role" value={f.role} onChange={set('role')} />
      <input placeholder="Link" value={f.link} onChange={set('link')} />
      <select value={f.status} onChange={set('status')}>{STATUSES.map(s => <option key={s}>{s}</option>)}</select>
      <input placeholder="Notes" value={f.notes} onChange={set('notes')} />
      <button className="primary">Save</button>
    </form>
  )
}

const JOB_TABS = [
  { state: 'fit', label: 'Queued' }, { state: 'skipped', label: 'Skipped' }, { state: 'applied', label: 'Applied' },
  { state: 'failed,applying', label: 'Failed' },
]

function Jobs({ onChange }: { onChange: () => void }) {
  const [state, setState] = useState('fit')
  const [q, setQ] = useState('')
  const [jobs, setJobs] = useState<Job[]>([])
  const [open, setOpen] = useState<Job | null>(null)
  const load = useCallback(() => { api.jobs(state, q).then(setJobs) }, [state, q])
  useEffect(() => { load() }, [load])
  return (
    <>
      <h1>Found jobs</h1>
      <div className="chips">
        {JOB_TABS.map(t => <button key={t.state} className={state === t.state ? 'on' : ''} onClick={() => setState(t.state)}>{t.label}</button>)}
        <input placeholder="Search" value={q} onChange={e => setQ(e.target.value)} />
      </div>
      <table>
        <thead><tr><th>Fit</th><th>Posted</th><th>Company / role</th><th>Where</th><th>Stack</th><th>Reason</th><th></th></tr></thead>
        <tbody>
          {jobs.map(j => (
            <tr key={j.id}>
              <td><Score n={j.score} /></td>
              <td className="nowrap">{j.posted}</td>
              <td><b>{j.company}</b><br /><a href={j.link} target="_blank" rel="noreferrer">{j.role}</a>
                <div className="muted small">{j.source}{j.years ? ` · asks ${j.years} yrs` : ''}{j.applicants != null ? ` · ${j.applicants} applicants` : ''}{j.salary ? ` · ${j.salary}` : ''}</div></td>
              <td className="small">{j.location}</td>
              <td className="small">{j.stack}</td>
              <td className="small">{j.reason}</td>
              <td className="nowrap">
                <button className="ghost" onClick={() => api.job(j.id).then(setOpen)}>Read</button>
                {(j.state === 'skipped' || j.state.startsWith('fail')) && (
                  <button onClick={async () => { await api.jobAction(j.id, 'apply_anyway'); load(); onChange() }}>Apply anyway</button>
                )}
                {j.state === 'fit' && (
                  <button className="ghost" onClick={async () => { await api.jobAction(j.id, 'dismiss'); load(); onChange() }}>Drop</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {jobs.length === 0 && <p className="muted">None.</p>}
      {open && (
        <div className="modal" onClick={() => setOpen(null)}>
          <div className="card" onClick={e => e.stopPropagation()}>
            <div className="row between"><h3>{open.company} · {open.role}</h3><button className="ghost" onClick={() => setOpen(null)}>Close</button></div>
            <p className="muted">{open.location} · {open.posted} · <a href={open.link} target="_blank" rel="noreferrer">open posting ↗</a></p>
            <div className="body">{open.body || 'No description stored.'}</div>
          </div>
        </div>
      )}
    </>
  )
}

function Score({ n }: { n: number | null }) {
  if (n == null || n === 0) return <span className="score">–</span>
  return <span className={`score ${n >= 60 ? 'hi' : n >= 40 ? 'mid' : 'lo'}`} title="Fit score: stack overlap, seniority, location, competition">{n}</span>
}

function Runs() {
  const [runs, setRuns] = useState<Run[]>([])
  const [log, setLog] = useState<{ id: number; text: string } | null>(null)
  useEffect(() => { api.runs().then(setRuns) }, [])
  return (
    <>
      <h1>Runs</h1>
      <table>
        <thead><tr><th>Started</th><th>Status</th><th>Summary</th><th></th></tr></thead>
        <tbody>
          {runs.map(r => (
            <tr key={r.id}>
              <td className="nowrap">{fmt(r.started_at)}</td>
              <td><span className={`pill ${r.status}`}>{r.status}</span></td>
              <td className="small">{r.summary}</td>
              <td><button className="ghost" onClick={() => api.runLog(r.id).then(text => setLog({ id: r.id, text })).catch(() => setLog({ id: r.id, text: 'No log.' }))}>Log</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {log && <section className="card"><div className="row between"><h2>Run {log.id} log</h2><button className="ghost" onClick={() => setLog(null)}>Close</button></div><pre>{log.text}</pre></section>}
    </>
  )
}

function Answers() {
  const [text, setText] = useState<string | null>(null)
  const [saved, setSaved] = useState('')
  useEffect(() => { api.answers().then(setText) }, [])
  if (text === null) return <p className="muted">Loading…</p>
  return (
    <>
      <div className="row between">
        <h1>Answers</h1>
        <div className="row gap"><span className="muted">{saved}</span>
          <button className="primary" onClick={async () => { await api.saveAnswers(text); setSaved('Saved ' + new Date().toLocaleTimeString()) }}>Save</button></div>
      </div>
      <p className="muted">The applying run reads this file before every run. Add answers here for questions that got jobs flagged.</p>
      <textarea className="answers" value={text} onChange={e => { setText(e.target.value); setSaved('Unsaved changes') }} />
    </>
  )
}

function SettingsPage() {
  const [s, setS] = useState<Settings | null>(null)
  const [saved, setSaved] = useState('')
  const [cv, setCv] = useState<CvInfo | null>(null)
  useEffect(() => { api.settings().then(setS); api.cv().then(setCv) }, [])
  if (!s) return <p className="muted">Loading…</p>
  const field = (k: keyof Settings, label: string, type = 'text') => (
    <label>{label}<input type={type} value={s[k] as string} onChange={e => setS({ ...s, [k]: e.target.value })} /></label>
  )
  return (
    <>
      <h1>Settings</h1>
      <section className="card settings">
        {field('run_times', 'Run times (comma-separated, e.g. 08:00,16:00)')}
        {field('outreach_daily_cap', 'Max new outreach drafts per day', 'number')}
        {field('daily_apply_cap', 'Max applications per day', 'number')}
        {field('linkedin_daily_cap', 'Max LinkedIn Easy Apply per day', 'number')}
        {field('lookback_hours', 'Look back (hours)', 'number')}
        {field('apply_model', 'Model for the runs')}
        <label className="check"><input type="checkbox" checked={s.paused === '1'} onChange={e => setS({ ...s, paused: e.target.checked ? '1' : '0' })} /> Pause daily runs</label>
        <h2>Sources</h2>
        <div className="sources">
          {Object.entries(s.sources).map(([k, v]) => (
            <label key={k} className="check"><input type="checkbox" checked={v} onChange={e => setS({ ...s, sources: { ...s.sources, [k]: e.target.checked } })} /> {k.replace('_', ' ')}</label>
          ))}
        </div>
        <h2>CV variants</h2>
        <p className="muted small">Three versions of your Claude Design CV, made from the same facts and re-ordered for back-end, full-stack and AI roles. They're also pages in your Claude Design project “CV Resume Creation”. If you edit one there, export it as a PDF and save it over the file with the same name in ~/jobhunt/cv. Until you approve them, every application uses the original EU CV.</p>
        <ul className="plain">
          {cv?.files.map(f => (
            <li key={f.name}><a href={`/api/cv/${f.name}`} target="_blank" rel="noreferrer">{f.name}</a> <span className="muted">— {f.use}{cv.sent[f.name] ? ` · sent ${cv.sent[f.name]}×` : ''}{f.exists ? '' : ' · file missing'}</span></li>
          ))}
        </ul>
        <label className="check"><input type="checkbox" checked={s.cv_variants === '1'} onChange={e => setS({ ...s, cv_variants: e.target.checked ? '1' : '0' })} /> I've checked them: let the platform pick the best variant for each job</label>
        <p className="muted small">Gmail synced up to {s.gmail_synced_until || 'never'}.</p>
        <div className="row gap">
          <button className="primary" onClick={async () => { setS(await api.saveSettings(s)); setSaved('Saved') }}>Save</button>
          <span className="muted">{saved}</span>
        </div>
      </section>
    </>
  )
}
