#!/usr/bin/env python3
"""Follow-up drafts for Andrei to send, made once a day (no AI, plain templates he can edit in the UI).
Timișoara/Romanian jobs get short Romanian drafts (db.message_language); the rest are in English.

- 7 days after applying with no reply: first follow-up (to the person from the outreach draft if there is one,
  else to a recruiter found through a LinkedIn people search link).
- 14 days: a second, shorter one.
- 21 days: the application is marked no_reply.
- Rejected after an interview or assessment: a short request for feedback.

    python3 app/followups.py [--dry-run]
"""
import argparse
import datetime as dt
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from db import connect, log_event, message_language, now, rows, today  # noqa: E402

MAX_NEW_PER_DAY = 6  # so an old backlog doesn't arrive all at once
OLDEST = 30  # don't chase applications older than this many days


def first_name(person):
    return (person or "").split()[0] if person else ""


def people_search(company):
    return "https://www.linkedin.com/search/results/people/?" + urllib.parse.urlencode({"keywords": f"{company} recruiter"})


LUNI = ("ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie", "august", "septembrie", "octombrie",
        "noiembrie", "decembrie")


def language(con, a):
    """'ro' for Timișoara/Romanian jobs (see db.message_language), else 'en'. applications.lang overrides."""
    if a["lang"]:
        return a["lang"]
    j = con.execute("SELECT location, source, company, body FROM jobs WHERE id=?", (a["job_id"],)).fetchone() if a["job_id"] else None
    if j:
        return message_language(j["location"], j["source"], j["company"], j["body"])
    return message_language(company=a["company"])


def draft_ro(kind, a, person):
    """Romanian drafts for Romanian recruiters: short and to the point."""
    hi = f"Bună ziua, {first_name(person)}!" if person else "Bună ziua!"
    role = a["role"] or "postul deschis"
    d = dt.date.fromisoformat(a["date"])
    if kind == "follow_up_1":
        return (f"{hi} Am aplicat pe {d.day} {LUNI[d.month - 1]} pentru {role} la {a['company']} și aș vrea să întreb dacă "
                f"sunt noutăți. Lucrez ca software developer la Framestore (Python, AWS) și sunt disponibil din 14 decembrie. "
                f"Mulțumesc, Andrei")
    if kind == "follow_up_2":
        return (f"{hi} Revin în legătură cu aplicația mea pentru {role}. Sunt în continuare interesat. Dacă postul s-a ocupat, "
                f"aș aprecia un scurt răspuns. Mulțumesc, Andrei")
    return (f"{hi} Mulțumesc pentru răspuns și pentru timpul acordat. Dacă aveți un minut, m-ar ajuta mult un scurt feedback "
            f"despre ce aș putea îmbunătăți. Andrei")


def draft(kind, a, person, lang="en"):
    if lang == "ro":
        return draft_ro(kind, a, person)
    hi = f"Hi {first_name(person)}," if person else "Hi,"
    role, company = a["role"] or "the open role", a["company"]
    applied = dt.date.fromisoformat(a["date"]).strftime("%-d %b")
    if kind == "follow_up_1":
        return (f"{hi} I applied for {role} at {company} on {applied} and wanted to check in. I'm a software developer at "
                f"Framestore (Python and AWS back-ends, sole developer on a WebRTC app) and I'm available from 14 December. "
                f"Happy to share more or have a quick call. Thanks, Andrei")
    if kind == "follow_up_2":
        return (f"{hi} following up once more on my application for {role}. I'm still keen on it. If it's been filled, "
                f"no problem, I'd just appreciate knowing either way. Thanks, Andrei")
    return (f"{hi} thanks for letting me know, and for the time your team spent with me. If you have a minute, I'd really "
            f"value any feedback on where I could have been stronger. I hope our paths cross again. Andrei")


def has(con, aid, kind, sent=False):
    # sent=True: only count a draft Andrei actually sent (a second nudge makes no sense if the first never went out)
    q = "SELECT 1 FROM outreach WHERE app_id=? AND kind=?" + (" AND status IN ('sent','replied')" if sent else "")
    return con.execute(q, (aid, kind)).fetchone() is not None


def contact(con, a):
    """The person to write to: from an intro draft for this application, if there was one."""
    r = con.execute("SELECT person, person_title, profile_url, channel FROM outreach WHERE app_id=? AND person != '' "
                    "ORDER BY id LIMIT 1", (a["id"],)).fetchone()
    if r:
        return dict(r)
    return {"person": "", "person_title": "recruiter (search link)", "profile_url": people_search(a["company"]), "channel": "linkedin"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a_ = ap.parse_args()
    con = connect()
    t = dt.date.today()
    made = 0
    plans = []
    open_apps = rows(con, "SELECT * FROM applications WHERE status='submitted' AND date >= ? ORDER BY coalesce(score,0) DESC, date DESC",
                     ((t - dt.timedelta(days=OLDEST)).isoformat(),))
    for a in open_apps:
        age = (t - dt.date.fromisoformat(a["date"])).days
        if age >= 21:
            plans.append(("no_reply", a))
        elif age >= 14 and not has(con, a["id"], "follow_up_2") and has(con, a["id"], "follow_up_1", sent=True):
            plans.append(("follow_up_2", a))
        elif age >= 7 and not has(con, a["id"], "follow_up_1"):
            plans.append(("follow_up_1", a))
    # stale ones outside the window: just close the loop
    for a in rows(con, "SELECT * FROM applications WHERE status='submitted' AND date < ?", ((t - dt.timedelta(days=21)).isoformat(),)):
        if ("no_reply", a) not in plans:
            plans.append(("no_reply", a))
    # apps marked "No follow-ups" in their notes (e.g. SRI: months-long selection, discretion advised) get no drafts and never go no_reply
    plans = [(k, a) for k, a in plans if "no follow-ups" not in (a["notes"] or "").lower()]
    # rejected after an interview/assessment, with the rejection recorded in the last 14 days
    for a in rows(con, "SELECT * FROM applications a WHERE status='rejected' AND max_stage IN ('assessment','interview','offer') "
                       "AND EXISTS (SELECT 1 FROM events e WHERE e.app_id=a.id AND e.kind='app-update' AND e.message LIKE '%rejected%' "
                       "AND e.ts >= ?)", ((t - dt.timedelta(days=14)).isoformat(),)):
        if not has(con, a["id"], "feedback"):
            plans.append(("feedback", a))

    for kind, a in plans:
        if kind == "no_reply":
            print(f"no_reply: {a['company']} - {a['role']} ({a['date']})")
            if not a_.dry_run:
                con.execute("UPDATE applications SET status='no_reply', updated_at=? WHERE id=?", (now(), a["id"]))
                log_event(con, "app-update", "no reply after 21 days", app_id=a["id"])
            continue
        if kind != "feedback" and made >= MAX_NEW_PER_DAY:
            continue
        c = contact(con, a)
        lang = language(con, a)
        msg = draft(kind, a, c["person"], lang)
        print(f"{kind} [{lang}]: {a['company']} - {a['role']} -> {c['person'] or c['person_title']}")
        if a_.dry_run:
            continue
        due = today()
        con.execute("INSERT INTO outreach(app_id, job_id, company, role, kind, person, person_title, profile_url, channel, message, "
                    "status, due_date, why, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'todo',?,?,?,?)",
                    (a["id"], a["job_id"], a["company"], a["role"], kind, c["person"], c["person_title"], c["profile_url"],
                     c["channel"], msg, due, f"{kind.replace('_', ' ')} for the application of {a['date']}", now(), now()))
        log_event(con, "outreach", f"{kind} drafted", app_id=a["id"])
        made += kind != "feedback"
    # follow-up drafts for applications that are closed now (rejected, no reply, withdrawn...) are no longer valid
    if not a_.dry_run:
        con.execute("UPDATE outreach SET status='skipped', why=why || ' (application closed)', updated_at=? WHERE status='todo' "
                    "AND kind LIKE 'follow_up%' AND app_id IN (SELECT id FROM applications WHERE status NOT IN ('submitted','assessment','interview'))",
                    (now(),))
    con.commit()


if __name__ == "__main__":
    main()
