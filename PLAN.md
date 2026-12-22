# Job application platform: plan (9 Dec 2026)

## Decisions (Andrei, 9 Dec 2026)

- Fully automatic: applies to every job that passes the filters. Andrei only handles flagged jobs.
- LinkedIn Easy Apply: automatic, capped at about 15 a day, slow pace, stops at any warning or CAPTCHA.
- Runs daily at 08:00 Romania time.
- The Mac is not reliably on at 08:00, so a missed run catches up as soon as Andrei logs in (launchd `RunAtLoad` plus a last-run check).
- On forms, remote working experience is answered yes.

## What it does

Every day at a set time, on your Mac:

1. **Find** jobs posted in the last 24 hours, from many sites, not only LinkedIn.
2. **Filter** them against your rules: remote, or Timișoara only; 3 years or less; Python, React, TypeScript or AWS.
3. **Apply** to every job that fits, using your CV and `answers.md`.
4. **Flag** anything it can't finish (password, account, CAPTCHA, email code, an essay, a question not in `answers.md`), with the link and the reason, so you can apply by hand.
5. **Track** replies from Gmail and update each application's status (confirmed, rejected, assessment, interview).
6. **Show** all of this in a local web app.

It runs on your Mac only: no servers, no paid services. The one cost is your existing Claude plan's usage, spent when Claude fills in forms and reads Gmail.

## How it is built

| Part | What | Why |
|---|---|---|
| Data | SQLite file in `~/Downloads/jobs/` | Free, one file, easy to back up. Existing CSVs get imported |
| UI | FastAPI back-end + React (Vite) front-end at `localhost` | Your own stack, so you can change it yourself |
| Finder | Python, extending `find_jobs.py` | No AI needed, so it's free and fast |
| Applier | Claude Code run headless (`claude -p`), driving Chrome through the extension | Uses your Chrome sign-ins; handles any form layout |
| Gmail sync | Claude's Gmail connector in the same daily run | Already connected and working |
| Schedule | macOS `launchd` job, plus a scheduled wake (`pmset`) | Built into macOS, free |

## Job sources (24-hour window)

- **LinkedIn**: guest search with the last-24-hours filter, both Easy Apply and "apply on company site".
- **Company hiring systems with public job lists**: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Teamtailor and Personio. These are the companies in `companies.json`, and the list grows whenever a new company turns up.
- **Remote job boards with free feeds**: Remotive, RemoteOK, Arbeitnow, Himalayas, Jobicy, We Work Remotely.
- **Romanian boards**: eJobs, BestJobs, Hipo (Timișoara and remote). These need scraping, so I'll check each site's rules first and drop any that forbid it.

## UI pages

- **Today**: what the last run found, sent and flagged, and any errors.
- **Applications**: every application in a table, filterable by status. You can edit status, notes and follow-up date, and open the Gmail thread.
- **Needs you**: flagged jobs with the link and the reason (for example "password needed" or "asks for an essay"). One click marks a job as applied once you've done it.
- **Found and skipped**: every job looked at, with the reason it was skipped. "Apply anyway" sends it to tomorrow's run.
- **Answers**: edit `answers.md` in the browser.
- **Settings**: run time, daily limit, sources on or off, filter rules.

## Build order

1. **Tracker and UI.** Import `applications.csv`, `to_apply.csv` and `grad_schemes.csv`, then add Gmail sync. Useful from day one, even before any auto-applying.
2. **Finder.** Add the extra sources and the 24-hour window, with a Claude fit check on jobs whose descriptions are unclear. Results appear under "Found and skipped".
3. **Applier and schedule.** Daily headless run that applies, flags problems and logs everything. This starts with a test to confirm that a headless Claude run can drive Chrome through the extension. If it can't, the fallback is a run that starts when you open your laptop.
4. **Polish.** Fixed form-fillers for Greenhouse, Lever, Ashby and Workable (faster, and less Claude usage), a daily summary notification, and statistics such as reply rate per source.

## Risks to know about

- **LinkedIn**: its user agreement forbids automated applying, and accounts can get restricted. The safeguards are a daily limit, a human pace, and stopping at the first warning or CAPTCHA.
- **Your Mac has to be on**, with Chrome running, the extension connected and LinkedIn signed in, at run time.
- **Claude usage**: each browser application uses a fair amount of your plan. The daily limit keeps it in check, and the fixed form-fillers in step 4 cut it further.
- **Permissions**: the headless run needs an allowlist in Claude Code settings for the browser and Gmail tools, so it can work without prompts. Safety checks stay on.
- **Unchanged rules**: you type passwords, CAPTCHAs and email codes. Health, diversity and criminal-record questions go to you. Answers stay truthful.
