#!/usr/bin/env python3
"""Daily run: find jobs, sync Gmail, apply. Started by launchd every hour and at login.

It does the full run once a day, the first time it's started at or after the run time (08:00 by default).
If the Mac was off at 08:00, the run happens as soon as it is on again.

    python3 app/daily.py            # run if due
    python3 app/daily.py --force    # run now
    python3 app/daily.py --force --only finder|gmail|apply
    python3 app/daily.py --sweep    # hourly Gmail label + archive pass only

Between full runs it does a light Gmail sweep about once an hour (07:00-23:59),
labelling and archiving job emails that Gmail's own filters missed.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from db import ROOT, connect, log_event, now, rows, set_setting, setting  # noqa: E402

JOBSCTL = f"python3 {HERE / 'jobsctl.py'}"
CLAUDE = shutil.which("claude") or str(Path.home() / ".nvm/versions/node/v24.11.1/bin/claude")
MAX_TRIES_PER_DAY = 3
SWEEP_EVERY_MIN = 55
GMAIL_TOOLS = ["mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__get_message",
               "mcp__claude_ai_Gmail__list_labels", "mcp__claude_ai_Gmail__label_thread", "mcp__claude_ai_Gmail__unlabel_thread",
               "ToolSearch", f"Bash({JOBSCTL}:*)"]


def notify(title, text):
    subprocess.run(["osascript", "-e", f'display notification "{text[:200]}" with title "{title}"'], check=False)


def slots(con):
    """Today's run times, e.g. 08:00 and 16:00 (setting run_times; falls back to run_time)."""
    raw = setting(con, "run_times") or setting(con, "run_time")
    out = []
    for x in raw.split(","):
        try:
            hh, mm = map(int, x.strip().split(":"))
            out.append(dt.datetime.combine(dt.date.today(), dt.time(hh, mm)))
        except ValueError:
            pass
    return sorted(out) or [dt.datetime.combine(dt.date.today(), dt.time(8, 0))]


def due(con):
    """Due once per run time: the latest run time that has passed today, if no run has succeeded since it."""
    if setting(con, "paused") == "1":
        return False, "paused"
    passed = [t for t in slots(con) if t <= dt.datetime.now()]
    if not passed:
        return False, "before run time"
    since = passed[-1].isoformat(timespec="seconds")
    runs_since = rows(con, "SELECT status FROM runs WHERE started_at >= ? AND status IN ('ok', 'partial', 'running')", (since,))
    if any(r["status"] == "ok" for r in runs_since):
        return False, "already ran today"
    if len(runs_since) >= MAX_TRIES_PER_DAY:
        return False, "gave up for today"
    return True, ""


def chrome_running():
    return subprocess.run(["pgrep", "-x", "Google Chrome"], capture_output=True).returncode == 0


def claude_step(prompt, log, run_id, tools, chrome=False, timeout=3 * 3600):
    con = connect()
    cmd = [CLAUDE, "-p", prompt, "--model", setting(con, "apply_model"), "--allowedTools", *tools]
    cmd.append("--chrome" if chrome else "--no-chrome")
    env = dict(os.environ, JOBS_RUN_ID=str(run_id))
    log.write(f"\n$ claude -p <{len(prompt)} chars> --model {setting(con, 'apply_model')}\n")
    log.flush()
    try:
        r = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=timeout)
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        log.write("\n[timed out]\n")
        return False


def weekly_report(con):
    """Monday morning: last week's numbers as a notification (details on the Insights page)."""
    t = dt.date.today()
    if (t.weekday() != 0 and "--weekly-now" not in sys.argv) or setting(con, "weekly_report_sent") == t.isoformat():
        return
    since = (t - dt.timedelta(days=7)).isoformat()
    sent = rows(con, "SELECT count(*) n FROM applications WHERE date >= ?", (since,))[0]["n"]
    ups = rows(con, "SELECT status, count(*) n FROM applications WHERE updated_at >= ? AND status IN "
                    "('assessment','interview','offer','rejected') GROUP BY status", (since,))
    todo = rows(con, "SELECT count(*) n FROM outreach WHERE status='todo'")[0]["n"]
    sent_out = rows(con, "SELECT count(*) n FROM outreach WHERE status IN ('sent','replied') AND updated_at >= ?", (since,))[0]["n"]
    moves = ", ".join(f"{u['n']} {u['status']}" for u in ups) or "no replies"
    notify("Job Hunt: your week", f"{sent} applications, {moves}. Messages sent {sent_out}, {todo} drafts waiting. See Insights.")
    set_setting(con, "weekly_report_sent", t.isoformat())


def notify_hot(con, since):
    hot = rows(con, "SELECT company, status FROM applications WHERE updated_at >= ? AND status IN ('assessment','interview','offer')", (since,))
    if hot:  # these emails are archived now, so make sure Andrei sees them
        notify("Job Hunt: action needed", ", ".join(f"{h['company']} ({h['status']})" for h in hot) + " — see Gmail label Job Hunt")


def sweep_due(con):
    if setting(con, "paused") == "1" or dt.datetime.now().hour < 7:
        return False
    last = setting(con, "gmail_swept_at")
    return not last or dt.datetime.now() - dt.datetime.fromisoformat(last) >= dt.timedelta(minutes=SWEEP_EVERY_MIN)


def sweep(con):
    """Light hourly pass: label + archive new job emails. Not recorded as a run, so the Runs page stays readable."""
    started = now()
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('gmail_swept_at', ?)", (dt.datetime.now().isoformat(timespec="seconds"),))
    con.commit()
    with open(ROOT / "logs" / "gmail-sweep.log", "a") as log:
        log.write(f"\n== sweep {started}\n"); log.flush()
        ok = claude_step((ROOT / "agent" / "gmail_label.md").read_text(), log, 0, GMAIL_TOOLS, timeout=900)
        log.write(f"-- {'ok' if ok else 'failed'} {now()}\n")
    notify_hot(con, started)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", choices=("finder", "gmail", "followups", "prep", "apply", "weekly"))
    ap.add_argument("--sweep", action="store_true", help="only the light Gmail label + archive pass")
    a = ap.parse_args()

    lock = open(ROOT / "logs" / ".daily.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another run is in progress")
        return
    con = connect()
    if a.sweep:
        sweep(con)
        return
    if not a.force:
        ok, why = due(con)
        if not ok:
            if why in ("already ran today", "before run time", "gave up for today") and sweep_due(con):
                print(f"not running ({why}); Gmail sweep instead")
                sweep(con)
            else:
                print(f"not running: {why}")
            return

    # keep the Mac awake while this run lasts: an idle sleep mid-run froze the 15 Dec run for 12 hours
    subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    log_path = ROOT / "logs" / f"run-{stamp}.log"
    run_id = con.execute("INSERT INTO runs(started_at, status, log_path) VALUES (?, 'running', ?)", (now(), str(log_path))).lastrowid
    con.commit()
    steps = [a.only] if a.only else ["finder", "gmail", "followups", "prep", "apply", "weekly"]
    results = {}
    with open(log_path, "w") as log:
        log.write(f"Run {run_id} started {now()}, steps: {', '.join(steps)}\n")

        if "finder" in steps:
            log.write("\n== finder\n"); log.flush()
            r = subprocess.run([sys.executable, str(HERE / "finder.py")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=3600)
            results["finder"] = r.returncode == 0
            subprocess.run([sys.executable, str(HERE / "discover.py")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=1800)

        if "gmail" in steps:
            log.write("\n== gmail sync\n"); log.flush()
            since = setting(con, "gmail_synced_until") or (dt.date.today() - dt.timedelta(days=3)).isoformat()
            since = min(since, (dt.date.today() - dt.timedelta(days=1)).isoformat())  # always re-check yesterday
            prompt = ((ROOT / "agent" / "gmail_sync.md").read_text().replace("{SINCE}", since)
                      .replace("{SINCE_GMAIL}", since.replace("-", "/")).replace("{TODAY}", dt.date.today().isoformat()))
            results["gmail"] = claude_step(prompt, log, run_id, GMAIL_TOOLS, timeout=3600)

        if "followups" in steps:
            log.write("\n== follow-ups\n"); log.flush()
            r = subprocess.run([sys.executable, str(HERE / "followups.py")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=300)
            results["followups"] = r.returncode == 0

        if "prep" in steps:
            pending = [p for p in rows(con, "SELECT id, job_id, company, role, status, notes, gmail_thread FROM applications "
                                            "WHERE status IN ('assessment','interview','offer')")
                       if not (ROOT / "prep" / f"{p['id']}.md").exists()]
            if pending:
                log.write(f"\n== interview prep ({len(pending)})\n"); log.flush()
                (ROOT / "prep").mkdir(exist_ok=True)
                prompt = (ROOT / "agent" / "prep.md").read_text().replace("{APPS}", json.dumps(pending, ensure_ascii=False))
                results["prep"] = claude_step(prompt, log, run_id, [
                    "WebSearch", "WebFetch", f"Read(/{ROOT}/**)", f"Edit(/{ROOT}/prep/**)", "ToolSearch",
                    "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__search_threads", f"Bash({JOBSCTL} show:*)"],
                    timeout=1800)
                for p in pending:
                    if (ROOT / "prep" / f"{p['id']}.md").exists():
                        notify("Job Hunt: prep pack ready", f"{p['company']} ({p['status']}): open localhost:8765, Applications")

        if "weekly" in steps:
            weekly_report(con)

        if "apply" in steps:
            log.write("\n== apply\n"); log.flush()
            if not chrome_running():
                log.write("Chrome is not running, so nothing was applied to.\n")
                results["apply"] = False
                notify("Job run", "Chrome isn't open, so no applications were sent. It will try again within the hour.")
            else:
                results["apply"] = claude_step((ROOT / "agent" / "apply.md").read_text(), log, run_id, [
                    "mcp__claude-in-chrome__*", "ToolSearch", f"Bash({JOBSCTL}:*)",
                    f"Read(/{ROOT}/**)"], chrome=True)
        log.write(f"\nFinished {now()}: {results}\n")

    ev = {r["kind"]: r["n"] for r in rows(con, "SELECT kind, count(*) n FROM events WHERE run_id=? GROUP BY kind", (run_id,))}
    new_fit = rows(con, "SELECT count(*) n FROM jobs WHERE found_at >= ? AND state='fit'", (now()[:10],))[0]["n"]
    summary = (f"applied {ev.get('applied', 0)}, flagged {ev.get('flag', 0)}, skipped {ev.get('skip', 0)}, "
               f"failed {ev.get('fail', 0)}, Gmail updates {ev.get('app-update', 0) + ev.get('app-add', 0)}; {new_fit} still queued")
    notify_hot(con, rows(con, "SELECT started_at FROM runs WHERE id=?", (run_id,))[0]["started_at"])
    status = "ok" if all(results.values()) else "partial"
    if a.only:  # a single step run by hand doesn't count as the day's run
        status = f"{a.only} {'ok' if status == 'ok' else 'failed'}"
    con.execute("UPDATE runs SET finished_at=?, status=?, summary=? WHERE id=?", (now(), status, summary, run_id))
    con.commit()
    log_event(con, "run", f"run {status}: {summary}", run_id=run_id)
    notify("Job run " + ("done" if status.endswith("ok") else "partly done"), summary + (" — open localhost:8765" if ev.get("flag") else ""))
    print(summary)


if __name__ == "__main__":
    main()
