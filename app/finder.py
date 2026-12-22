#!/usr/bin/env python3
"""Find jobs posted in the last N hours on many sites and store the ones that fit in jobs.db.

    python3 app/finder.py               # lookback from settings (default 24 h)
    python3 app/finder.py --hours 72

Reads public job feeds only. Never fills in or submits anything.
Jobs that match role and location but fail the experience check are stored as 'skipped' with the reason,
so they show up in the UI and can be sent anyway.
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import find_jobs as fj  # noqa: E402  (company boards, filters, form grading)
from db import connect, job_key, known, log_event, norm_link, now, setting  # noqa: E402

# Wider than find_jobs: every role family Andrei's CV supports (full-stack, back-end, React front-end, AI/LLM apps,
# automation/integrations, AWS/cloud), plus Romanian titles.
fj.ROLE = re.compile(
    r"full[- ]?stack|python|django|fastapi|back[- ]?end|front[- ]?end|react|typescript|javascript|node|software (engineer|developer)|"
    r"product engineer|web developer|application(s)? (engineer|developer)|ai (engineer|developer)|llm|genai|generative ai|"
    r"ml engineer|automation (engineer|developer)|integrations? (engineer|developer)|forward[- ]deployed|solutions? engineer|"
    r"cloud (engineer|developer)|aws|platform engineer|api (engineer|developer)|programator|dezvoltator|developer\b|engineer\b", re.I)
fj.SKIP_ROLE = re.compile(
    r"senior|\bsr\.?\b|\blead\b|staff|principal|manager|head\b|director|architect|intern\b|internship|working student|"
    r"expert|\biii\b|\biv\b|embedded|firmware|\bios\b|android|c\+\+|c#|\.net|\bjava\b|\bgo\b|golang|ruby|rails|php|laravel|"
    r"rust|licens|scala\b|kotlin|salesforce|servicenow|\bsap\b|sales|support|\bqa\b|tester|\btest\b|security|\bsre\b|"
    r"reliability|trainer|mid[- ]senior|hardware|mechanical|electrical|civil|chemical|process engineer|quality|validation|"
    r"network|systems engineer|data scientist|angular|vue|flutter|unity|unreal|game|blockchain|solidity|abap|cobol|mainframe|"
    r"sap |dynamics|sharepoint|power ?bi|tableau|plc|scada|automotive|autosar|verification|asic|fpga|rf\b|devops", re.I)

STAMP = lambda ts: dt.datetime.fromtimestamp(int(float(ts)), dt.timezone.utc).isoformat()  # noqa: E731
SEARCH_TERMS = ["python developer", "full stack developer", "software engineer", "backend developer", "django",
                "react developer", "typescript developer", "junior software engineer"]


def j(src, company, title, location, remote, url, posted, body, pay="", ref=None):
    return fj.job(src, company, title, location, remote, url, posted, fj.text(body), pay, ref)


# ---------- remote job boards ----------
def remotive():
    d = fj.get("https://remotive.com/api/remote-jobs?category=software-dev&limit=300") or {}
    return [j("remotive", x["company_name"], x["title"], x.get("candidate_required_location") or "Worldwide", True, x["url"],
              x.get("publication_date"), x.get("description"), x.get("salary")) for x in d.get("jobs", [])]


def remoteok():
    d = fj.get("https://remoteok.com/api") or []
    out = []
    for x in d[1:]:
        pay = f"${x['salary_min']}-{x['salary_max']}" if x.get("salary_min") else ""
        out.append(j("remoteok", x.get("company", "?"), x.get("position", ""), x.get("location") or "Worldwide", True,
                     x.get("url"), x.get("date"), x.get("description"), pay))
    return out


def arbeitnow(cutoff):
    out = []
    for page in range(1, 8):
        d = fj.get(f"https://www.arbeitnow.com/api/job-board-api?page={page}") or {}
        batch = d.get("data") or []
        for x in batch:
            out.append(j("arbeitnow", x["company_name"], x["title"], x.get("location") or "", bool(x.get("remote")), x["url"],
                         STAMP(x["created_at"]), x.get("description")))
        if not batch or STAMP(batch[-1]["created_at"]) < cutoff:
            break
    return out


def himalayas(cutoff):
    out, cursor = [], ""
    for _ in range(150):
        d = fj.get("https://himalayas.app/jobs/api?limit=100" + (f"&cursor={cursor}" if cursor else "")) or {}
        batch = d.get("jobs") or []
        for x in batch:
            locs = x.get("locationRestrictions") or []
            out.append(j("himalayas", x["companyName"], x["title"], "; ".join(locs) if locs else "Worldwide", True,
                         x.get("applicationLink") or x.get("guid"), STAMP(x["pubDate"]), x.get("description"),
                         f"{x.get('currency', '')} {x.get('minSalary') or ''}-{x.get('maxSalary') or ''}".strip(" -") if x.get("minSalary") else ""))
        cursor = d.get("nextCursor")
        if not batch or not cursor or STAMP(batch[-1]["pubDate"]) < cutoff:
            break
    return out


def jobicy():
    out = []
    for geo in ("europe", "emea", "romania"):
        d = fj.get(f"https://jobicy.com/api/v2/remote-jobs?count=100&geo={geo}&industry=dev") or {}
        for x in d.get("jobs") or []:
            out.append(j("jobicy", x["companyName"], x["jobTitle"], x.get("jobGeo") or "", True, x["url"], x.get("pubDate"),
                         x.get("jobDescription")))
    return out


def weworkremotely():
    out = []
    for cat in ("remote-back-end-programming-jobs", "remote-full-stack-programming-jobs"):
        xml = fj.get(f"https://weworkremotely.com/categories/{cat}.rss", raw=True) or ""
        for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
            def tag(t):
                m = re.search(rf"<{t}>(.*?)</{t}>", item, re.S)
                return fj.text(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))) if m else ""
            title = tag("title")
            company, _, role = title.partition(": ")
            try:
                posted = dt.datetime.strptime(tag("pubDate"), "%a, %d %b %Y %H:%M:%S %z").isoformat()
            except ValueError:
                posted = ""
            out.append(j("weworkremotely", company, role or title, tag("region") or "Anywhere", True, tag("link"), posted,
                         tag("description")))
    return out


def workingnomads():
    d = fj.get("https://www.workingnomads.com/api/exposed_jobs/") or []
    return [j("workingnomads", x.get("company_name", "?"), x.get("title", ""), x.get("location") or "Anywhere", True,
              x.get("url"), x.get("pub_date"), x.get("description")) for x in d
            if x.get("category_name") in ("Development", "Software Development", "Programming")]


def hackernews():
    """This month's (and last month's) "Ask HN: Who is hiring?" threads: remote roles open to Europe."""
    d = fj.get("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=6") or {}
    threads = [h["objectID"] for h in d.get("hits", []) if "who is hiring" in h.get("title", "").lower()][:2]
    out = []
    for tid in threads:
        t = fj.get(f"https://hn.algolia.com/api/v1/items/{tid}") or {}
        for c in t.get("children") or []:
            raw = c.get("text") or ""
            body = fj.text(raw)
            first = body.split("  ")[0][:300]
            if not re.search(r"remote", first, re.I) or not re.search(r"europe|\beu\b|emea|worldwide|anywhere|global|romania|\bcet\b", first, re.I):
                continue
            parts = [p.strip() for p in first.split("|")]
            role = next((p for p in parts[1:] if fj.ROLE.search(p)), "")
            if not role:
                continue
            url = (re.search(r'href="([^"]+)"', raw) or [None, ""])[1].replace("&#x2F;", "/").replace("&amp;", "&")
            x = j("hackernews", parts[0][:60], role[:120], "Remote (" + " / ".join(p for p in parts if re.search("remote", p, re.I))[:100] + ")",
                  True, f"https://news.ycombinator.com/item?id={c['id']}", c.get("created_at"), body)
            x["apply_link"] = url
            out.append(x)
    return out


def smartrecruiters(slug):
    d = fj.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100")
    if d is None:
        return None
    out = []
    for x in d.get("content") or []:
        loc = x.get("location") or {}
        where = ", ".join(filter(None, (loc.get("city"), (loc.get("country") or "").upper())))
        remote = bool(loc.get("remote"))
        title = x.get("name", "")
        body = ""
        country = (loc.get("country") or "").lower()
        if fj.ROLE.search(title) and not fj.SKIP_ROLE.search(title) and (country == "ro" or remote):
            det = fj.get(x["ref"]) or {}
            secs = (det.get("jobAd") or {}).get("sections") or {}
            body = " ".join(fj.text((v or {}).get("text")) for v in secs.values() if isinstance(v, dict))
        if country == "ro" and not remote:
            where += " (Romania)"
        out.append(j("smartrecruiters", (x.get("company") or {}).get("name") or slug, title, where.replace("RO", "Romania"), remote,
                     f"https://jobs.smartrecruiters.com/{slug}/{x['id']}", x.get("releasedDate"), body))
    return out


def recruitee(slug):
    d = fj.get(f"https://{slug}.recruitee.com/api/offers/")
    if d is None:
        return None
    return [j("recruitee", x.get("company_name") or slug, x.get("title", ""),
              ", ".join(filter(None, (x.get("city"), x.get("country")))), bool(x.get("remote")), x.get("careers_url"),
              x.get("published_at") or x.get("created_at"), (x.get("description") or "") + " " + (x.get("requirements") or ""))
            for x in d.get("offers") or []]


def _rfc822(s):
    try:
        return dt.datetime.strptime(s.strip(), "%a, %d %b %Y %H:%M:%S %z").isoformat()
    except ValueError:
        return ""


def teamtailor(slug):
    """Teamtailor career sites publish an RSS feed with remote status and office locations."""
    xml = fj.get(f"https://{slug}.teamtailor.com/jobs.rss", raw=True)
    if not xml or "<rss" not in xml[:500]:
        return None
    company = fj.text((re.search(r"<channel>\s*<title>(.*?)</title>", xml, re.S) or [None, slug])[1]) or slug
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        def tag(t, s=item):
            m = re.search(rf"<{t}>(.*?)</{t}>", s, re.S)
            return fj.text(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))) if m else ""
        places = [", ".join(filter(None, (tag("tt:city", loc), tag("tt:country", loc))))
                  for loc in re.findall(r"<tt:location>(.*?)</tt:location>", item, re.S)]
        remote = tag("remoteStatus") == "fully"
        where = "; ".join(p for p in places if p) or ("Remote" if remote else "")
        out.append(j("teamtailor", company, tag("title"), where, remote, tag("link"), _rfc822(tag("pubDate")),
                     (re.search(r"<description>(.*?)</description>", item, re.S) or [None, ""])[1]))
    return out


def personio(slug):
    """Personio career pages publish every open position as XML."""
    for host in (f"{slug}.jobs.personio.de", f"{slug}.jobs.personio.com"):
        xml = fj.get(f"https://{host}/xml?language=en", raw=True)
        if xml and "<workzag-jobs" in xml[:500]:
            break
    else:
        return None
    out = []
    for p in re.findall(r"<position>(.*?)</position>", xml, re.S):
        def tag(t):
            m = re.search(rf"<{t}>(.*?)</{t}>", p, re.S)
            return re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)).strip() if m else ""
        offices = [fj.text(o) for o in re.findall(r"<office>(.*?)</office>", p, re.S)]
        where = "; ".join(dict.fromkeys(o for o in offices if o))
        remote = bool(re.search(r"remote|home[- ]?office|anywhere", where, re.I))
        body = tag("jobDescriptionCombined") or " ".join(re.findall(r"<value>(.*?)</value>", p, re.S))
        body = re.sub(r"<!\[CDATA\[|\]\]>", "", body)
        out.append(j("personio", fj.text(tag("subcompany")) or slug, fj.text(tag("name")), where, remote,
                     f"https://{host}/job/{tag('id')}", tag("createdAt"), body))
    return out


ATS_SOURCES = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters", "recruitee", "teamtailor", "personio")


def remember_companies(con, jobs):
    """Store companies from the job boards that have any job open to Romania/EU, so discover.py can find their own boards."""
    seen = {}
    for x in jobs:
        name = (x.get("company") or "").strip()
        if x["src"] not in ATS_SOURCES and name and name != "(see posting)" and len(name) < 80 and place_ok(x):
            seen.setdefault(name, x["src"])
    con.executemany("INSERT INTO companies_seen(name, source, seen_at) VALUES (?,?,?) "
                    "ON CONFLICT(name) DO UPDATE SET seen_at=excluded.seen_at", [(n, s, now()) for n, s in seen.items()])
    return len(seen)


# ---------- Romanian job boards ----------
RO_TERMS = ["python", "react", "full stack", "software developer", "junior developer", "javascript", "django", "typescript"]


def bestjobs():
    """BestJobs search pages embed their results as JSON (Next.js). Timișoara jobs plus remote jobs anywhere in Romania."""
    out, seen = [], set()
    for city in ("locuri-de-munca-in-timisoara", "locuri-de-munca"):
        for term in RO_TERMS:
            h = fj.get(f"https://www.bestjobs.eu/{city}/{urllib.parse.quote(term)}", raw=True) or ""
            time.sleep(1)
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
            if not m:
                continue
            try:
                items = json.loads(m.group(1))["props"]["pageProps"]["jobListCardsFromServer"]["items"]
            except (KeyError, TypeError, ValueError):
                continue
            for x in items:
                if x["id"] in seen:
                    continue
                seen.add(x["id"])
                locs = "; ".join(l.get("name", "") for l in x.get("locations") or [])
                remote = x.get("workMode") == "remote"
                loc = (locs + " (Remote, Romania)") if remote else f"{locs} ({x.get('workMode', '')})"
                job_ = j("bestjobs", x.get("companyName") or "?", x["title"], loc, remote,
                         f"https://www.bestjobs.eu/loc-de-munca/{x['slug']}", dt.date.today().isoformat(), "",
                         x.get("salary") or x.get("estimatedSalary") or "")
                job_["apply_link"] = x.get("ownApplyUrl") or ""
                job_["applicants"] = int(x.get("applications") or 0)
                out.append(job_)
    return out


def hipo():
    out = []
    pages = ["https://www.hipo.ro/locuri-de-munca/cautajob/IT-Software/Timisoara"] + [
        f"https://www.hipo.ro/locuri-de-munca/cautajob/IT-Software/Toate-Orasele/{t.replace(' ', '-')}" for t in ("python", "react", "remote")]
    for url in pages:
        h = fj.get(url, raw=True) or ""
        time.sleep(1)
        for b in h.split('<div class="job-item')[1:]:
            title = re.search(r'class="job-title" href="([^"]+)"[^>]*>\s*<h5[^>]*>(.*?)</h5>', b, re.S) or \
                re.search(r'title="[^"]*" class="job-title" href="([^"]+)">\s*<h5[^>]*>(.*?)</h5>', b, re.S)
            if not title:
                continue
            company = fj.text((re.search(r'company-name">\s*<span>(.*?)</span>', b, re.S) or [None, "?"])[1])
            date = (re.search(r"(\d{2})-(\d{2})-(\d{4})", b))
            loc = fj.text((re.search(r'fa-map-marker-alt[^>]*></i>(.*?)</span>', b, re.S) or [None, ""])[1])
            remote = bool(re.search(r"remote", loc + title.group(2), re.I))
            out.append(j("hipo", company, fj.text(title.group(2)), loc + (" (Remote, Romania)" if remote else ""), remote,
                         "https://www.hipo.ro" + title.group(1),
                         f"{date.group(3)}-{date.group(2)}-{date.group(1)}" if date else dt.date.today().isoformat(), ""))
    return out


def ejobs():
    """eJobs allows its RSS feed (titles and links only; job pages are bot-protected, so the apply run reads them in Chrome)."""
    xml = fj.get("https://www.ejobs.ro/rss-listings.xml", raw=True) or ""
    out = []
    for link, pub, title in re.findall(r"<item><link>(.*?)</link><pubDate>(.*?)</pubDate><title>(.*?)</title>", xml):
        title = fj.text(title)
        if not fj.ROLE.search(title) or fj.SKIP_ROLE.search(title):
            continue
        if re.search(r"[–-]\s*(Colombia|Brazil|Turkey|Poland|Spain|Mexico|India|Argentina|Germany|France|Portugal)\b", title):
            continue  # agency posts tagged to another country
        try:
            posted = dt.datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %z").isoformat()
        except ValueError:
            posted = ""
        x = j("ejobs", "(see posting)", title, "Romania (eJobs; check location)", True, link, posted, "")
        x["unread"] = True
        out.append(x)
    return out


# ---------- LinkedIn public guest search ----------
LI_SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"


def linkedin(hours):
    """Remote jobs in Romania or the EU, plus any job in Timișoara, posted in the last `hours`."""
    cards = {}
    eu_terms = ["python developer", "full stack developer", "junior software engineer", "react typescript developer",
                "django developer", "backend engineer python"]
    searches = [(dict(location="Romania", geoId="106670623", f_WT="2"), SEARCH_TERMS),  # remote, Romania
                (dict(location="Timisoara, Timis, Romania"), SEARCH_TERMS),  # any workplace type, Timișoara
                (dict(location="European Union", geoId="91000000", f_WT="2"), eu_terms)]  # remote, anywhere in the EU
    # 9 Dec audit: Easy Apply got 0 replies from 20, so no Easy-Apply-only searches any more.
    # Local employers on the watchlist: one search each, last 7 days (already-seen jobs are dropped later).
    searches.append((dict(location="Timisoara, Timis, Romania", window=7 * 24), WATCHLIST))
    for s, terms in searches:
        s = dict(s)
        window = s.pop("window", hours)
        for kw in terms:
            for start in (0, 25):
                q = dict(keywords=kw, f_TPR=f"r{window * 3600}", start=start, **s)
                h = fj.get(LI_SEARCH + urllib.parse.urlencode(q), raw=True)
                time.sleep(1.5)
                if not h:
                    break
                found = 0
                for li in re.findall(r"<li>(.*?)</li>", h, re.S):
                    m = re.search(r"jobPosting:(\d+)", li)
                    if not m:
                        continue
                    found += 1
                    g = lambda pat: fj.text((re.search(pat, li, re.S) or [None, ""])[1])  # noqa: E731
                    loc = g(r'job-search-card__location">(.*?)<')
                    remote = s.get("f_WT") == "2"
                    cards.setdefault(m.group(1), dict(
                        id=m.group(1), title=g(r'base-search-card__title">(.*?)<'),
                        company=g(r'base-search-card__subtitle">.*?>(.*?)<') or g(r'base-search-card__subtitle">(.*?)<'),
                        location=(loc + " (Remote)") if remote else loc, remote=remote,
                        posted=(re.search(r'datetime="([\d-]+)"', li) or [None, ""])[1],
                        easy=s.get("f_AL") == "true" or bool(re.search(r"easy apply", li, re.I))))
                    if s.get("f_AL") == "true":
                        cards[m.group(1)]["easy"] = True
                if found < 25:
                    break
    out = []
    for c in cards.values():
        if not fj.ROLE.search(c["title"]) or fj.SKIP_ROLE.search(c["title"]):
            continue
        h = fj.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{c['id']}", raw=True) or ""
        time.sleep(1.5)
        body = (re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', h, re.S) or [None, ""])[1]
        x = j("linkedin", c["company"], c["title"], c["location"], c["remote"], f"https://www.linkedin.com/jobs/view/{c['id']}/",
              c["posted"], body)
        x["easy"] = c["easy"] or "easy apply" in h.lower()
        out.append(x)
    return out


# ---------- filtering ----------
BROAD_STACK = re.compile(r"python|django|fastapi|flask|react|typescript|javascript|node\.?js|\baws\b", re.I)


def place_ok(x):
    loc = x["location"] or ""
    return bool(fj.CITY.search(loc) or (x["remote"] and re.search("romania", loc, re.I)) or (x["remote"] and fj.OPEN_REGION.search(loc)))


NOT_HERE = r"(?:the )?(?:US|U\.S\.|USA|United States|Canada|Americas|LATAM|Latin America|UK|United Kingdom|India|Australia|Brazil|Mexico|Germany|Netherlands|Spain|Portugal|Poland|France|Ireland|Israel|Switzerland|Austria|Sweden|Denmark|Norway|Finland|Estonia|Lithuania|Latvia|Czech(?:ia| Republic)?|Hungary|Bulgaria|Serbia|Croatia|Greece|Italy|Belgium|Ukraine)"
RESIDENCY = re.compile(
    r"(?:must|need to|required to|should|only)\s+(?:be\s+)?(?:currently\s+)?(?:based|located|residing|living|reside|live)\s+in\s+" + NOT_HERE
    + r"|(?:candidates|applicants)\s+(?:based|located)\s+in\s+" + NOT_HERE + r"\s+only"
    + r"|\b(?:US|USA|U\.S\.|UK|Canada)[- ]only\b|authori[sz]ed to work in the (?:US|U\.S\.|United States)|U\.S\. citizens?hip"
    + r"|security clearance", re.I)
OFFICE_ELSEWHERE = re.compile(r"(?:hybrid|on[- ]?site|office)[^.]{0,80}\b(?:Bucharest|Bucure[sș]ti|Cluj|Ia[sș]i|Bra[sș]ov|Sibiu|Craiova|Oradea|Constan[tț]a)\b"
                              r"|\b(?:Bucharest|Bucure[sș]ti|Cluj|Ia[sș]i|Bra[sș]ov|Sibiu|Craiova|Oradea)\b[^.]{0,60}(?:hybrid|office|on[- ]?site)", re.I)
LANGUAGE = re.compile(r"(?:fluent|fluency|native|proficien\w*|business[- ]level|C1|B2)[^.]{0,30}\b(?:German|French|Dutch|Polish|Spanish|Italian|Portuguese|Czech|Hungarian|Swedish|Danish|Finnish|Norwegian|Greek|Hebrew|Japanese)\b"
                      r"|\b(?:German|French|Dutch|Polish|Spanish|Italian|Portuguese|Hungarian|Swedish|Danish)\b[^.]{0,25}(?:C1|B2|fluent|native|required|mandatory|is a must)", re.I)
JUNIOR = re.compile(r"\bjunior\b|\bgraduate\b|entry[- ]level|\bassociate\b|early[- ]career|new grad|\b[0-2]\+?\s*(?:years|yrs)|\bintermediate\b", re.I)
MID_TITLE = re.compile(r"\bmid\b|mid[- ]level|\bregular\b|\bII\b|\b2\b", re.I)
SCORE_STACK = {"python": 10, "django": 8, "react": 8, "typescript": 8, "aws": 6, "fastapi": 6, "postgres": 4, "javascript": 3,
               "celery": 3, "redis": 2, "terraform": 3, "webrtc": 4, "llm": 4, "openai": 4, "rag": 3, "react native": 4}


ELIGIBLE = re.compile(r"\bromania\b|\bemea\b|\beurope(an)?\b|\b(eu|eea)\b|\bcet\b|\bcee\b|eastern europe|anywhere in (the )?(eu|europe)", re.I)
WATCHLIST_FILE = Path(__file__).resolve().parent.parent / "watchlist.json"
WATCHLIST = json.loads(WATCHLIST_FILE.read_text())["companies"] if WATCHLIST_FILE.exists() else []
_WATCH = {re.sub(r"\W", "", w.lower()) for w in WATCHLIST}


def on_watchlist(company):
    c = re.sub(r"\W", "", (company or "").lower())
    return len(c) >= 4 and any(w in c or c in w for w in _WATCH if len(w) >= 4)


def score(x):
    """0-100: how likely an interview is. Stack overlap, seniority fit, location certainty, competition."""
    body, title = (x.get("body") or "").lower(), x["role"]
    pts = min(40, sum(w for k, w in SCORE_STACK.items() if re.search(rf"\b{re.escape(k)}\b", body + " " + title.lower())))
    if not body:
        pts += 5  # unread posting (eJobs/Hipo/BestJobs): the title alone says little
    if JUNIOR.search(title) or JUNIOR.search(body[:3000]):
        pts += 15
    if MID_TITLE.search(title):
        pts -= 5
    y = x.get("years") or 0
    pts += 12 if 0 < y <= 2 else 6 if y == 0 else 0
    loc = x.get("location") or ""
    pts += 15 if re.search(r"timi[sșş]oara", loc, re.I) else 12 if re.search("romania", loc, re.I) else 5
    n = x.get("applicants")
    if n is not None:
        pts += 8 if n < 25 else 3 if n < 100 else -5
    if x.get("easy"):
        pts -= 3  # LinkedIn Easy Apply: 0 replies from 20 (audit, 9 Dec 2026)
    if x["src"] in ATS_SOURCES:
        pts += 8  # direct company boards: fresher, read by humans
    if x["remote"] and ELIGIBLE.search(body):
        pts += 6  # says Romania/EU/EMEA can apply: fewer location rejections
    if on_watchlist(x.get("company")):
        pts += 10  # Timișoara employer: local candidates do best
    return max(0, min(100, pts))


NOT_ABOUT_YOU = re.compile(r"\b(?:with|alongside|from|around|among|by|our|collaborat\w*|whether|teams? of|stand out through|support of)\b[^.]{0,45}$", re.I)
# Companies whose forms always need Andrei himself: go straight to "Needs you" if the fit is good, else skip
ANDREI_ONLY = {}  # 9 Dec: Andrei asked for "own words" forms (Canonical) to be answered too, short and informal


def senior_hit(body):
    """True if the posting asks for a senior person, ignoring phrases like 'learn from senior engineers'."""
    return any(not NOT_ABOUT_YOU.search(body[max(0, m.start() - 60):m.start()]) for m in fj.SENIOR_TEXT.finditer(body))


# Titles alone (eJobs, Hipo, BestJobs have no description here) must clearly be a software role
DEV_TITLE = re.compile(r"software|developer|programmer|programator|dezvoltator|full[- ]?stack|back[- ]?end|front[- ]?end|"
                       r"python|django|react|typescript|javascript|node|web (developer|engineer)|ai engineer|llm|"
                       r"cloud (engineer|developer)|automation (engineer|developer)|integration engineer|platform engineer", re.I)
NOT_DEV_TITLE = re.compile(r"business developer|business development|account developer|low[- ]code|student|digital design|"
                           r"\bpam\b|\bdrm\b|\bhr\b|\bsoc\b|ground|measurement|field service|heavy equipment|packaging|"
                           r"robotics|materials|analyst|expat|mlops", re.I)
FOREIGN_TAG = re.compile(r"[–—-]\s*(?!Romania|Rom[aâ]nia|Timi)[A-Z][a-z]+(?: [A-Z][a-z]+)?\s*$|Warszawa|Polska|\(m/v/x\)", re.I)


def judge(x):
    """None if not relevant at all; otherwise (state, reason)."""
    if not fj.ROLE.search(x["role"]) or fj.SKIP_ROLE.search(x["role"]) or not place_ok(x):
        return None
    if not x["body"] and (not DEV_TITLE.search(x["role"]) or NOT_DEV_TITLE.search(x["role"]) or FOREIGN_TAG.search(x["role"])):
        return None
    body = x["body"] or ""
    years = [int(y) for y in fj.YEARS.findall(body) if int(y) <= 12]
    x["years"] = max(years or [0])
    x["stack"] = ", ".join(sorted({s.lower() for s in fj.STACK.findall(body)}))
    x["score"] = score(x)
    if x["years"] > fj.MAX_YEARS:
        return "skipped", f"asks for {x['years']}+ years"
    if senior_hit(body):
        return "skipped", "description reads senior"
    if body and not BROAD_STACK.search(body):
        return "skipped", "no Python/React/TypeScript in the description"
    m = RESIDENCY.search(body)
    if m:
        return "skipped", f"location restricted: \"{m.group(0)[:80]}\""
    m = OFFICE_ELSEWHERE.search(body)
    if m and not fj.CITY.search(body):
        return "skipped", f"office outside Timișoara: \"{m.group(0)[:80]}\""
    m = LANGUAGE.search(body)
    if m:
        return "skipped", f"needs another language: \"{m.group(0)[:60]}\""
    if x["score"] < 20:
        return "skipped", f"weak match (score {x['score']})"
    special = ANDREI_ONLY.get((x["company"] or "").strip().lower())
    if special:
        return ("needs_you", special) if x["score"] >= 30 else ("skipped", special + "; weak match")
    return "fit", ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=int)
    a = ap.parse_args()
    con = connect()
    hours = a.hours or int(setting(con, "lookback_hours"))
    sources = json.loads(setting(con, "sources"))
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).isoformat()
    cutoff_day = cutoff[:10]

    tasks = {}
    with cf.ThreadPoolExecutor(16) as ex:
        if sources.get("ats_boards", True):
            boards = json.loads((HERE.parent / "companies.json").read_text())
            feeds = dict(greenhouse=fj.greenhouse, lever=fj.lever, ashby=fj.ashby, workable=fj.workable,
                         smartrecruiters=smartrecruiters, recruitee=recruitee, teamtailor=teamtailor, personio=personio)
            tasks.update({ex.submit(feeds[k], s): f"{k}:{s}" for k, names in boards.items() if k in feeds for s in names})
        simple = dict(remotive=remotive, remoteok=remoteok, jobicy=jobicy, weworkremotely=weworkremotely,
                      workingnomads=workingnomads, bestjobs=bestjobs, hipo=hipo, ejobs=ejobs, hackernews=hackernews)
        for name, fn in simple.items():
            if sources.get(name, True):
                tasks[ex.submit(fn)] = name
        for name, fn in (("arbeitnow", arbeitnow), ("himalayas", himalayas)):
            if sources.get(name, True):
                tasks[ex.submit(fn, cutoff)] = name
        if sources.get("linkedin", True):
            tasks[ex.submit(linkedin, hours)] = "linkedin"
        if sources.get("workable_search", True):
            tasks[ex.submit(lambda: sum((fj.workable_search(q) for q in ("python", "full stack", "software engineer", "backend")), []))] = "workable_search"
        jobs, per_source, errors = [], {}, []
        for t in cf.as_completed(tasks):
            name = tasks[t].split(":")[0]
            try:
                got = t.result() or []
            except Exception as e:  # one broken feed must not stop the run
                errors.append(f"{tasks[t]}: {e}")
                got = []
            per_source[name] = per_source.get(name, 0) + len(got)
            jobs += got

    remember_companies(con, jobs)
    links, keys = known(con)
    added = {"fit": 0, "skipped": 0, "needs_you": 0}
    for x in jobs:
        posted = (x.get("posted") or "")
        if posted[:10] < cutoff_day:
            continue
        link = x.get("link") or ""
        k = job_key(x["company"], x["role"]) if x["company"] != "(see posting)" else job_key(link, "")
        if k in keys or norm_link(link) in links:
            continue
        verdict = judge(x)
        if not verdict:
            continue
        state, reason = verdict
        if state == "fit" and x["src"] in ("greenhouse", "workable", "ashby", "lever"):
            x = fj.grade(x)
        src = "linkedin_easy_apply" if x["src"] == "linkedin" and x.get("easy") else x["src"]
        con.execute(
            "INSERT OR IGNORE INTO jobs(key, source, company, role, location, remote, link, apply_link, posted, salary, years, "
            "stack, body, form, questions, state, reason, score, applicants, found_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (k, src, x["company"], x["role"], x["location"], int(bool(x["remote"])), link, x.get("apply_link") or "", posted[:10],
             x.get("salary") or "", x.get("years"), x.get("stack"), (x.get("body") or "")[:20000], x.get("form", ""),
             x.get("questions", ""), state, reason, x.get("score", 0), x.get("applicants"), now(), now()))
        keys.add(k)
        links.add(norm_link(link))
        added[state] += 1
    con.commit()
    msg = (f"Looked at {len(jobs)} jobs from {len(per_source)} sources (last {hours} h): {added['fit']} fit, "
           f"{added['skipped']} skipped. Per source: " + ", ".join(f"{k} {v}" for k, v in sorted(per_source.items())))
    if fj.WORKABLE["blocked"]:
        msg += ". Workable rate-limited, so its jobs are incomplete"
    if errors:
        msg += f". {len(errors)} feeds errored: " + "; ".join(errors[:5])
    log_event(con, "finder", msg)
    print(msg)


if __name__ == "__main__":
    main()
