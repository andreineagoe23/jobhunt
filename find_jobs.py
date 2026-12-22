#!/usr/bin/env python3
"""Find open jobs that fit Andrei and rank them by how short the application form is.

    python3 find_jobs.py            # write queue.csv and print the top 30
    python3 find_jobs.py --days 14  # only jobs posted in the last 14 days

Reads public job feeds only. It never fills in or submits anything.
Jobs already in applications.csv are skipped. Company boards are in companies.json.
"""
import argparse, concurrent.futures as cf, csv, datetime as dt, html, json, re, threading, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_YEARS = 3
FAILED = []  # pages that still failed after three tries
WORKABLE_GAP = 1.5  # seconds between Workable requests; it blocks fast callers
WORKABLE = {"lock": threading.Lock(), "blocked": False}

ROLE = re.compile(r"full[- ]?stack|python|django|back[- ]?end|software (engineer|developer)|product engineer|web developer", re.I)
SKIP_ROLE = re.compile(
    r"senior|\bsr\b|\blead\b|staff|principal|manager|head\b|director|architect|intern\b|internship|working student|"
    r"expert|\biii\b|\biv\b|embedded|firmware|\bios\b|android|c\+\+|c#|\.net|\bjava\b|\bgo\b|golang|ruby|rails|php|laravel|"
    r"rust|licens|scala\b|kotlin|salesforce|servicenow|\bsap\b|sales|support|\bqa\b|tester|\btest\b|security|\bsre\b|"
    r"reliability|trainer|freelance ai|frontend|front-end|mid[- ]senior", re.I)
OPEN_REGION = re.compile(r"europe|emea|\beu\b|\beea\b|worldwide|global|anywhere|\bcet\b", re.I)
CITY = re.compile(r"timi[sșş]oara", re.I)
STACK = re.compile(r"python|django|react|typescript", re.I)
SENIOR_TEXT = re.compile(r"senior[- ](level )?(software |product |full[- ]?stack |backend )?(engineer|developer)s?|seasoned|mentor(ing)? (engineers|junior|other)", re.I)
YEARS = re.compile(r"(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2}\+?)?\s*(?:years|yrs)(?!\s+(?:old|ago))", re.I)
# Form fields that come straight from the CV, so they don't count as extra questions
BASIC = re.compile(r"^\W*(full |first |last |preferred (first )?|legal )?name\b|e-?mail|phone|resume|\bcv\b|linkedin|github|"
                   r"portfolio|website|^address|^photo|^country|^city|^(current )?location|^education$|^experience$", re.I)
MUST_ASK = re.compile(r"salary|compensation|pay expect|notice period|criminal|convict|disab|health|gender|ethnic|race\b|veteran|orientation", re.I)


def get(url, data=None, raw=False):
    if "workable.com" not in url:
        return fetch(url, data, raw)
    with WORKABLE["lock"]:  # one at a time, and stop as soon as it says no
        if WORKABLE["blocked"]:
            return None
        time.sleep(WORKABLE_GAP)
        return fetch(url, data, raw)


def fetch(url, data, raw):
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=25) as r:
                body = r.read().decode("utf8", "replace")
            return body if raw else json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 410):  # no such board or job
                return None
            if e.code == 429 and "workable.com" in url:
                WORKABLE["blocked"] = True
                return None
        except Exception:
            pass
        time.sleep(2 * (attempt + 1))
    FAILED.append(url)
    return None


def text(x):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(x or "")))).strip()


def job(src, company, title, location, remote, url, posted, body, pay="", ref=None):
    return dict(src=src, company=company, role=title.strip(), location=location, remote=remote, link=url,
                posted=(posted or "")[:10], body=body, salary=pay or "", ref=ref)


# ---------- job feeds: None means the board could not be read ----------
def greenhouse(s):
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs?content=true")
    if d is None:
        return None
    out = []
    for j in d.get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        out.append(job("greenhouse", s, j["title"], loc, bool(re.search("remote|home.?based", loc, re.I)), j["absolute_url"],
                       j.get("first_published") or j.get("updated_at"), text(j.get("content")), ref=(s, j["id"])))
    return out


def lever(s):
    for host in ("api.lever.co", "api.eu.lever.co"):
        d = get(f"https://{host}/v0/postings/{s}?mode=json")
        if isinstance(d, list):
            return [job("lever", s, j["text"],
                        "; ".join(j.get("categories", {}).get("allLocations") or [j.get("categories", {}).get("location") or ""]),
                        j.get("workplaceType") == "remote", j["hostedUrl"],
                        dt.date.fromtimestamp(j["createdAt"] / 1000).isoformat(),
                        text(j.get("descriptionPlain", "") + " " + " ".join(q["text"] + " " + q["content"] for q in j.get("lists", []))
                             + " " + j.get("additionalPlain", "")), ref=j["hostedUrl"]) for j in d]
    return None


def ashby(s):
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{s}?includeCompensation=true")
    if d is None:
        return None
    return [job("ashby", s, j["title"],
                "; ".join([j.get("location") or ""] + [q.get("location") or "" for q in j.get("secondaryLocations") or []]),
                bool(j.get("isRemote")) and j.get("workplaceType") in (None, "Remote"), j["jobUrl"], j.get("publishedAt"),
                text(j.get("descriptionPlain")), (j.get("compensation") or {}).get("compensationTierSummary"),
                ref=(s, j["id"])) for j in d.get("jobs", [])]


def workable(s):
    d = get(f"https://apply.workable.com/api/v1/widget/accounts/{s}?details=true")
    if d is None:
        return None
    return [job("workable", d.get("name") or s, j["title"],
                "; ".join(dict.fromkeys([f"{j.get('city') or ''} {j.get('country') or ''}".strip()]
                                        + [q.get("country") or "" for q in j.get("locations") or []])),
                bool(j.get("telecommuting")), j["url"], j.get("published_on"), text(j.get("description")),
                ref=j.get("shortcode")) for j in d.get("jobs", [])]


def workable_search(q):
    """Search every company on Workable for jobs tagged Romania."""
    out, token = [], ""
    for _ in range(4):
        params = {"query": q, "location": "Romania", **({"pageToken": token} if token else {})}
        d = get("https://jobs.workable.com/api/v1/jobs?" + urllib.parse.urlencode(params))
        if not d:
            break
        for j in d.get("jobs", []):
            locs = j.get("locations") or []
            loc = "; ".join(x if isinstance(x, str) else " ".join(filter(None, (x.get("city"), x.get("countryName")))) for x in locs)
            out.append(job("workable", (j.get("company") or {}).get("title") or "?", j["title"], loc,
                           j.get("workplace") == "remote", j.get("url"), j.get("created"),
                           text(" ".join(str(j.get(k) or "") for k in ("description", "requirementsSection")))))
        token = d.get("nextPageToken")
        if not token:
            break
    return out


# ---------- filters ----------
def fits(j):
    if not ROLE.search(j["role"]) or SKIP_ROLE.search(j["role"]):
        return False
    loc = j["location"]
    if not (CITY.search(loc) or (j["remote"] and re.search("romania", loc, re.I))
            or (j["remote"] and OPEN_REGION.search(loc))):
        return False
    j["years"] = max([int(y) for y in YEARS.findall(j["body"]) if int(y) <= 12] or [0])
    j["stack"] = ", ".join(sorted({x.lower() for x in STACK.findall(j["body"])}))
    j["senior_hint"] = "yes" if SENIOR_TEXT.search(j["body"]) else ""
    return j["years"] <= MAX_YEARS


# ---------- application forms ----------
def form(j):
    """List the questions on the form as (label, required), or None if the site doesn't publish them."""
    if j["src"] == "greenhouse":
        d = get("https://boards-api.greenhouse.io/v1/boards/{}/jobs/{}?questions=true".format(*j["ref"]))
        return d and [(q["label"], q["required"]) for q in d.get("questions", [])]
    if j["src"] == "workable" and j["ref"]:
        d = get(f"https://apply.workable.com/api/v1/jobs/{j['ref']}/form")
        return d and [(f.get("label") or "", f.get("required")) for sec in d for f in sec.get("fields", [])]
    if j["src"] == "ashby":
        q = ("query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) { jobPosting("
             "organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) "
             "{ id applicationForm { sections { fieldEntries { field isRequired } } } } }")
        d = get("https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting",
                {"operationName": "ApiJobPosting", "query": q,
                 "variables": {"organizationHostedJobsPageName": j["ref"][0], "jobPostingId": j["ref"][1]}})
        p = ((d or {}).get("data") or {}).get("jobPosting")
        return p and [(f["field"].get("title") or "", f.get("isRequired"))
                      for sec in p["applicationForm"]["sections"] for f in sec["fieldEntries"]]
    if j["src"] == "lever":
        h = get(j["ref"] + "/apply", raw=True)
        return h and [(text(m).rstrip("✱ "), "✱" in m) for m in re.findall(r'class="application-label[^"]*"[^>]*>(.*?)</div>', h, re.S)]
    return None


def grade(j):
    f = form(j)
    if not f:
        return j | dict(form="unknown", extra="", ask_me="", questions="")
    extra = [label.strip() for label, required in f if required and not BASIC.search(label.strip())]
    size = "easy" if len(extra) <= 2 else "medium" if len(extra) <= 6 else "long"
    return j | dict(form=size, extra=len(extra), ask_me="yes" if any(MUST_ASK.search(x) for x in extra) else "",
                    questions=" | ".join(x[:140] for x in extra))


def key(company, role):
    return re.sub(r"\W", "", (company + role).lower())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=60, help="skip jobs posted longer ago than this (default 60)")
    args = ap.parse_args()

    with open(HERE / "applications.csv", newline="") as fh:
        log = list(csv.DictReader(fh))
    done = {r["link"].rstrip("/") for r in log} | {key(r["company"], r["role"]) for r in log}
    boards = json.loads((HERE / "companies.json").read_text())
    feeds = dict(greenhouse=greenhouse, lever=lever, ashby=ashby, workable=workable)

    jobs, read, total = [], 0, 0
    with cf.ThreadPoolExecutor(16) as ex:
        tasks = [ex.submit(feeds[k], s) for k, names in boards.items() for s in names]
        for t in cf.as_completed(tasks):
            total += 1
            if t.result() is not None:
                read += 1
                jobs += t.result()
    for q in ("python", "full stack", "software engineer", "backend", "django"):
        jobs += workable_search(q)

    cutoff = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()
    picked = {}
    for j in jobs:
        k = key(j["company"], j["role"])
        if fits(j) and j["posted"] >= cutoff and k not in done and (j["link"] or "").rstrip("/") not in done:
            picked.setdefault(k, j)
    with cf.ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(grade, picked.values()))
    rows.sort(key=lambda r: r["posted"], reverse=True)
    rows.sort(key=lambda r: ("easy", "medium", "long", "unknown").index(r["form"]))
    rows.sort(key=lambda r: (r["senior_hint"], not r["stack"]))

    cols = ["form", "extra", "ask_me", "company", "role", "location", "salary", "years", "stack", "senior_hint", "posted", "link", "questions"]
    with open(HERE / "queue.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"Read {read} of {total} boards, {len(jobs)} jobs. {len(rows)} fit, saved to queue.csv")
    if FAILED:
        print(f"{len(FAILED)} pages failed after three tries")
    if WORKABLE["blocked"]:
        print("Workable is rate-limiting this computer, so its jobs are incomplete. Try again in an hour or so.")
    print()
    for r in rows[:30]:
        print(f"{r['form']:8}{str(r['extra']):>3}  {r['posted']}  {r['company'][:20]:20} {r['role'][:48]:48} {r['location'][:40]:40} {r['stack'][:26]:26} {r['link']}{'  [reads senior]' if r['senior_hint'] else ''}")


if __name__ == "__main__":
    main()
