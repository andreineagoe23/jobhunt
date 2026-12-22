"""One-off import of the old CSV files into jobs.db. Safe to run twice: rows already present are skipped."""
import csv

from db import ROOT, add_application, connect, job_key, log_event, norm_link, now


def main():
    con = connect()
    have = {(norm_link(r["link"]), job_key(r["company"], r["role"])) for r in con.execute("SELECT link, company, role FROM applications")}
    n_apps = 0
    with open(ROOT / "applications.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            if (norm_link(r["link"]), job_key(r["company"], r["role"])) in have:
                continue
            thread = ""
            if "Gmail thread" in (r.get("notes") or ""):
                thread = r["notes"].split("Gmail thread")[-1].strip().split()[0].strip(";,")
            add_application(con, r["company"], r["role"], r["link"], r["status"] or "submitted", r["date"] or None,
                            cv_used=r["cv_used"], notes=r["notes"], gmail_thread=thread, applied_by="import", follow_up_days=0)
            con.execute("UPDATE applications SET follow_up_date=? WHERE id=(SELECT max(id) FROM applications)", (r["follow_up_date"],))
            n_apps += 1

    n_jobs = 0
    with open(ROOT / "to_apply.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            k = job_key(r["company"], r["role"])
            if con.execute("SELECT 1 FROM jobs WHERE key=?", (k,)).fetchone():
                continue
            con.execute("INSERT INTO jobs(key, source, company, role, location, link, posted, state, reason, found_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (k, "linkedin" if "linkedin" in r["link"] else "workable", r["company"], r["role"], r["where"], r["link"],
                         r["found"], "needs_you", f"{r['next_step']}. Fit: {r['fit']}", now(), now()))
            n_jobs += 1

    with open(ROOT / "grad_schemes.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["status"] == "applied":
                continue
            k = job_key(r["company"], r["programme"])
            if con.execute("SELECT 1 FROM jobs WHERE key=?", (k,)).fetchone():
                continue
            con.execute("INSERT INTO jobs(key, source, company, role, location, link, salary, state, reason, found_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (k, "grad_scheme", r["company"], r["programme"], r["location"], r["link"], r["pay"], "skipped",
                         f"Grad scheme: {r['eligibility_for_Andrei']}. {r['notes']}".strip(), now(), now()))
            n_jobs += 1
    con.commit()
    log_event(con, "import", f"Imported {n_apps} applications and {n_jobs} jobs from CSV")
    print(f"Imported {n_apps} applications and {n_jobs} jobs")


if __name__ == "__main__":
    main()
