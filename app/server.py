"""Local web app for the job platform: JSON API plus the built React UI.

    .venv/bin/uvicorn --app-dir app server:app --port 8765
"""
import json
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
from db import (APP_STATUSES, CV_VARIANTS, OUTREACH_STATUSES, ROOT, add_application, bump_stage, connect, log_event,  # noqa: E402
                now, rows, set_setting, setting, today)

app = FastAPI(title="Job platform")
UI = ROOT / "ui" / "dist"
EDITABLE_SETTINGS = ("run_times", "linkedin_daily_cap", "daily_apply_cap", "lookback_hours", "apply_model", "sources", "paused",
                     "outreach_daily_cap", "cv_variants")


@app.get("/api/summary")
def summary():
    con = connect()
    by_status = {r["status"]: r["n"] for r in rows(con, "SELECT status, count(*) n FROM applications GROUP BY status")}
    by_state = {r["state"]: r["n"] for r in rows(con, "SELECT state, count(*) n FROM jobs GROUP BY state")}
    last_run = rows(con, "SELECT * FROM runs ORDER BY id DESC LIMIT 1")
    week = rows(con, "SELECT date, count(*) n FROM applications WHERE date >= date('now','-13 days') GROUP BY date ORDER BY date")
    by_source = rows(con, "SELECT coalesce(nullif(source,''),'other') source, count(*) n, "
                          "sum(status IN ('assessment','interview','offer')) progressed, sum(status='rejected') rejected "
                          "FROM applications GROUP BY 1 ORDER BY n DESC")
    events = rows(con, "SELECT e.*, j.company, j.role, j.link FROM events e LEFT JOIN jobs j ON j.id=e.job_id "
                       "WHERE e.ts >= ? ORDER BY e.id DESC LIMIT 200", (today(),))
    due = rows(con, "SELECT * FROM applications WHERE follow_up_date != '' AND follow_up_date <= ? "
                    "AND status IN ('submitted','assessment','interview') ORDER BY follow_up_date", (today(),))
    outreach_todo = rows(con, "SELECT count(*) n FROM outreach WHERE status='todo'")[0]["n"]
    progressed_ever = rows(con, "SELECT count(*) n FROM applications WHERE max_stage != ''")[0]["n"]
    return dict(by_status=by_status, by_state=by_state, last_run=last_run[0] if last_run else None, per_day=week,
                by_source=by_source, events=events, follow_ups_due=due, total=sum(by_status.values()),
                outreach_todo=outreach_todo, progressed_ever=progressed_ever)


@app.get("/api/applications")
def applications(status: str = "", q: str = ""):
    con = connect()
    sql, args = "SELECT * FROM applications WHERE 1=1", []
    prep = {int(f.stem) for f in (ROOT / "prep").glob("*.md") if f.stem.isdigit()} if (ROOT / "prep").exists() else set()
    if status:
        sql += " AND status=?"; args.append(status)
    if q:
        sql += " AND (company LIKE ? OR role LIKE ? OR notes LIKE ?)"; args += [f"%{q}%"] * 3
    out = rows(con, sql + " ORDER BY date DESC, id DESC", args)
    for a in out:
        a["has_prep"] = a["id"] in prep
    return out


class AppPatch(BaseModel):
    status: str | None = None
    notes: str | None = None
    follow_up_date: str | None = None


@app.patch("/api/applications/{aid}")
def update_application(aid: int, p: AppPatch):
    con = connect()
    if p.status and p.status not in APP_STATUSES:
        raise HTTPException(400, "bad status")
    changes = {k: v for k, v in p.model_dump().items() if v is not None}
    if changes:
        con.execute(f"UPDATE applications SET {', '.join(f'{k}=?' for k in changes)}, updated_at=? WHERE id=?",
                    (*changes.values(), now(), aid))
        con.commit()
        log_event(con, "app-update", "edited in UI: " + ", ".join(f"{k}={v}" for k, v in changes.items())[:300], app_id=aid)
        if p.status:
            bump_stage(con, aid, p.status)
    return {"ok": True}


class AppNew(BaseModel):
    company: str
    role: str
    link: str = ""
    status: str = "submitted"
    notes: str = ""


@app.post("/api/applications")
def new_application(p: AppNew):
    con = connect()
    aid = add_application(con, p.company, p.role, p.link, p.status, notes=p.notes, applied_by="andrei", source="manual")
    log_event(con, "app-add", f"{p.company} - {p.role} added in UI", app_id=aid)
    return {"id": aid}


@app.get("/api/jobs")
def jobs(state: str = "", q: str = "", limit: int = 500):
    con = connect()
    sql, args = ("SELECT id, source, company, role, location, link, apply_link, posted, salary, years, stack, form, state, reason, "
                 "attempts, score, applicants, found_at, updated_at FROM jobs WHERE 1=1"), []
    if state:
        sql += " AND state IN (%s)" % ",".join("?" * len(state.split(","))); args += state.split(",")
    if q:
        sql += " AND (company LIKE ? OR role LIKE ?)"; args += [f"%{q}%"] * 2
    order = "score DESC, posted DESC" if state in ("fit", "needs_you") else "updated_at DESC"
    return rows(con, sql + f" ORDER BY {order} LIMIT ?", (*args, limit))


@app.get("/api/jobs/{jid}")
def job(jid: int):
    r = rows(connect(), "SELECT * FROM jobs WHERE id=?", (jid,))
    if not r:
        raise HTTPException(404)
    return r[0]


class JobAction(BaseModel):
    action: str  # apply_anyway | i_applied | dismiss
    note: str = ""


@app.post("/api/jobs/{jid}/action")
def job_action(jid: int, p: JobAction):
    con = connect()
    j = job(jid)
    if p.action == "apply_anyway":
        con.execute("UPDATE jobs SET state='fit', reason=?, attempts=0, updated_at=? WHERE id=?", ("sent by Andrei: " + p.note, now(), jid))
    elif p.action == "i_applied":
        add_application(con, j["company"], j["role"], j["apply_link"] or j["link"], job_id=jid, source=j["source"],
                        applied_by="andrei", notes=p.note or "applied by Andrei (flagged job)")
        con.execute("UPDATE jobs SET state='applied', updated_at=? WHERE id=?", (now(), jid))
    elif p.action == "dismiss":
        con.execute("UPDATE jobs SET state='skipped', reason=?, updated_at=? WHERE id=?", ("dismissed by Andrei " + p.note, now(), jid))
    else:
        raise HTTPException(400, "unknown action")
    con.commit()
    log_event(con, p.action, p.note or p.action, job_id=jid)
    return {"ok": True}


class Answer(BaseModel):
    question: str
    answer: str


@app.post("/api/jobs/{jid}/answer")
def answer_and_retry(jid: int, p: Answer):
    """Save Andrei's answer to a flagged question in answers.md, then queue the job again."""
    con = connect()
    j = job(jid)
    path = ROOT / "answers.md"
    text = path.read_text()
    header = "## Answers added from the UI"
    if header not in text:
        text = text.rstrip() + f"\n\n{header}\n"
    text = text.rstrip() + f"\n- {p.question.strip()}: {p.answer.strip()} (Andrei, {today()}, from {j['company']})\n"
    path.write_text(text)
    con.execute("UPDATE jobs SET state='fit', reason=?, attempts=0, updated_at=? WHERE id=?", ("answered by Andrei: " + p.question[:100], now(), jid))
    con.commit()
    log_event(con, "answer", f"{p.question[:80]} -> {p.answer[:80]}", job_id=jid)
    return {"ok": True}


# ---------- insights ----------
def _band(score):
    if score is None:
        return "no score (imported or manual)"
    return "70+" if score >= 70 else "50–69" if score >= 50 else "under 50"


def _channel(a):
    src = (a["source"] or "").lower()
    if "linkedin" in src:
        return "LinkedIn Easy Apply"  # every LinkedIn application so far went through Easy Apply
    if src in ("gmail", "gmail history", "manual", ""):
        return "unknown (from Gmail or added by hand)"
    return "company site / ATS"


@app.get("/api/insights")
def insights():
    con = connect()
    apps = rows(con, "SELECT * FROM applications")
    t = today()
    dims = {
        "Channel": _channel,
        "Source": lambda a: a["source"] or "unknown",
        "CV sent": lambda a: a["cv_used"] or "not recorded",
        "Fit score": lambda a: _band(a["score"]),
        "Who applied": lambda a: {"claude": "the platform", "andrei": "you", "import": "imported history"}.get(a["applied_by"], a["applied_by"]),
        "Month": lambda a: (a["date"] or "")[:7],
    }
    def stats(group):
        n = len(group)
        decided = [a for a in group if a["status"] not in ("submitted",)]
        replied = [a for a in group if a["status"] in ("assessment", "interview", "offer", "rejected") or a["max_stage"]]
        progressed = [a for a in group if a["max_stage"]]
        return dict(n=n, replied=len(replied), progressed=len(progressed),
                    rejected=sum(a["status"] == "rejected" for a in group), waiting=n - len(decided),
                    reply_rate=round(100 * len(replied) / n, 1) if n else 0, progress_rate=round(100 * len(progressed) / n, 1) if n else 0)
    tables = {}
    for name, fn in dims.items():
        groups = {}
        for a in apps:
            groups.setdefault(fn(a), []).append(a)
        tables[name] = sorted(({"key": k, **stats(v)} for k, v in groups.items()), key=lambda r: -r["n"])
    out = rows(con, "SELECT kind, status, count(*) n FROM outreach GROUP BY kind, status")
    progressed = rows(con, "SELECT id, company, role, status, max_stage, date, source FROM applications WHERE max_stage != '' ORDER BY date DESC")
    return dict(total=stats(apps), tables=tables, outreach=out, progressed=progressed, generated=t)


# ---------- outreach ----------
@app.get("/api/outreach")
def outreach(status: str = "todo"):
    sql = ("SELECT o.*, a.status app_status, a.date applied_on, a.gmail_thread, j.score FROM outreach o "
           "LEFT JOIN applications a ON a.id=o.app_id LEFT JOIN jobs j ON j.id=o.job_id")
    args = []
    if status:
        sql += " WHERE o.status=?"; args.append(status)
    return rows(connect(), sql + " ORDER BY o.due_date, coalesce(j.score,0) DESC, o.id", args)


class OutreachPatch(BaseModel):
    status: str | None = None
    message: str | None = None


@app.patch("/api/outreach/{oid}")
def update_outreach(oid: int, p: OutreachPatch):
    con = connect()
    if p.status and p.status not in OUTREACH_STATUSES:
        raise HTTPException(400, "bad status")
    changes = {k: v for k, v in p.model_dump().items() if v is not None}
    if changes:
        con.execute(f"UPDATE outreach SET {', '.join(f'{k}=?' for k in changes)}, updated_at=? WHERE id=?", (*changes.values(), now(), oid))
        con.commit()
        if p.status:
            r = rows(con, "SELECT app_id, kind, person FROM outreach WHERE id=?", (oid,))
            if r:
                log_event(con, "outreach", f"{r[0]['kind']} to {r[0]['person'] or 'recruiter'}: {p.status}", app_id=r[0]["app_id"])
    return {"ok": True}


# ---------- prep packs ----------
@app.get("/api/prep/{aid}", response_class=PlainTextResponse)
def prep(aid: int):
    f = ROOT / "prep" / f"{aid}.md"
    if not f.exists():
        raise HTTPException(404)
    return f.read_text()


# ---------- CV variants ----------
@app.get("/api/cv")
def cvs():
    con = connect()
    return dict(enabled=setting(con, "cv_variants") == "1",
                files=[dict(name=k, use=v, exists=(ROOT / "cv" / k).exists()) for k, v in CV_VARIANTS.items()],
                sent={r["cv_used"]: r["n"] for r in rows(con, "SELECT cv_used, count(*) n FROM applications WHERE cv_used != '' GROUP BY 1")})


@app.get("/api/cv/{name}")
def cv_file(name: str):
    if name not in CV_VARIANTS and name != "AndreiNeagoe-CV-UK.pdf":
        raise HTTPException(404)
    return FileResponse(ROOT / "cv" / name, media_type="application/pdf")


@app.get("/api/runs")
def runs():
    return rows(connect(), "SELECT * FROM runs ORDER BY id DESC LIMIT 60")


@app.get("/api/runs/{rid}/log", response_class=PlainTextResponse)
def run_log(rid: int):
    r = rows(connect(), "SELECT log_path FROM runs WHERE id=?", (rid,))
    if not r or not r[0]["log_path"] or not Path(r[0]["log_path"]).exists():
        raise HTTPException(404)
    return Path(r[0]["log_path"]).read_text(errors="replace")[-200000:]


@app.post("/api/run-now")
def run_now():
    subprocess.Popen([sys.executable, str(ROOT / "app" / "daily.py"), "--force"], cwd=ROOT,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"started": True}


@app.get("/api/answers", response_class=PlainTextResponse)
def get_answers():
    return (ROOT / "answers.md").read_text()


class Text(BaseModel):
    text: str


@app.put("/api/answers")
def put_answers(p: Text):
    (ROOT / "answers.md").write_text(p.text)
    log_event(connect(), "answers", "answers.md edited in UI")
    return {"ok": True}


@app.get("/api/settings")
def get_settings():
    con = connect()
    s = {k: setting(con, k) for k in EDITABLE_SETTINGS + ("gmail_synced_until",)}
    s["sources"] = json.loads(s["sources"])
    return s


@app.put("/api/settings")
def put_settings(p: dict):
    con = connect()
    for k, v in p.items():
        if k in EDITABLE_SETTINGS:
            set_setting(con, k, json.dumps(v) if isinstance(v, (dict, list)) else v)
    return get_settings()


if UI.exists():
    app.mount("/assets", StaticFiles(directory=UI / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (UI / path).resolve()
        if path and f.is_file() and f.is_relative_to(UI.resolve()):
            return FileResponse(f)
        return FileResponse(UI / "index.html")
