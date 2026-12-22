#!/usr/bin/env python3
"""Build the CV variants in cv/ from one set of facts, in the look of the Claude Design CV.

Every variant uses the same true facts as AndreiNeagoe-CV-EU.pdf, only reordered and re-focused for a kind of role.
Edit FACTS or VARIANTS here, then run:  python3 app/cv_build.py
The apply run may use the variants only once Andrei sets cv_variants=1 (Settings page or `jobsctl setting cv_variants 1`).
"""
import html
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CONTACT = [("+40 768 417 819", ""), ("neagoeandrei23@gmail.com", "mailto:neagoeandrei23@gmail.com"), ("Timișoara, Romania", ""),
           ("EU right to work", ""), ("Remote or hybrid", ""),
           ("LinkedIn", "https://www.linkedin.com/in/andrei-neagoe-29a937256/"), ("GitHub", "https://github.com/andreineagoe23"),
           ("Portfolio", "https://neagoeandrei.com")]

# Bullets by id, so each variant can choose the order. Every claim is backed by Andrei's Framestore Jira tickets
# (see cv/facts.md) or the Garzoni repo; numbers he supplied that no ticket shows are marked in facts.md.
FS = {
    "links": "Built the Python back-end for Public Links, Framestore's client media share pages: Lambdas chained with Step Functions behind API Gateway, PostgreSQL and presigned S3, all in Terraform. Deployed to production in November 2026.",
    "speed": "Cut Public Links load times by 80% (0.8 s to 0.16 s) with a shared Memcached cache that is purged on every edit, and "
             "cold starts from about 19 s to about 5 s by right-sizing Lambda memory and adding a scheduled warmer.",
    "stats": "Secured the public API: retired a legacy stats endpoint that exposed link tokens and client IPs without login, and added a WAF allow-list rule that blocks scanner traffic the managed rules missed.",
    "waf": "Hardened the public API's AWS WAF in Terraform: a route allow-list rule now blocks the scanner traffic that slipped "
           "past the managed rules (388 requests in 4 days), with alarms and dashboards.",
    "feedback": "Built the React client review page for Public Links: frame-accurate video player, canvas drawing tools, comment "
                "markers on the timeline, and frame grabs uploaded straight to S3 through presigned URLs.",
    "framecast": "Sole developer on Framecast, the studio's WebRTC video review app: shipped six releases, including automatic "
                 "reconnection, HD screen sharing (it was capped at 480×200) and live multi-user cursors.",
    "sentry": "Made errors visible again in Sentry: Framecast was reporting every handled error as a crash (206,000 events from "
              "481 users), and 96% of the front-web project's events were being dropped. Fixed both at the source.",
    "incident": "Traced a 32-hour studio-wide Framecast slowdown to a hidden 1,020-connection limit on the Janus media server. "
                "Raising it to 4,080 resolved the incident.",
    "rabbit": "Stabilised the RabbitMQ Events Bus that links Framestore's internal apps: moved message handling off the I/O "
              "thread to stop dropped connections, and gave each service its own broker user and credentials.",
    "proxy": "Built a read-only Nginx gateway, approved by the security board, that lets the secure VFX network query Jira's API: "
             "method and path allow-lists, masked-token audit logs and rate limiting, deployed with Ansible.",
    "features": "Shipped features and tests across internal Python and React apps, including admin impersonation with a full "
                "audit trail in Filestore, and moved legacy services from Python 2 and CentOS 7 to Python 3, Docker and EL9.",
    "elk": "Defined Elasticsearch index lifecycle policies (hot, warm, cold, delete) in the Logstash pipelines of 5 products, "
           "and downsized the hot tier to cut cost.",
    "migrate": "Migrated legacy services from CentOS 7 and Python 2 to EL9 and Python 3 in Docker containers with healthchecks, "
               "and took Filestore through a monorepo merge, its production migration and a deployment into a new secure network zone.",
    "observe": "Set the monitoring standard for 5 production AWS Lambdas: structured logs, X-Ray tracing, alarms that reach people "
               "and per-environment dashboards. Found workflow logs that stored client names with no retention, and fixed them.",
    "rabbit_ops": "Ran and hardened the RabbitMQ Events Bus linking the studio's apps: replaced a blocking HTTP auth fallback with "
                  "per-service broker users and hashed tokens, fixed a cleanup job that had never deleted anything (13.9M stale "
                  "MongoDB documents) and closed MongoDB, which was listening on all interfaces.",
}
GZ = {
    "stack": "Built a pnpm monorepo: Django REST and PostgreSQL API, React web app and Expo React Native app (live on iOS and Android) sharing one TypeScript core. Over 1,000 commits.",
    "ai": "Built an AI tutor on the OpenAI API with tool calling over each learner's progress and lessons, voice and vision. "
          "Its hybrid RAG in production (pgvector HNSW plus Postgres full-text, fused with RRF) cut search time from 58 ms to 5 ms "
          "at 0.94 recall@5 on a 52-query test set.",
    "stack_i": "Built a pnpm monorepo: Django REST API on PostgreSQL 17 (pgvector) with Redis and Celery workers, a React web "
               "app and an Expo React Native app live on iOS and Android, sharing one TypeScript core. Over 1,000 commits.",
    "deploy": "Deploys and runs it on Railway, Vercel and Cloudinary, with Sentry monitoring, exact-pinned dependencies, and "
              "pip-audit and pnpm audit in CI.",
    "cost": "Handles paid plans through RevenueCat and Stripe, and caps AI cost with per-plan daily quotas and a Redis per-user "
            "token budget.",
    "ops": "Runs in production with paid plans (RevenueCat, Stripe), Redis-backed per-user AI token budgets to cap cost, Celery and Sentry.",
}
SKILLS = {
    "lang": ("Languages", "Python, TypeScript, JavaScript, SQL"),
    "back": ("Back-end", "Django, Django REST Framework, FastAPI, Flask, REST APIs, GraphQL, Celery"),
    "front": ("Front-end and mobile", "React, React Native (Expo), Tailwind CSS, WebRTC"),
    "data": ("Data and messaging", "PostgreSQL (pgvector), DynamoDB, MongoDB, Redis, Memcached, RabbitMQ, Elasticsearch"),
    "cloud": ("Cloud and DevOps", "AWS (Lambda, Step Functions, API Gateway, S3, CloudFront, WAF), Terraform, Docker, Ansible, "
                                  "Nginx, GitLab CI, GitHub Actions"),
    "ai": ("AI and testing", "OpenAI API, Claude API, RAG, Pytest, Jest, Sentry"),
    "infra": ("Infrastructure", "Linux (EL9, CentOS), Docker, Nginx, Ansible, Terraform, GitLab CI, GitHub Actions"),
    "db": ("Databases and logs", "SQL, PostgreSQL, MongoDB, DynamoDB, Redis, Memcached, Elasticsearch, Logstash"),
    "code": ("Programming and media", "Python, SQL, TypeScript, JavaScript, WebRTC (Janus media server)"),
    "msg": ("Messaging and workers", "RabbitMQ, Celery"),
    "mon": ("Monitoring and security", "AWS X-Ray, alarms and dashboards, Sentry, structured logging, audit logs, AWS WAF, access allow-lists"),
    "spoken": ("Languages spoken", "English (proficient), Romanian (native)"),
}

VARIANTS = {
    "AndreiNeagoe-CV-Infrastructure.pdf": dict(
        page="Infrastructure", headline="Software Engineer (Linux, Databases, Infrastructure)",
        summary="Software engineer from Framestore's Production Tools team, keeping a VFX studio's internal and client-facing "
                "services running and secure: Linux and Docker migrations, Elasticsearch and Logstash log lifecycle, RabbitMQ, "
                "Nginx and databases, with monitoring, audit logging and incident work. Also builds and runs Garzoni, a Django "
                "and PostgreSQL product live on web, iOS and Android.",
        skills=["infra", "db", "msg", "mon",
                ("cloud", "AWS (Lambda, Step Functions, API Gateway, S3, CloudFront, WAF)"),
                "code", "spoken"],
        fs_end="Dec 2026", contact_drop=["Remote or hybrid"],
        framestore=["migrate", "elk", "observe", "incident", "rabbit_ops", "proxy", "stats"],
        garzoni=["stack_i", "deploy", "ai", "cost"], projects_first=False, merge_intern=True, no_brixton=True),
    "AndreiNeagoe-CV-Backend.pdf": dict(
        page="Backend", headline="Software Engineer (Python, AWS, Back-end)",
        summary="Back-end software engineer with 1.5 years at Framestore and 290+ tickets delivered across a dozen internal "
                "services: a serverless AWS back-end for client-facing media sharing, Terraform-managed security for public "
                "endpoints, and RabbitMQ messaging between apps. Also built and runs Garzoni, a Django product live on web, "
                "iOS and Android.",
        skills=[("lang", "Python, SQL, TypeScript, JavaScript"), "back", "cloud", "data", "front", "ai", "spoken"],
        framestore=["links", "speed", "stats", "incident", "rabbit"],
        garzoni=["stack", "ops", "ai"], projects_first=False),
    "AndreiNeagoe-CV-Fullstack.pdf": dict(
        page="Full-stack", headline="Software Engineer (React, TypeScript, Python)",
        summary="Full-stack software engineer with 1.5 years at Framestore shipping Python and React apps: sole developer on "
                "the studio's WebRTC video review app and builder of the client-facing review page and its AWS back-end. "
                "Built Garzoni end to end: React web, React Native iOS/Android and a Django API sharing one TypeScript core.",
        skills=[("lang", "TypeScript, JavaScript, Python, SQL"), "front", "back", "cloud", "data", "ai", "spoken"],
        framestore=["framecast", "feedback", "links", "speed", "incident"],
        garzoni=["stack", "ai", "ops"], projects_first=False),
    "AndreiNeagoe-CV-AI.pdf": dict(
        page="AI", headline="Software Engineer (Python, LLM applications)",
        summary="Python software engineer building LLM-powered products. Built and runs Garzoni: an AI tutor with OpenAI "
                "tool calling over each learner's data, hybrid pgvector retrieval (5 ms searches) in production, voice and "
                "vision, and per-user token budgets to control cost. 1.5 years at Framestore building Python back-ends on AWS and real-time React apps.",
        skills=[("ai", "OpenAI API (tool calling, embeddings, speech, vision), Claude API, RAG (pgvector, hybrid search, retrieval evals), Pytest, Jest, Sentry"), "lang",
                "back", "cloud", "data", "front", "spoken"],
        framestore=["links", "speed", "framecast", "stats"],
        garzoni=["ai", "ops", "stack"], projects_first=True),
}

# Romanian copy of the Infrastructure CV (SRI and other Romanian employers). Same facts, translated.
VARIANTS["AndreiNeagoe-CV-Infrastructura-RO.pdf"] = dict(
    VARIANTS["AndreiNeagoe-CV-Infrastructure.pdf"], page="Infrastructura RO", lang="ro",
    headline="Inginer software (Linux, baze de date, infrastructură)",
    contact=[("+40 768 417 819", ""), ("neagoeandrei23@gmail.com", "mailto:neagoeandrei23@gmail.com"), ("Timișoara, România", ""),
             ("LinkedIn", "https://www.linkedin.com/in/andrei-neagoe-29a937256/"), ("GitHub", "https://github.com/andreineagoe23"),
             ("Portofoliu", "https://neagoeandrei.com")],
    fs_end="dec. 2026",
    t={"summary": "Profil", "skills": "Competențe", "experience": "Experiență profesională", "projects": "Proiecte",
       "education": "Educație", "fs_dates": "iul. 2025 – {end}",
       "gz_org": "Produs independent: aplicație de educație financiară cu AI", "gz_dates": "oct. 2024 – prezent",
       "degree": "Licență (BSc Hons) în Informatică, 2:1",
       "edu_note": "Program acreditat BCS. Cursuri de inginerie software, baze de date, dezvoltare web și rețele neuronale."},
    summary="Inginer software din echipa Production Tools a Framestore, unde am menținut funcționale și securizate serviciile "
            "interne și pentru clienți ale unui studio de efecte vizuale: migrări Linux și Docker, ciclul de viață al logurilor "
            "în Elasticsearch și Logstash, RabbitMQ, Nginx și baze de date, cu monitorizare, jurnale de audit și gestionarea "
            "incidentelor. Am construit și administrez Garzoni, un produs Django și PostgreSQL disponibil pe web, iOS și Android.",
    skill_rows=[
        ("Infrastructură", "Linux (EL9, CentOS), Docker, Nginx, Ansible, Terraform, GitLab CI, GitHub Actions"),
        ("Baze de date și loguri", "SQL, PostgreSQL, MongoDB, DynamoDB, Redis, Memcached, Elasticsearch, Logstash"),
        ("Mesagerie și procesare în fundal", "RabbitMQ, Celery"),
        ("Monitorizare și securitate", "AWS X-Ray, alarme, dashboard-uri, Sentry, logare structurată, jurnale de audit, AWS WAF"),
        ("Cloud și DevOps", "AWS (Lambda, Step Functions, API Gateway, S3, CloudFront, WAF)"),
        ("Programare și media", "Python, SQL, TypeScript, JavaScript, WebRTC (server media Janus)"),
        ("Limbi străine", "engleză (avansat, C1), română (nativ)")],
    fs_bullets=[
        "Am migrat servicii vechi de pe CentOS 7 și Python 2 pe EL9 și Python 3, în containere Docker cu healthcheck-uri, și am "
        "dus Filestore printr-o unificare într-un monorepo, migrarea în producție și instalarea într-o nouă zonă de rețea securizată.",
        "Am definit politici de ciclu de viață pentru indexurile Elasticsearch (hot, warm, cold, delete) în pipeline-urile Logstash "
        "ale celor 5 produse și am redus nivelul hot, pentru costuri mai mici.",
        "Am stabilit standardul de monitorizare pentru 5 funcții AWS Lambda din producție: loguri structurate, X-Ray, alarme "
        "și dashboard-uri pe fiecare mediu; am corectat loguri care stocau nume de clienți fără retenție.",
        "Am identificat cauza unei încetiniri de 32 de ore a aplicației Framecast, la nivelul întregului studio: o limită ascunsă "
        "de 1.020 de conexiuni pe serverul media Janus. Ridicarea ei la 4.080 a rezolvat incidentul.",
        "Am administrat și securizat RabbitMQ Events Bus: utilizatori de broker per serviciu și token-uri hash-uite în locul "
        "autentificării HTTP blocante, un job de curățare reparat (13,9 milioane de documente MongoDB învechite) și MongoDB "
        "închis, care asculta pe toate interfețele.",
        "Am construit un gateway Nginx read-only, aprobat de comitetul de securitate, pentru API-ul Jira din rețeaua VFX "
        "securizată: căi permise explicit, audit cu token-uri mascate, limitare de rată, instalat cu Ansible.",
        "Am securizat API-ul public: am retras un endpoint de statistici care expunea fără autentificare token-uri și IP-uri "
        "ale clienților și am adăugat o regulă WAF allow-list împotriva traficului de scanare.",
        "Am intrat printr-un internship de vară: am construit cursoare live pentru mai mulți utilizatori și adnotare în timp real "
        "pentru Framecast prin WebRTC (Janus DataChannels), lansate în producție, apoi am rămas ca Associate Software Developer."],
    gz_bullets=[
        "Am construit un monorepo pnpm: API Django REST pe PostgreSQL 17 (pgvector), Redis și Celery, aplicație web React și "
        "aplicație React Native live pe iOS și Android. Peste 1.000 de commit-uri.",
        "Îl instalez și îl administrez pe Railway, Vercel și Cloudinary, cu monitorizare Sentry, dependențe fixate la versiune "
        "exactă și pip-audit și pnpm audit în CI.",
        "Am construit un tutor AI pe API-ul OpenAI, cu tool calling pe progresul și lecțiile fiecărui utilizator, voce și "
        "viziune. Căutarea hibridă RAG din producție (pgvector HNSW plus full-text Postgres, combinate cu RRF) a redus timpul "
        "de căutare de la 58 ms la 5 ms, cu recall@5 de 0,94 pe un set de test de 52 de întrebări.",
        "Gestionez abonamentele plătite prin RevenueCat și Stripe și limitez costul AI cu cote zilnice pe plan și un buget de "
        "token-uri per utilizator în Redis."],
)


INTERN = ("Built real-time multi-user cursors and live annotation for Framecast over WebRTC (Janus DataChannels), shipped to "
          "production, plus a one-click control for clearing a room.")

INTERN_MERGED = ("Joined through a summer internship: built real-time multi-user cursors and live annotation "
                 "for Framecast over WebRTC (Janus DataChannels), shipped to production, then stayed on as Associate Software Developer.")

# Styles copied from the Claude Design project "CV Resume Creation", page "CV (Romania, EU)", so the variants look identical.
GREEN = "#1d5330"
H2 = ("font-family:Arial,Helvetica,sans-serif;font-size:8.6pt;font-weight:600;letter-spacing:0;text-transform:uppercase;"
      "color:#1d5330;margin:12px 0 0;padding-bottom:3px;border-bottom:0.75px solid #cfd5da")
ROW = "display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin:{m} 0 3px"
UL = "margin:0;padding-left:17px;list-style:disc;display:flex;flex-direction:column;gap:1px"
LINK = "color:inherit;border-bottom:1px solid rgba(29,83,48,0.35)"
SEP = '<span style="color:#c3c8ce">|</span>'


def e(s):
    return html.escape(s).replace(" s ", "&nbsp;s ").replace(" s,", "&nbsp;s,").replace(" s)", "&nbsp;s)")


def h2(t):
    return f'<h2 style="{H2}">{t}</h2>'


def job(title, org, url, when, bullets, first=False):
    org_html = f'<a href="{url}" style="{LINK}">{e(org)}</a>' if url else e(org)
    lis = "".join(f'<li style="text-wrap:pretty;display:list-item">{e(b)}</li>' for b in bullets)
    return (f'<div style="{ROW.format(m="6px" if first else "8px")}">'
            f'<div style="font-size:10.2pt;font-weight:700;color:#0f1216">{e(title)} '
            f'<span style="font-weight:500;color:#3d444c">| {org_html}</span></div>'
            f'<div style="font-size:8.8pt;color:#5a626b;white-space:nowrap">{e(when)}</div></div>'
            + (f'<ul style="{UL}">{lis}</ul>' if bullets else ""))


EN = {"summary": "Summary", "skills": "Skills", "experience": "Experience", "projects": "Projects", "education": "Education",
      "fs_dates": "Jul 2025 – {end}", "gz_org": "Independent product: AI-powered financial learning app", "gz_dates": "Oct 2024 – Present",
      "degree": "BSc (Hons) Computer Science, 2:1",
      "edu_note": "BCS-accredited. Coursework in software engineering, databases, web development and neural networks."}


def sheet(v):
    """The CV itself: one A4 sheet, inline styles only."""
    contact = SEP.join(
        f'<a href="{u}" style="{"color:#3d444c" if u.startswith("mailto") else "border-bottom:1px solid rgba(29,83,48,0.35)"}">{e(t)}</a>'
        if u else f"<span>{e(t)}</span>" for t, u in v.get("contact", CONTACT) if t not in v.get("contact_drop", []))
    t = dict(EN, **v.get("t", {}))  # section headings and fixed lines; a translated variant overrides them
    skills = []
    rows_ = v.get("skill_rows") or [(SKILLS[k][0], o or SKILLS[k][1]) for k, o in
                                    ((x if isinstance(x, tuple) else (x, None)) for x in v["skills"])]
    for label, text in rows_:
        skills.append(f'<p style="margin:0;text-wrap:pretty"><span style="font-weight:700;color:{GREEN}">{e(label)}:</span> {e(text)}</p>')
    if v.get("merge_intern"):  # one Framestore entry, the internship folded in
        framestore = job("Associate Software Developer", "Framestore", "https://www.framestore.com",
                         t["fs_dates"].format(end=v.get("fs_end", "Present")),
                         v.get("fs_bullets") or [FS[k] for k in v["framestore"]] + [INTERN_MERGED], first=True)
    else:
        framestore = (job("Associate Software Developer", "Framestore", "https://www.framestore.com", f"Sep 2025 – {v.get('fs_end', 'Present')}",
                          [FS[k] for k in v["framestore"]], first=True)
                      + job("Software Developer (Internship)", "Framestore", "https://www.framestore.com", "Jul 2025 – Aug 2025", [INTERN]))
    experience = (h2(t["experience"]) + framestore + ("" if v.get("no_brixton") else job("Data Automation", "Brixton Radio", "", "Sep 2024 – Nov 2024",
              ["Built a Python and GraphQL pipeline that collected 10,000+ event and promoter records, replacing brittle browser scrapers.",
               "Led three developers automating social media statistics into Google Sheets, improving reporting efficiency by 40%."])))
    projects = (h2(t["projects"]) + job("Garzoni", t["gz_org"], "https://garzoni.app",
                                        t["gz_dates"], v.get("gz_bullets") or [GZ[k] for k in v["garzoni"]], first=True))
    return (
        '<div style="box-sizing:border-box;padding:0.5in;background:#fff;font-family:Arial,Helvetica,sans-serif;color:#1a1d21;'
        'font-size:9.5pt;line-height:1.3;-webkit-font-smoothing:antialiased">'
        '<h1 style="font-family:Arial,Helvetica,sans-serif;font-size:26pt;font-weight:700;letter-spacing:0;margin:0 0 4px;'
        'color:#0f1216;text-align:center">Andrei Neagoe</h1>'
        f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:9pt;font-weight:500;letter-spacing:0;text-transform:uppercase;'
        f'color:{GREEN};margin-bottom:8px;text-align:center">{e(v["headline"])}</div>'
        '<div style="display:flex;justify-content:center;flex-wrap:nowrap;white-space:nowrap;gap:4px 5px;font-size:8.2pt;'
        f'color:#3d444c;padding-bottom:10px;border-bottom:1.5px solid {GREEN}">{contact}</div>'
        + h2(t["summary"]) + f'<p style="margin:6px 0 0;color:#2a3037;text-wrap:pretty">{e(v["summary"])}</p>'
        + h2(t["skills"]) + f'<div style="margin:6px 0 0;display:flex;flex-direction:column;gap:2px;color:#2a3037">{"".join(skills)}</div>'
        + (projects + experience if v["projects_first"] else experience + projects)
        + h2(t["education"])
        + f'<div style="{ROW.format(m="6px")}"><div style="font-size:10.1pt;font-weight:700;color:#0f1216">{e(t["degree"])} | '
          f'<span style="font-weight:500;color:#3d444c;white-space:nowrap"><a href="https://www.qmul.ac.uk/undergraduate/coursefinder/courses/2027/computer-science/" '
          f'style="{LINK}">Queen Mary University of London</a></span></div><div style="font-size:8.8pt;color:#5a626b;white-space:nowrap">2022 – 2025</div></div>'
        + f'<p style="margin:0;color:#2a3037;text-wrap:pretty">{e(t["edu_note"])}</p>'
        + "</div>")


def standalone(v):
    """For the PDF: the same sheet on a bare A4 page."""
    return (f"<!DOCTYPE html><html lang='{v.get('lang', 'en')}'><head><meta charset='utf-8'><title>Andrei Neagoe CV</title><style>@page{{size:A4;margin:0}}"
            "body{margin:0}a{color:#1d5330;text-decoration:none}</style></head><body>" + sheet(v) + "</body></html>")


def design_page(v):
    """A page for the Claude Design project, in the same wrapper as the existing CV pages."""
    ds = "_ds/garzoni-design-system-d5d9993e-01b4-4c51-a29d-13a60ba37dcf"
    return (f'<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>Andrei Neagoe CV</title>\n<script src="./support.js"></script>\n</head>\n<body>\n<x-dc>\n<helmet>\n'
            f'<link rel="stylesheet" href="{ds}/fonts/fonts.css">\n<link rel="stylesheet" href="{ds}/_ds_bundle.css">\n'
            f'<link rel="stylesheet" href="{ds}/styles.css">\n<script src="{ds}/_ds_bundle.js"></script>\n'
            '<script src="./doc-page.js"></script>\n<style>\ndoc-page:not(:defined){visibility:hidden}\n'
            'a{color:#1d5330;text-decoration:none}\na:hover{color:#123a21;text-decoration:underline}\n</style>\n</helmet>\n'
            '<doc-page size="a4">\n<section class="page" style="background:#fff">\n' + sheet(v)
            + '\n</section>\n</doc-page>\n</x-dc>\n</body>\n</html>\n')


def main():
    src = ROOT / "cv" / "src"
    src.mkdir(parents=True, exist_ok=True)
    for name, v in VARIANTS.items():
        page = src / name.replace(".pdf", ".html")
        page.write_text(standalone(v))
        design = ROOT / "cv" / "design" / "project" / f"Andrei Neagoe CV ({v['page']}).dc.html"
        design.parent.mkdir(parents=True, exist_ok=True)
        design.write_text(design_page(v))
        out = ROOT / "cv" / name
        with tempfile.TemporaryDirectory() as prof:  # separate profile, so the everyday Chrome isn't touched
            subprocess.run([CHROME, "--headless=new", f"--user-data-dir={prof}", "--no-pdf-header-footer", "--disable-gpu",
                            f"--print-to-pdf={out}", page.as_uri()], check=True, capture_output=True, timeout=120)
        print("wrote", out)


if __name__ == "__main__":
    main()
