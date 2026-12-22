"""SQLite storage for the job platform. One file: jobs.db next to this folder."""
import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "jobs.db"

# Job states: new -> fit | skipped; fit -> applying -> applied | needs_you | fit (retry) | failed
JOB_STATES = ("fit", "applying", "applied", "needs_you", "skipped", "failed")
APP_STATUSES = ("submitted", "no_reply", "assessment", "interview", "offer", "rejected", "closed", "withdrawn")
# How far an application got. Kept in applications.max_stage so "rejected after interview" still counts as progress.
STAGE_RANK = {"assessment": 1, "interview": 2, "offer": 3}
OUTREACH_KINDS = ("intro", "follow_up_1", "follow_up_2", "feedback")
OUTREACH_STATUSES = ("todo", "sent", "replied", "skipped")
CV_VARIANTS = {  # file in cv/ -> when to use it
    "AndreiNeagoe-CV-EU.pdf": "general (the original CV)",
    "AndreiNeagoe-CV-Backend.pdf": "Python back-end, APIs, AWS, data/infra roles",
    "AndreiNeagoe-CV-Fullstack.pdf": "full-stack, React, TypeScript, front-end, mobile roles",
    "AndreiNeagoe-CV-AI.pdf": "AI, LLM, ML-application roles",
}

DEFAULT_SETTINGS = {
    "run_time": "08:00",
    "run_times": "08:00,16:00",
    "cv_variants": "0",  # 1 once Andrei approved cv/AndreiNeagoe-CV-{Backend,Fullstack,AI}.pdf
    "outreach_daily_cap": "5",
    "weekly_report_sent": "",
    "linkedin_daily_cap": "5",
    "daily_apply_cap": "40",
    "lookback_hours": "24",
    "apply_model": "claude-sonnet-5-5",
    "sources": json.dumps({"ats_boards": True, "workable_search": True, "linkedin": True, "remotive": True,
                           "remoteok": True, "arbeitnow": True, "himalayas": True, "jobicy": True, "weworkremotely": True,
                           "workingnomads": True, "bestjobs": True, "hipo": True, "ejobs": True}),
    "gmail_synced_until": "",
    "paused": "0",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE,
    source TEXT, company TEXT, role TEXT, location TEXT, remote INTEGER DEFAULT 0,
    link TEXT, apply_link TEXT, posted TEXT, salary TEXT, years INTEGER, stack TEXT, body TEXT,
    form TEXT, questions TEXT,
    state TEXT DEFAULT 'fit', reason TEXT DEFAULT '',
    attempts INTEGER DEFAULT 0,
    found_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    job_id INTEGER REFERENCES jobs(id),
    date TEXT, company TEXT, role TEXT, link TEXT, source TEXT, cv_used TEXT,
    status TEXT DEFAULT 'submitted', follow_up_date TEXT, notes TEXT DEFAULT '',
    gmail_thread TEXT DEFAULT '', applied_by TEXT DEFAULT 'claude',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, ts TEXT, run_id INTEGER, kind TEXT, job_id INTEGER, app_id INTEGER, message TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, status TEXT, summary TEXT DEFAULT '', log_path TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS outreach (
    id INTEGER PRIMARY KEY,
    app_id INTEGER REFERENCES applications(id), job_id INTEGER REFERENCES jobs(id),
    company TEXT, role TEXT, kind TEXT, person TEXT DEFAULT '', person_title TEXT DEFAULT '', profile_url TEXT DEFAULT '',
    channel TEXT DEFAULT 'linkedin', message TEXT, status TEXT DEFAULT 'todo', due_date TEXT, why TEXT DEFAULT '',
    created_at TEXT, updated_at TEXT
);
-- Companies seen on job boards with a job open to Romania/EU (any role), for app/discover.py to look up on company boards
CREATE TABLE IF NOT EXISTS companies_seen (name TEXT PRIMARY KEY, source TEXT, seen_at TEXT);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state);
CREATE INDEX IF NOT EXISTS apps_status ON applications(status);
"""


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def today():
    return dt.date.today().isoformat()


def job_key(company, role):
    return re.sub(r"\W", "", f"{company}{role}".lower())


def norm_link(link):
    return (link or "").split("?")[0].rstrip("/").lower()


def connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    for table, col in (("jobs", "score INTEGER DEFAULT 0"), ("jobs", "applicants INTEGER"),
                       ("applications", "max_stage TEXT DEFAULT ''"), ("applications", "score INTEGER"),
                       ("applications", "lang TEXT DEFAULT ''")):  # lang: message language override, 'ro' or 'en'
        try:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass  # already there
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    con.commit()
    return con


RO_CITY = re.compile(r"timi[sșş]oara|bucure[sșş]ti|bucharest|cluj|ia[sșş]i\b|bra[sșş]ov|sibiu|oradea|\barad\b|craiova|constan[tțţ]a|"
                     r"ploie[sșş]ti|pite[sșş]ti|t[âa]rgu mure[sșş]|baia mare|suceava|bac[aă]u|gala[tțţ]i", re.I)
RO_WORDS = re.compile(r"\b(?:și|pentru|care|este|sunt|să|în|experiență|cunoștințe|oferim|cerințe|responsabilități|echipa|echipei|"
                      r"căutăm|candidat|candidatul|avantaj|beneficii|lucru|muncă)\b", re.I)


def message_language(location="", source="", company="", body=""):
    """'ro' for jobs where the recruiter is most likely Romanian, else 'en'.

    Romanian: a Romanian city in the location (Timișoara, Bucharest, Cluj...), a Romanian job board, a Romanian
    company (SRL), or a posting written in Romanian. A remote "Romania" role at a foreign company stays English.
    """
    if RO_CITY.search(location or "") or source in ("bestjobs", "hipo", "ejobs"):
        return "ro"
    if re.search(r"\bS\.?R\.?L\.?\b", company or ""):
        return "ro"
    return "ro" if len(RO_WORDS.findall((body or "")[:4000])) >= 12 else "en"


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def setting(con, key):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULT_SETTINGS.get(key, "")


def set_setting(con, key, value):
    con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    con.commit()


def log_event(con, kind, message, job_id=None, app_id=None, run_id=None):
    con.execute("INSERT INTO events(ts, run_id, kind, job_id, app_id, message) VALUES (?,?,?,?,?,?)",
                (now(), run_id, kind, job_id, app_id, message))
    con.commit()


def known(con):
    """Links and company+role keys already seen as jobs or applications, for dedupe."""
    links, keys = set(), set()
    for r in con.execute("SELECT link, apply_link, key FROM jobs"):
        links |= {norm_link(r["link"]), norm_link(r["apply_link"])}
        keys.add(r["key"])
    for r in con.execute("SELECT link, company, role FROM applications"):
        links.add(norm_link(r["link"]))
        keys.add(job_key(r["company"] or "", r["role"] or ""))
    links.discard("")
    return links, keys


def add_application(con, company, role, link="", status="submitted", date=None, job_id=None, source="", cv_used="",
                    notes="", gmail_thread="", applied_by="claude", follow_up_days=7):
    date = date or today()
    follow = (dt.date.fromisoformat(date) + dt.timedelta(days=follow_up_days)).isoformat() if follow_up_days else ""
    cur = con.execute(
        "INSERT INTO applications(job_id, date, company, role, link, source, cv_used, status, follow_up_date, notes, "
        "gmail_thread, applied_by, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, date, company, role, link, source, cv_used, status, follow, notes, gmail_thread, applied_by, now()))
    con.commit()
    return cur.lastrowid


def bump_stage(con, aid, status):
    """Remember the furthest stage an application reached (never goes down)."""
    if status not in STAGE_RANK:
        return
    cur = (con.execute("SELECT max_stage FROM applications WHERE id=?", (aid,)).fetchone() or {"max_stage": ""})["max_stage"] or ""
    if STAGE_RANK[status] > STAGE_RANK.get(cur, 0):
        con.execute("UPDATE applications SET max_stage=? WHERE id=?", (status, aid))
        con.commit()


def find_application(con, company, role):
    """An existing application to the same company and role, if any (to avoid applying twice)."""
    k = job_key(company or "", role or "")
    for r in con.execute("SELECT id, company, role, date FROM applications WHERE lower(company)=lower(?)", (company or "",)):
        if job_key(r["company"] or "", r["role"] or "") == k:
            return dict(r)
    return None
