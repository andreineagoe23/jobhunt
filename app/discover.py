#!/usr/bin/env python3
"""Grow companies.json automatically, so each run reads more company job boards directly.

Two ways a board is found:
1. Apply links: any job whose apply link points at Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee,
   Teamtailor or Personio gives that company's board slug directly.
2. Company names: every company the finder saw on LinkedIn, BestJobs, Hipo, HN and the remote boards with a job open to
   Romania or the EU (table companies_seen, any role), plus companies of stored jobs. Each name's obvious slugs are tried
   on Greenhouse, Ashby, Lever, Teamtailor, Personio, Recruitee and SmartRecruiters. A board is kept only if it has at
   least one job in Romania, Timișoara, or remote in Europe or worldwide.

Each company name is probed once (remembered in jobs.db), at most --limit names per run.
    python3 app/discover.py --limit 400 --names extra.txt   # one-off: also probe the names in a file, one per line
"""
import argparse
import concurrent.futures as cf
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import find_jobs as fj  # noqa: E402
import finder  # noqa: E402
from db import connect, log_event, now, rows  # noqa: E402

COMPANIES = HERE.parent / "companies.json"
ATS_URL = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([\w-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.-]+)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([\w-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)", re.I)),
    ("recruitee", re.compile(r"//([\w-]+)\.recruitee\.com", re.I)),
    ("teamtailor", re.compile(r"//([\w-]+)\.teamtailor\.com", re.I)),
    ("personio", re.compile(r"//([\w-]+)\.jobs\.personio\.(?:de|com)", re.I)),
]
PROBES = (("greenhouse", fj.greenhouse), ("ashby", fj.ashby), ("lever", fj.lever), ("teamtailor", finder.teamtailor),
          ("personio", finder.personio), ("recruitee", finder.recruitee), ("smartrecruiters", finder.smartrecruiters))
SKIP_NAMES = re.compile(r"^\(see posting\)$|^n/?a$|^\?$|confidential|recruit|staffing|talent|hays|randstad|adecco|manpower|"
                        r"michael page|robert half|huxley|harnham|jefferson frank|hunter|search|agency|consult", re.I)


def slugs(name):
    base = re.sub(r"\b(inc|ltd|llc|gmbh|srl|s\.r\.l|sa|ag|bv|plc|corp|corporation|group|technologies|technology|labs|romania|hq|io|ai)\b\.?", "",
                  name.lower())
    words = re.findall(r"[a-z0-9]+", base)
    if not words:
        return []
    out = ["".join(words), "-".join(words)]
    return list(dict.fromkeys(s for s in out if 2 < len(s) < 40))


def relevant(jobs_):
    return any(finder.place_ok(x) for x in jobs_ or [])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=80, help="company names to probe per run")
    ap.add_argument("--names", help="file with extra company names to probe, one per line")
    a = ap.parse_args()
    con = connect()
    con.execute("CREATE TABLE IF NOT EXISTS probes (name TEXT PRIMARY KEY, tried_at TEXT, found TEXT)")
    boards = json.loads(COMPANIES.read_text())
    have = {k: {s.lower() for s in v} for k, v in boards.items()}
    added = []

    def add(kind, slug, why):
        if slug.lower() in have.setdefault(kind, set()):
            return
        boards.setdefault(kind, []).append(slug)
        have[kind].add(slug.lower())
        added.append(f"{kind}:{slug} ({why})")

    # 1. apply links
    for r in rows(con, "SELECT company, link, apply_link FROM jobs WHERE coalesce(apply_link,'') != '' OR link LIKE '%greenhouse%' "
                       "OR link LIKE '%lever.co%' OR link LIKE '%ashbyhq%' OR link LIKE '%smartrecruiters%' OR link LIKE '%recruitee%'"):
        for url in (r["apply_link"], r["link"]):
            for kind, rx in ATS_URL:
                m = rx.search(url or "")
                if m and m.group(1).lower() not in ("embed", "jobs", "careers", "www", "api"):
                    add(kind, m.group(1), f"apply link of {r['company']}")

    # 2. company names
    tried = {r["name"] for r in rows(con, "SELECT name FROM probes")}
    names = [r["company"] for r in rows(con, "SELECT company, max(found_at) f FROM jobs WHERE source NOT IN "
                                             "('greenhouse','lever','ashby','workable','smartrecruiters','recruitee','teamtailor',"
                                             "'personio','grad_scheme') GROUP BY lower(company) ORDER BY f DESC")]
    names += [r["name"] for r in rows(con, "SELECT name FROM companies_seen ORDER BY seen_at DESC")]
    if a.names:
        names = [n.strip() for n in Path(a.names).read_text().splitlines() if n.strip() and not n.startswith("#")] + names
    todo, picked = [], set()
    for name in names:
        if len(todo) >= a.limit:
            break
        if name and name not in tried and name.lower() not in picked and not SKIP_NAMES.search(name):
            todo.append(name)
            picked.add(name.lower())

    def probe(name):
        """First board found for this name: (kind, slug, relevant) or None."""
        for slug in slugs(name):
            for kind, fn in PROBES:
                if slug in have.get(kind, set()):
                    return kind, slug, None
                try:
                    got = fn(slug)
                except Exception:
                    got = None
                time.sleep(0.2)
                if got:
                    return kind, slug, relevant(got)
        return None

    with cf.ThreadPoolExecutor(8) as ex:
        for name, hit in zip(todo, ex.map(probe, todo)):
            found = ""
            if hit:
                kind, slug, ok = hit
                if ok is None:
                    found = f"{kind}:{slug} (already)"
                elif ok:
                    add(kind, slug, f"name probe of {name}")
                    found = f"{kind}:{slug}"
                else:
                    found = f"{kind}:{slug} (no Romania/EU-remote jobs)"
            con.execute("INSERT OR REPLACE INTO probes(name, tried_at, found) VALUES (?,?,?)", (name, now(), found))
    probed = len(todo)
    con.commit()
    COMPANIES.write_text(json.dumps({k: sorted(v, key=str.lower) for k, v in boards.items()}, indent=1))
    msg = f"Board discovery: probed {probed} company names, added {len(added)} boards" + (": " + "; ".join(added[:15]) if added else "")
    log_event(con, "discover", msg)
    print(msg)


if __name__ == "__main__":
    main()
