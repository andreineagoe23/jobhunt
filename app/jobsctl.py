#!/usr/bin/env python3
"""Command line for the job platform. The daily Claude run uses it to read and update jobs.db.

  jobsctl.py queue [--limit N]            jobs to apply to now, as JSON (respects daily caps)
  jobsctl.py show ID                      one job as JSON, with its description
  jobsctl.py claim ID                     mark a job as being applied to
  jobsctl.py applied ID [--notes T] [--cv FILE] [--method M]   record a sent application
  jobsctl.py flag ID --reason T           needs Andrei (password, account, CAPTCHA, unknown question...)
  jobsctl.py skip ID --reason T           doesn't fit after reading the posting
  jobsctl.py fail ID --reason T           technical failure; retried once on the next run
  jobsctl.py apply-link ID URL            record the employer's own application URL (helps find more boards)
  jobsctl.py release ID                   put a claimed job back in the queue untouched (e.g. LinkedIn cap reached)
  jobsctl.py apps [--open] [--since DATE] applications as JSON (for Gmail matching)
  jobsctl.py app-add --company C --role R [--link L] [--status S] [--date D] [--notes T] [--thread ID]
  jobsctl.py app-update ID [--status S] [--notes T] [--thread ID] [--follow-up DATE]
  jobsctl.py outreach-add JOB_ID --person P --title T --url U --message M [--why W]
                                          draft a message for Andrei to send (he sends it, never you)
  jobsctl.py outreach-room                how many outreach drafts may still be made today
  jobsctl.py cv-variants                  which CV files may be used, and when
  jobsctl.py counts                       today's totals
  jobsctl.py setting KEY [VALUE]          read or change a setting
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import (APP_STATUSES, CV_VARIANTS, add_application, bump_stage, connect, find_application, log_event, message_language, now,  # noqa: E402
                rows, set_setting, setting, today)

RUN_ID = int(os.environ["JOBS_RUN_ID"]) if os.environ.get("JOBS_RUN_ID") else None


def out(x):
    print(json.dumps(x, indent=1, ensure_ascii=False, default=str))


def counts(con):
    t = today()
    sent = con.execute("SELECT count(*) FROM applications WHERE date=? AND applied_by='claude'", (t,)).fetchone()[0]
    li = con.execute("SELECT count(*) FROM applications WHERE date=? AND applied_by='claude' AND source='linkedin_easy_apply'",
                     (t,)).fetchone()[0]
    return {"sent_today": sent, "linkedin_easy_apply_today": li,
            "daily_cap": int(setting(con, "daily_apply_cap")), "linkedin_cap": int(setting(con, "linkedin_daily_cap"))}


def allowed_cvs(con):
    if setting(con, "cv_variants") == "1":
        return list(CV_VARIANTS) + ["AndreiNeagoe-CV-UK.pdf"]
    return ["AndreiNeagoe-CV-EU.pdf", "AndreiNeagoe-CV-UK.pdf"]


def outreach_room(con):
    made = con.execute("SELECT count(*) FROM outreach WHERE kind='intro' AND created_at >= ?", (today(),)).fetchone()[0]
    return max(0, int(setting(con, "outreach_daily_cap")) - made)


def get_job(con, jid):
    r = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    if not r:
        sys.exit(f"no job {jid}")
    d = dict(r)
    d["message_language"] = message_language(d["location"], d["source"], d["company"], d["body"])  # for outreach drafts
    return d


def set_state(con, jid, state, reason="", bump=False):
    con.execute("UPDATE jobs SET state=?, reason=?, attempts=attempts+?, updated_at=? WHERE id=?",
                (state, reason, 1 if bump else 0, now(), jid))
    con.commit()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("queue"); p.add_argument("--limit", type=int, default=50)
    for name in ("show", "claim", "release"):
        sub.add_parser(name).add_argument("id", type=int)
    p = sub.add_parser("applied"); p.add_argument("id", type=int); p.add_argument("--notes", default="")
    p.add_argument("--cv", default="AndreiNeagoe-CV-EU.pdf")
    p.add_argument("--method", default="", help="linkedin_easy_apply, workable, greenhouse, lever, ashby, company_site...")
    for name in ("flag", "skip", "fail"):
        p = sub.add_parser(name); p.add_argument("id", type=int); p.add_argument("--reason", required=True)
    p = sub.add_parser("apply-link"); p.add_argument("id", type=int); p.add_argument("url")
    p = sub.add_parser("apps"); p.add_argument("--open", action="store_true"); p.add_argument("--since", default="")
    p = sub.add_parser("app-add")
    for a in ("--company", "--role"):
        p.add_argument(a, required=True)
    for a in ("--link", "--date", "--notes", "--thread", "--source"):
        p.add_argument(a, default="")
    p.add_argument("--status", default="submitted", choices=APP_STATUSES)
    p = sub.add_parser("app-update"); p.add_argument("id", type=int)
    p.add_argument("--status", choices=APP_STATUSES); p.add_argument("--notes"); p.add_argument("--thread")
    p.add_argument("--follow-up")
    p = sub.add_parser("outreach-add"); p.add_argument("id", type=int)
    for a_ in ("--person", "--title", "--url", "--message"):
        p.add_argument(a_, required=True)
    p.add_argument("--why", default="")
    sub.add_parser("outreach-room")
    sub.add_parser("cv-variants")
    sub.add_parser("counts")
    p = sub.add_parser("setting"); p.add_argument("key"); p.add_argument("value", nargs="?")
    a = ap.parse_args()
    con = connect()

    if a.cmd == "queue":
        c = counts(con)
        room = max(0, c["daily_cap"] - c["sent_today"])
        li_room = max(0, c["linkedin_cap"] - c["linkedin_easy_apply_today"])
        q = rows(con, "SELECT id, source, company, role, location, remote, link, apply_link, posted, salary, years, stack, form, "
                      "questions, attempts, score, applicants FROM jobs WHERE state='fit' ORDER BY score DESC, posted DESC, id LIMIT ?", (min(a.limit, room),))
        # Spread applications: at most 2 roles per company per run, none if 3+ sent to it in the last 60 days
        recent = {r["c"]: r["n"] for r in rows(con, "SELECT lower(company) c, count(*) n FROM applications "
                                                     "WHERE date >= date('now','-60 days') GROUP BY 1")}
        per, picked = {}, []
        for jb in q:
            jb["message_language"] = message_language(jb["location"], jb["source"], jb["company"],
                                                     con.execute("SELECT body FROM jobs WHERE id=?", (jb["id"],)).fetchone()[0])
            c_ = (jb["company"] or "").lower()
            if c_ in ("(see posting)",):
                picked.append(jb); continue
            if recent.get(c_, 0) >= 3 or per.get(c_, 0) >= 2:
                continue
            per[c_] = per.get(c_, 0) + 1
            picked.append(jb)
        out({"counts": c, "room_today": room, "linkedin_room_today": li_room, "jobs": picked})
    elif a.cmd == "show":
        out(get_job(con, a.id))
    elif a.cmd == "claim":
        j = get_job(con, a.id)
        dup = find_application(con, j["company"], j["role"])
        if dup:
            set_state(con, a.id, "skipped", f"already applied on {dup['date']} (application {dup['id']})")
            print(f"duplicate: already applied to {dup['company']} - {dup['role']} on {dup['date']}; skipped, go to the next job")
            return
        set_state(con, a.id, "applying")
        log_event(con, "claim", "started applying", job_id=a.id, run_id=RUN_ID)
        print("ok")
    elif a.cmd == "apply-link":
        con.execute("UPDATE jobs SET apply_link=?, updated_at=? WHERE id=?", (a.url, now(), a.id))
        con.commit()
        print("ok")
    elif a.cmd == "release":
        set_state(con, a.id, "fit", "")
        print("ok")
    elif a.cmd == "applied":
        j = get_job(con, a.id)
        method = a.method or j["source"]
        if a.cv not in allowed_cvs(con):
            sys.exit(f"unknown or not yet approved CV {a.cv}; use one of {allowed_cvs(con)}")
        aid = add_application(con, j["company"], j["role"], j["apply_link"] or j["link"], job_id=j["id"], source=method,
                              cv_used=a.cv, notes=a.notes)
        con.execute("UPDATE applications SET score=? WHERE id=?", (j.get("score"), aid))
        con.commit()
        set_state(con, a.id, "applied", a.notes)
        log_event(con, "applied", f"{j['company']} - {j['role']} via {method}", job_id=a.id, app_id=aid, run_id=RUN_ID)
        print(f"ok application {aid}")
    elif a.cmd in ("flag", "skip"):
        set_state(con, a.id, "needs_you" if a.cmd == "flag" else "skipped", a.reason)
        log_event(con, a.cmd, a.reason, job_id=a.id, run_id=RUN_ID)
        print("ok")
    elif a.cmd == "fail":
        j = get_job(con, a.id)
        state = "failed" if j["attempts"] >= 1 else "fit"
        set_state(con, a.id, state, a.reason, bump=True)
        log_event(con, "fail", a.reason, job_id=a.id, run_id=RUN_ID)
        print(f"ok -> {state}")
    elif a.cmd == "apps":
        sql = "SELECT id, date, company, role, link, source, status, follow_up_date, notes, gmail_thread FROM applications WHERE 1=1"
        args = []
        if a.open:
            sql += " AND status IN ('submitted','no_reply','assessment','interview','offer')"
        if a.since:
            sql += " AND date>=?"; args.append(a.since)
        out(rows(con, sql + " ORDER BY date DESC", args))
    elif a.cmd == "app-add":
        aid = add_application(con, a.company, a.role, a.link, a.status, a.date or None, source=a.source or "gmail",
                              notes=a.notes, gmail_thread=a.thread, applied_by="andrei")
        log_event(con, "app-add", f"{a.company} - {a.role} ({a.status})", app_id=aid, run_id=RUN_ID)
        print(f"ok application {aid}")
    elif a.cmd == "app-update":
        sets, args = [], []
        for col, val in (("status", a.status), ("notes", a.notes), ("gmail_thread", a.thread), ("follow_up_date", a.follow_up)):
            if val is not None:
                sets.append(f"{col}=?"); args.append(val)
        if not sets:
            sys.exit("nothing to change")
        con.execute(f"UPDATE applications SET {', '.join(sets)}, updated_at=? WHERE id=?", (*args, now(), a.id))
        con.commit()
        bump_stage(con, a.id, a.status)
        log_event(con, "app-update", " ".join(f"{s.split('=')[0]}={v}" for s, v in zip(sets, args))[:300], app_id=a.id, run_id=RUN_ID)
        print("ok")
    elif a.cmd == "outreach-room":
        out({"room_today": outreach_room(con)})
    elif a.cmd == "outreach-add":
        if outreach_room(con) <= 0:
            sys.exit("outreach cap reached for today")
        j = get_job(con, a.id)
        if not a.url.startswith("https://www.linkedin.com/in/") and not a.url.startswith("mailto:"):
            sys.exit("--url must be a LinkedIn profile (https://www.linkedin.com/in/...)")
        if len(a.message) > 300:
            sys.exit(f"message is {len(a.message)} characters; keep it under 300 (LinkedIn connection note limit)")
        app_ = con.execute("SELECT id FROM applications WHERE job_id=? ORDER BY id DESC", (a.id,)).fetchone()
        con.execute("INSERT INTO outreach(app_id, job_id, company, role, kind, person, person_title, profile_url, channel, message, "
                    "status, due_date, why, created_at, updated_at) VALUES (?,?,?,?,'intro',?,?,?,?,?,'todo',?,?,?,?)",
                    (app_["id"] if app_ else None, a.id, j["company"], j["role"], a.person, a.title, a.url,
                     "email" if a.url.startswith("mailto:") else "linkedin", a.message, today(), a.why, now(), now()))
        con.commit()
        log_event(con, "outreach", f"draft for {a.person} ({a.title})", job_id=a.id, run_id=RUN_ID)
        print("ok")
    elif a.cmd == "cv-variants":
        out({f: CV_VARIANTS.get(f, "UK companies only (UK phone number)") for f in allowed_cvs(con)})
    elif a.cmd == "counts":
        out(counts(con))
    elif a.cmd == "setting":
        if a.value is not None:
            set_setting(con, a.key, a.value)
        print(setting(con, a.key))


if __name__ == "__main__":
    main()
