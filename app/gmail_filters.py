#!/usr/bin/env python3
"""Write gmail_filters.xml: Gmail filters that file job emails under "Job Hunt/..." and skip the inbox.

Import once in Gmail: Settings > See all settings > Filters and Blocked Addresses > Import filters.
The hourly sweep (daily.py) catches what these miss, and gives each thread its right stage.
"""
from pathlib import Path
from xml.sax.saxutils import quoteattr

KEEP = ('-verify -verification -"verification code" -"confirm your email" -"confirm your account" '
        '-"reset your password" -"password reset" -"one-time" -OTP')  # Andrei must see these
CONTEXT = ('("your application" OR "your candidacy" OR "applying for" OR "applying to" OR "for applying" OR "you applied" '
           'OR "your interest in" OR "for the position" OR "for the role" OR "hiring process" OR "recruitment process")')
ATS = ("greenhouse.io OR greenhouse-mail.io OR ashbyhq.com OR lever.co OR myworkday.com OR workablemail.com OR workable.com "
       "OR teamtailor.com OR teamtailor-mail.com OR smartrecruiters.com OR rippling.com OR successfactors.com OR successfactors.eu "
       "OR personio.de OR personio.com OR recruitee.com OR manatal.com OR join.com OR breezy.hr OR bamboohr.com OR jobvite.com "
       "OR icims.com OR icims.eu OR pinpointhq.com OR jazzhr.com OR applytojob.com OR comeet.co OR homerun.co OR taleo.net "
       "OR avature.net OR eightfold.ai OR dover.com OR hibob.com OR workday.com")
REJECT = ('(unfortunately OR "not moving forward" OR "not be moving forward" OR "other candidates" OR "decided not to" '
          'OR "not to proceed" OR "decided to proceed with" OR "will not be progressing" OR "not been successful" '
          'OR "no longer under consideration" OR "position has been filled")')
TEST_FROM = ("hackerrank.com OR codility.com OR testgorilla.com OR codesignal.com OR coderbyte.com OR hirevue.com OR devskiller.com "
             "OR testdome.com OR alooba.com OR canditech.io OR hackerearth.com OR mettl.com OR karat.com OR qualified.io")
TEST_WORDS = 'subject:("coding challenge" OR assessment OR "technical test" OR "coding test" OR "take-home" OR "home assignment" OR hackerrank OR codility)'
# Subject only: confirmations often say "if selected for an interview" in the body.
INTERVIEW = 'subject:(interview OR "next steps" OR "schedule a call" OR "book a time" OR "pick a time" OR "invitation to" OR "intro call")'
ALERTS_FROM = ("jobalerts-noreply@linkedin.com OR indeed.com OR glassdoor.com OR wellfound.com OR angel.co OR bestjobs.eu OR ejobs.ro "
               "OR hipo.ro OR himalayas.app OR remotive.com OR remoteok.com OR weworkremotely.com OR workingnomads.com OR jobicy.com "
               "OR otta.com OR welcometothejungle.com OR arc.dev OR builtin.com OR stepstone.com OR jooble.org OR talent.com "
               "OR adzuna.com OR xing.com OR dice.com OR ziprecruiter.com OR jobgether.com OR remote.co OR flexjobs.com")

FILTERS = [  # (label, query). Gmail applies every matching filter, so the stage filters exclude each other.
    ("Job Hunt/Rejected", f"{REJECT} {CONTEXT} -newsletter {KEEP}"),
    ("Job Hunt/Assessment", f"from:({TEST_FROM}) {KEEP}"),
    ("Job Hunt/Assessment", f"{TEST_WORDS} {CONTEXT} -{REJECT} -from:({ALERTS_FROM}) {KEEP}"),
    ("Job Hunt/Interview", f"{INTERVIEW} {CONTEXT} -{REJECT} -from:({ALERTS_FROM}) -webinar -newsletter {KEEP}"),
    ("Job Hunt/Applied", f"from:({ATS}) -{REJECT} -{INTERVIEW} -{TEST_WORDS} {KEEP}"),
    ("Job Hunt/Applied", 'subject:("thank you for applying" OR "thanks for applying" OR "your application" OR "application received" '
                         'OR "we received your application" OR "application to" OR "application for" OR "candidatura" OR "aplicarea ta") '
                         f"-{REJECT} -{INTERVIEW} -{TEST_WORDS} {KEEP}"),
    ("Job Hunt/Job alerts", f'from:({ALERTS_FROM}) -"your application" -{REJECT} -{INTERVIEW} {KEEP}'),
    ("Job Hunt/Job alerts", f'from:linkedin.com subject:("job alert" OR "jobs for you" OR "new jobs" OR "is hiring" OR "jobs similar") {KEEP}'),
]


def entry(label, query):
    props = {"hasTheWord": query, "label": label, "shouldArchive": "true", "sizeOperator": "s_sl", "sizeUnit": "s_smb"}
    body = "\n".join(f"    <apps:property name='{k}' value={quoteattr(v)}/>" for k, v in props.items())
    return f"  <entry>\n    <category term='filter'></category>\n    <title>Mail Filter</title>\n    <content></content>\n{body}\n  </entry>"


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "gmail_filters.xml"
    out.write_text("<?xml version='1.0' encoding='UTF-8'?>\n"
                   "<feed xmlns='http://www.w3.org/2005/Atom' xmlns:apps='http://schemas.google.com/apps/2006'>\n"
                   "  <title>Mail Filters</title>\n" + "\n".join(entry(*f) for f in FILTERS) + "\n</feed>\n")
    print(f"wrote {out} ({len(FILTERS)} filters)")
