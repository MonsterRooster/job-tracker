#!/usr/bin/env python3
"""Job tracker collector.

Pulls live vacancies from NHS Jobs (public XML feed) and Labcorp (Workday),
merges private-sector leads in private_leads.json (added from web searches),
scores each role against a biosciences graduate profile, geocodes postcodes, and writes
site/jobs.json. Prints a JSON summary of NEW jobs (not seen before) to stdout.

Usage: python3 collect.py
"""
import json, re, sys, time, datetime as dt, urllib.request, urllib.parse, urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "docs"
SEEN = ROOT / "seen.json"
PRIVATE = ROOT / "private_leads.json"
ORIGIN = {"label": "LS14 1AZ", "lat": 53.828266, "lon": -1.474799}
RADIUS = 50  # miles, straight line, for NHS search
TODAY = dt.date.today()
UA = {"User-Agent": "Mozilla/5.0 (job-tracker)"}

NHS_KEYWORDS = [
    "medical laboratory assistant", "laboratory assistant", "laboratory technician",
    "healthcare science assistant", "biomedical support", "associate practitioner pathology",
    "pathology", "microbiology", "blood sciences", "histology", "sample reception",
    "pharmacy assistant", "dispenser", "pharmacy support", "research assistant",
    "clinical trial", "research practitioner", "clinical research", "quality assistant",
    "trainee biomedical scientist", "genomic", "biomedical scientist", "MLA",
    "pathology assistant", "phlebotomist", "pharmacy", "laboratory", "scientist", "data analyst",
]

INCLUDE = re.compile(r"laborator|\blab\b|pathology|biomedical|scien|pharmac|dispens|research|"
                     r"clinical trial|sample|specimen|quality|microbio|haematol|blood scien|"
                     r"histol|cytol|genomic|virolog|immunol|biochem|technician|mla\b|"
                     r"associate practitioner|data (officer|assistant|analyst)|trial", re.I)
EXCLUDE = re.compile(r"nurse|nursing|domestic|secretar|reception(ist)?\b|consultant|doctor|"
                     r"registrar|physician|\bsurgeon|psycholog|social work|porter|catering|"
                     r"midwi|paramedic|dentist|dental|physio|occupational therap|radiograph|"
                     r"podiat|speech|dietit|optom|audiolog|cardiac physiolog|sonograph|"
                     r"chef|housekeep|security|driver|estates|electric|engineer|manager|"
                     r"head of|director|lead\b|principal|senior|matron|bank partner|apprentice"
                     r"|it technician|ict|digital|theatre|anaesth|sterile services|decontam|pharmacist|"
                     r"facilit|mechanic|maintenance|cleaner|cssd|medical device|eye|ophthalm|healthcare technician|"
                     r"fitter|plumber|carpent|joiner|painter|gas|hvac|cardiac|ecg|respiratory|sleep|vascular|neuro", re.I)
TECH_OK = re.compile(r"laborator|\blab\b|scien|pharmac|dispens|research|quality|patholog|histol|"
                     r"phlebot|sample|specimen|clinical trial|biomedical|accuracy checking|formulation", re.I)

def fit_for(title):
    t = title.lower()
    if re.search(r"pharmacist|registered pharmacy technician|pharmacy technician", t):
        return "Registration needed", "Needs GPhC registration you do not hold."
    if re.search(r"biomedical scientist|clinical scientist|\bbms\b", t) and not re.search(r"trainee|assistant|support|associate", t):
        return "Registration needed", "Needs HCPC registration as a Biomedical Scientist."
    if re.search(r"medical laboratory assistant|laboratory assistant|lab assistant|healthcare science assistant|"
                 r"sample|specimen|dispenser|pharmacy (assistant|support)|research assistant|"
                 r"clinical trial (assistant|administrator)|mla\b|biomedical support|pathology (assistant|support)", t):
        return "Strong", "Entry route matching your MSc and pharmacy experience."
    if re.search(r"phlebot", t):
        return "Good", "Patient-facing pathology entry route; uses your healthcare experience."
    if re.search(r"senior|specialist|advanced|data scientist$|scientist iii|lead", t) and not re.search(r"assistant|junior", t):
        return "Possible", "Higher grade; likely needs more paid lab experience."
    if re.search(r"trainee|technician|associate practitioner|research practitioner|coordinator|"
                 r"quality|clinical research|data|genomic", t):
        return "Good", "Realistic with your degrees; check the person specification."
    return "Possible", "Related field; read the essential criteria carefully."

def get(url, data=None, headers=None, timeout=30):
    h = dict(UA); h.update(headers or {})
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            if "myworkdayjobs" in url:
                time.sleep(1.5)  # be gentle with Labcorp's careers site
            return body
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise

def parse_salary(s):
    nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", s or "")]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None, None
    lo, hi = min(nums), max(nums)
    unit = "hour" if hi < 200 else "year"
    return lo, hi, unit

PC_RE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b", re.I)

def nhs():
    out = {}
    for kw in NHS_KEYWORDS:
        for page in range(1, 6):
            q = urllib.parse.urlencode({"keyword": kw, "location": "Leeds", "distance": RADIUS, "page": page})
            try:
                root = ET.fromstring(get(f"https://www.jobs.nhs.uk/api/v1/search_xml?{q}"))
            except Exception as e:
                print(f"nhs error {kw} p{page}: {e}", file=sys.stderr); break
            vs = root.findall("vacancyDetails")
            if not vs:
                break
            for v in vs:
                f = lambda k: (v.findtext(k) or "").strip()
                title = re.sub(r"\s+", " ", f("title"))
                if not INCLUDE.search(title) or EXCLUDE.search(title):
                    continue
                if re.search(r"technician|data", title, re.I) and not TECH_OK.search(title) and not re.search(r"data (quality|analyst|assistant|scientist)", title, re.I):
                    continue
                locs = [l.text or "" for l in v.findall("locations/location")]
                pcs = [m.group(1).upper() for l in locs for m in [PC_RE.search(l)] if m]
                lo, hi, unit = parse_salary(f("salary"))
                out[f("reference") or f("id")] = {
                    "id": "nhs-" + (f("reference") or f("id")), "source": "NHS Jobs", "sector": "NHS",
                    "title": title, "employer": f("employer"), "type": f("type"),
                    "salary": f("salary"), "salary_min": lo, "salary_max": hi, "salary_unit": unit,
                    "closing": f("closeDate")[:10], "posted": f("postDate")[:10],
                    "location": "; ".join(locs), "postcode": pcs[0] if pcs else None,
                    "url": f("url").replace("beta.jobs.nhs.uk", "www.jobs.nhs.uk"),
                    "summary": f("description"),
                }
            pages = root.findtext("totalPages")
            if pages and page >= int(pages):
                break
            time.sleep(0.2)
    return list(out.values())

LABCORP = "https://labcorp.wd1.myworkdayjobs.com/wday/cxs/labcorp/External"
def labcorp():
    out = {}
    for term in ["Harrogate", "Leeds", "York", "laboratory United Kingdom", "assistant United Kingdom", "scientist United Kingdom"]:
        for off in range(0, 100, 20):
            body = json.dumps({"appliedFacets": {}, "limit": 20, "offset": off, "searchText": term}).encode()
            try:
                d = json.loads(get(LABCORP + "/jobs", body, {"Content-Type": "application/json"}))
            except Exception as e:
                print(f"labcorp error {term}: {e}", file=sys.stderr); break
            posts = d.get("jobPostings", [])
            for p in posts:
                path = p.get("externalPath", "")
                if not re.search(r"Harrogate|Leeds|York|Otley", path + p.get("locationsText", ""), re.I):
                    continue
                title = p["title"]
                if EXCLUDE.search(title) and not re.search(r"assistant|technician", title, re.I):
                    continue
                if not re.search(r"assistant|technician|scientist|analyst|coordinator|laborator|sample|trainee|associate|formulation|histolog|quality", title, re.I):
                    continue
                out[path] = {"path": path, "title": title, "posted_txt": p.get("postedOn", "")}
            if len(posts) < 20:
                break
    jobs = []
    for path, p in out.items():
        info = {}
        try:
            info = json.loads(get(LABCORP + path)).get("jobPostingInfo", {})
        except Exception as e:
            print(f"labcorp detail error {path}: {e}", file=sys.stderr)
        country = (info.get("country") or {}).get("descriptor", "")
        locd = info.get("location", "") + " " + str(info.get("jobRequisitionLocation", {}).get("descriptor", ""))
        if country and country != "United Kingdom":
            continue
        if not re.search(r"Harrogate|York|Leeds|Otley", locd + path, re.I):
            continue
        desc = re.sub(r"<[^>]+>", " ", info.get("jobDescription", ""))
        desc = re.sub(r"\s+", " ", desc).strip()
        sal = re.search(r"£\s?\d[\d,]*(?:\s*(?:-|to|–)\s*£?\s?\d[\d,]*)?", desc)
        lo, hi, unit = parse_salary(sal.group(0) if sal else "")
        close = info.get("endDate") or ""
        jobs.append({
            "id": "labcorp-" + (info.get("jobReqId") or path.split("_")[-1]), "source": "Labcorp careers", "sector": "Private",
            "title": p["title"], "employer": "Labcorp", "type": info.get("timeType", ""),
            "salary": sal.group(0) if sal else "Not stated", "salary_min": lo, "salary_max": hi, "salary_unit": unit,
            "closing": close[:10], "closing_note": "" if close else "No closing date stated; apply early", "posted": info.get("startDate", "")[:10],
            "location": info.get("location", "Harrogate"), "postcode": "HG3 1PY" if re.search("Harrogate|Otley", locd + path) else None,
            "town": "York" if "York" in locd else ("Leeds" if "Leeds" in locd else None),
            "url": info.get("externalUrl") or ("https://labcorp.wd1.myworkdayjobs.com/External" + path),
            "summary": desc[:260] + ("..." if len(desc) > 260 else ""),
        })
    return jobs

def private_leads():
    if not PRIVATE.exists():
        return []
    leads = json.loads(PRIVATE.read_text())
    keep = []
    for j in leads:
        if j.get("closing") and j["closing"] < TODAY.isoformat():
            continue
        lo, hi, unit = parse_salary(j.get("salary", ""))
        j.setdefault("salary_min", lo); j.setdefault("salary_max", hi); j.setdefault("salary_unit", unit)
        j.setdefault("sector", "Private"); j.setdefault("source", "Web search")
        keep.append(j)
    return keep

def geocode(jobs):
    pcs = sorted({j["postcode"] for j in jobs if j.get("postcode")})
    res = {}
    for i in range(0, len(pcs), 100):
        body = json.dumps({"postcodes": pcs[i:i + 100]}).encode()
        try:
            d = json.loads(get("https://api.postcodes.io/postcodes", body, {"Content-Type": "application/json"}))
            for r in d.get("result", []):
                if r.get("result"):
                    res[r["query"]] = (r["result"]["latitude"], r["result"]["longitude"])
        except Exception as e:
            print(f"geocode error: {e}", file=sys.stderr)
    for j in jobs:
        ll = res.get(j.get("postcode") or "")
        if ll and not j.get("lat"):
            j["lat"], j["lon"] = ll

TOWNS = {"York": (53.9590, -1.0815), "Leeds": (53.7997, -1.5492), "Harrogate": (53.9921, -1.5418)}
MAX_MILES = 60
ALERT_MILES = 60  # only alert for roles within this distance

TEMP = re.compile(r"bank|fixed[- ]?term|contract|temporary|\btemp\b|maternity|secondment|locum|\d+[- ]?months?|cover\b|seasonal|zero hours", re.I)

def contract_for(j):
    t = f"{j.get('type','')} {j.get('title','')}"
    if TEMP.search(t):
        return "Temporary"
    if re.search(r"permanent", t, re.I):
        return "Permanent"
    return "Not stated"

def miles(a, b):
    import math
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))

def main():
    jobs = nhs() + labcorp() + private_leads()
    # drop already-closed posts
    jobs = [j for j in jobs if not j.get("closing") or j["closing"] >= TODAY.isoformat()]
    for j in jobs:
        if not j.get("fit"):
            j["fit"], j["fit_note"] = fit_for(j["title"])
        j["contract"] = j.get("contract") or contract_for(j)
    geocode(jobs)
    for j in jobs:
        if not j.get("lat") and j.get("town") in TOWNS:
            j["lat"], j["lon"] = TOWNS[j["town"]]
    jobs = [j for j in jobs if not j.get("lat") or miles((ORIGIN["lat"], ORIGIN["lon"]), (j["lat"], j["lon"])) <= MAX_MILES]
    first_run = not SEEN.exists()
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
    new = []
    for j in jobs:
        if j["id"] not in seen:
            seen[j["id"]] = (j.get("posted") + "T00:00+00:00") if (first_run and j.get("posted")) else now
            new.append(j)
        j["first_seen"] = seen[j["id"]]
    SEEN.write_text(json.dumps(seen, indent=1))
    SITE.mkdir(exist_ok=True)
    (SITE / "jobs.json").write_text(json.dumps({"updated": now, "origin": ORIGIN, "jobs": jobs}, indent=1))
    alert = [j for j in new if j["fit"] in ("Strong", "Good") and j["contract"] != "Temporary"]
    near = [j for j in alert if not j.get("lat") or miles((ORIGIN["lat"], ORIGIN["lon"]), (j["lat"], j["lon"])) <= ALERT_MILES]
    lines = []
    for j in sorted(near, key=lambda x: x.get("closing") or "9999"):
        d = round(miles((ORIGIN["lat"], ORIGIN["lon"]), (j["lat"], j["lon"]))) if j.get("lat") else None
        lines.append(f"- **[{j['title']}]({j['url']})** - {j['employer']}  \n  {j['contract']} · {j.get('salary') or 'Salary not stated'} · closes {j.get('closing') or 'no date stated'} · {(j.get('location') or '').split(';')[0]}" + (f" · {d} mi" if d is not None else "") + f" · fit {j['fit']}")
    (ROOT / "alert.md").write_text(("\n".join(lines) + "\n\nOpen the tracker: https://monsterrooster.github.io/job-tracker/\n") if lines and not first_run else "")
    print(json.dumps({"total": len(jobs), "new": len(new), "first_run": first_run,
                      "new_matches": [{k: j.get(k) for k in ("title", "employer", "contract", "salary", "closing", "location", "fit", "url")} for j in alert]}, indent=1))

if __name__ == "__main__":
    main()
