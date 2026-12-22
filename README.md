# Job hunt platform

A free tool, running only on this Mac, that finds jobs every day, applies to the ones that fit, and tracks replies from Gmail.

**UI:** http://localhost:8765. It runs in the background, starts at login, and restarts if it crashes.

## What happens each day

From 11:00 (Europe/Bucharest, the Mac's clock), launchd checks every 30 minutes, and also at login. The first check after 11:00 starts the day's run:

1. **Finder** (`app/finder.py`, plain Python, no AI) reads jobs posted in the last 24 hours from:
   - **Company boards** in `companies.json`: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Teamtailor and Personio,
     plus Workable's own search. `app/discover.py` grows this list every run (up to 80 new names): from employer apply links, and by
     looking up every company the other boards show with a job open to Romania or the EU (table `companies_seen`) on each platform.
     Workday is not read: its job API answers scripts with a bot check, so Workday employers are covered through LinkedIn only.
   - **LinkedIn**: remote jobs in Romania, remote jobs anywhere in the EU, and any job in Timișoara.
   - **Romanian boards**: BestJobs, Hipo, and eJobs (RSS titles only; the apply run reads the posting in Chrome).
   - **Remote and startup boards**: Remotive, RemoteOK, Arbeitnow, Himalayas, Jobicy, We Work Remotely, Working Nomads,
     and Hacker News "Who is hiring?" (remote, open to Europe).

   It drops jobs with residency restrictions, offices in other cities, or another required language. Each remaining job gets
   a 0–100 fit score (stack overlap, seniority, location, competition), and the apply run works through them best first,
   at most 2 roles per company.

2. **Gmail sync** (headless Claude, Sonnet 5.5, `agent/gmail_sync.md`) reads job-application emails. It adds untracked applications and marks rejections, assessments, interviews and offers. It labels every job thread under **Job Hunt/…** and archives it. It never sends or deletes mail.
3. **Apply** (headless Claude in Chrome, Sonnet 5.5, `agent/apply.md`) applies to each queued job using `answers.md` and the CV in `cv/`. Anything that needs you (password, account, CAPTCHA, an unknown question) goes to **Needs you** in the UI with the reason.
   - Limits: 40 applications a day in total, and 15 of those through LinkedIn Easy Apply.
   - LinkedIn work stops at the first warning.

Between full runs, an **hourly Gmail sweep** (`agent/gmail_label.md`, 07:00–midnight) files any job email still in the inbox, using the right Job Hunt label, and archives it. It leaves verification links and one-time codes in the inbox, and notifies you about interviews, assessments and offers. Its log is `logs/gmail-sweep.log`.

If Chrome isn't open at run time, applying is skipped and retried at the next check, up to 3 tries a day. A macOS notification reports each run.

## Added 9 Dec (after the audit, see AUDIT.md)

- **Runs at 11:00 and 18:00 Romania time** (Settings → Run times; was 08:00 and 16:00 until 14 Dec). Each run: finder → Gmail → follow-ups → prep packs → apply. Monday mornings bring a weekly summary notification.
- **Messages to send**: drafts that you send yourself (nothing is sent automatically).
  - Intro notes to a hiring manager for jobs scoring 70+.
  - Follow-ups at day 7 and day 14.
  - A feedback request after a rejection that came after an interview.
  - Applications with no reply at day 21 become `no_reply`.
- **CV variants**: Backend, Full-stack and AI, in `cv/` and in the Claude Design project. They're used only after you tick the box in Settings.
- **Insights**: reply rate and "reached assessment/interview" rate by channel, source, CV, score and month.
- **Prep packs**: written automatically when an application reaches assessment or interview. Open them from Applications → "Prep pack".
- **Targeting**:
  - Easy Apply is capped at 5 a day and scores lower.
  - Company boards and roles that say Romania, EU or EMEA score higher.
  - `watchlist.json` lists Timișoara employers; they're searched every run and get +10.

## Things to keep in mind

- **Chrome:** keep it open, with the Claude extension connected and LinkedIn signed in.
- **CV:** the run uses the copy in `cv/`. When you update your CV, copy the new PDF there too.
- **Flagged questions:** when a job is flagged for a question, add the answer on the UI's **Answers** page, then press **Retry tomorrow** on that job.
- **Gmail filters:** `gmail_filters.xml` holds 8 filters that file job emails the moment they arrive. To install them, open Gmail → Settings → See all settings → Filters and Blocked Addresses → Import filters → choose the file → Open file → tick "Apply new filters to existing email" if you want → Create filters. After you change `app/gmail_filters.py`, run it again to rebuild the file. To replace filters you already imported, delete the old ones in Gmail first.
- **Pausing:** Settings → "Pause daily runs".

## Commands

```sh
python3 app/daily.py --force                 # full run now (the UI's "Run now" does the same)
python3 app/daily.py --force --only finder   # one step: finder | gmail | apply
python3 app/daily.py --sweep                 # Gmail label + archive pass now
python3 app/gmail_filters.py                 # rebuild gmail_filters.xml
python3 app/cv_build.py                      # rebuild the 3 CV variants (PDFs + Claude Design pages)
python3 app/followups.py --dry-run           # which follow-up drafts would be made today
python3 app/daily.py --force --only prep     # write prep packs for assessments and interviews
python3 app/finder.py --hours 72             # look further back
python3 app/discover.py --limit 400 --names names.txt   # look up more company boards now (names.txt optional)
python3 app/jobsctl.py queue                 # what the next run will apply to
python3 app/jobsctl.py --help                # every command the agent uses
cd ui && npm run dev                         # UI with hot reload on :5173 (uses the API on :8765)
cd ui && npm run build                       # rebuild what :8765 serves
```

## Files

| Path | What |
|---|---|
| `jobs.db` | Everything: jobs, applications, run history, settings (SQLite) |
| `app/` | finder, daily runner, `jobsctl` command line, FastAPI server |
| `agent/` | Instructions for the two Claude runs |
| `ui/` | React front-end |
| `logs/` | One log per run, plus server and launchd logs |
| `launchd/` | The two background services, installed in `~/Library/LaunchAgents` |
| `answers.md` | Approved answers. The apply run follows them exactly |
| `applications.csv`, `to_apply.csv`, `grad_schemes.csv` | Old tracker files, already imported into `jobs.db`. No longer updated |

## Stopping it

```sh
launchctl bootout gui/$(id -u)/com.andrei.jobhunt.daily
launchctl bootout gui/$(id -u)/com.andrei.jobhunt.server
```
