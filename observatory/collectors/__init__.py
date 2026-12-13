"""Collectors. Each returns a list of observation dicts (see db.append for fields).

Network collectors use only the standard library so the project runs anywhere
(NAS, CI runner, laptop). A collector that fails raises CollectorError; the run
logs it and continues with the others.
"""
import csv
import io
import json
import urllib.parse
import urllib.request
from collections import defaultdict

from ..db import ROOT


class CollectorError(Exception):
    pass


def http_get(url, timeout=60, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "ai-impact-observatory/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception as e:  # noqa: BLE001 - report any network failure
        raise CollectorError(f"{url}: {e}") from e


# ---------------------------------------------------------------- manual / curated
def manual(cfg):
    """Analyst-curated values from PDFs and web reports (data/manual_observations.csv).

    Every row carries its own source URL and labels; this is how sources without an
    API (FBI IC3, ENISA, SIPRI fact sheets, company reports...) enter the store."""
    out = []
    with open(ROOT / "data" / "manual_observations.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["value"] = float(r["value"])
            r["vintage"] = "curated"
            out.append(r)
    return out


# ---------------------------------------------------------------- Indeed Hiring Lab
def indeed(cfg, offline_path=None):
    c = cfg["collectors"]["indeed"]
    raw = open(offline_path, "rb").read() if offline_path else http_get(c["url"])
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    # keep month-end values (the series is a 7-day trailing average, daily)
    by_month = defaultdict(dict)
    for r in rows:
        geo = c["countries"].get(r["jobcountry"])
        if not geo:
            continue
        by_month[(geo, r["date"][:7])][r["date"]] = float(r["AI_share_postings"])
    out = []
    for (geo, month), days in by_month.items():
        last = max(days)
        out.append(dict(kpi_id=c["kpi"], period=month, value=round(days[last], 4), unit="% of postings",
                        geography=geo, breakdown="", source_url="https://github.com/hiring-lab/ai-tracker",
                        vintage=max(r["date"] for r in rows), data_type="institutional_report",
                        verification="confirmed", ai_causality="correlation_only", confidence="high",
                        note=f"month-end value ({last}), 7-day trailing average"))
    return out


# ---------------------------------------------------------------- Eurostat (JSON-stat 2.0)
def eurostat(cfg):
    c = cfg["collectors"]["eurostat"]
    out = []
    for s in c["series"]:
        params = dict(format="JSON", lang="EN", **s["filters"])
        q = urllib.parse.urlencode(params) + "".join(f"&geo={g}" for g in s["geos"])
        js = json.loads(http_get(c["base"] + s["dataset"] + "?" + q))
        dims, sizes = js["id"], js["size"]
        idx = {d: {v: i for v, i in js["dimension"][d]["category"]["index"].items()} for d in dims}
        strides, acc = [], 1
        for n in reversed(sizes):
            strides.insert(0, acc)
            acc *= n
        for geo_code, geo in s["geos"].items():
            for year, ti in idx["time"].items():
                pos = 0
                for d, st in zip(dims, strides):
                    if d == "geo":
                        k = idx[d].get(geo_code)
                    elif d == "time":
                        k = ti
                    else:
                        k = 0  # single filtered value
                    if k is None:
                        break
                    pos += k * st
                else:
                    v = js["value"].get(str(pos))
                    if v is not None:
                        out.append(dict(kpi_id=s["kpi"], period=year, value=v, unit="%", geography=geo,
                                        source_url=c["base"] + s["dataset"], vintage=js.get("updated", ""),
                                        data_type="official_statistic", verification="confirmed",
                                        ai_causality="correlation_only", confidence="high"))
    return out


# ---------------------------------------------------------------- INE (Tempus API)
def ine(cfg):
    c = cfg["collectors"]["ine"]
    out = []
    for s in c["series"]:
        if s["code"] == "TO_CONFIGURE":
            raise CollectorError(f"INE series for {s['kpi']} not configured: {s['note']}")
        js = json.loads(http_get(c["base"] + s["code"] + "?nult=20"))
        for d in js.get("Data", []):
            out.append(dict(kpi_id=s["kpi"], period=str(d["Anyo"]), value=d["Valor"], unit="% of enterprises 10+",
                            geography="ES", source_url=c["base"] + s["code"], data_type="official_statistic",
                            verification="confirmed", ai_causality="correlation_only", confidence="high"))
    return out


# ---------------------------------------------------------------- NVD (AI-related CVEs per year)
def nvd(cfg, years=range(2019, 2027)):
    import os
    import time
    c = cfg["collectors"]["nvd"]
    key = os.environ.get(c["api_key_env"])
    headers = {"apiKey": key} if key else {}
    out = []
    for y in years:
        ids = set()
        for kw in c["keywords"]:
            # NVD limits pubStartDate/pubEndDate windows to 120 days
            for (a, b) in [(f"{y}-01-01", f"{y}-04-30"), (f"{y}-05-01", f"{y}-08-31"), (f"{y}-09-01", f"{y}-12-31")]:
                q = urllib.parse.urlencode({"keywordSearch": kw, "pubStartDate": a + "T00:00:00.000",
                                            "pubEndDate": b + "T23:59:59.999", "resultsPerPage": 2000})
                js = json.loads(http_get(c["base"] + "?" + q, headers=headers))
                ids.update(v["cve"]["id"] for v in js.get("vulnerabilities", []))
                time.sleep(0.7 if key else 6.5)
        out.append(dict(kpi_id=c["kpi"], period=str(y), value=len(ids), unit="CVEs (open keyword list)",
                        geography="GLOBAL", breakdown="method=nvd_keywords", source_url=c["base"],
                        data_type="official_statistic", verification="confirmed",
                        ai_causality="confirmed_cause", confidence="medium",
                        note="Open keyword list – not comparable with TrendAI totals"))
    return out


# ---------------------------------------------------------------- generic CSV row counters
def csv_sources(cfg):
    out = []
    for s in cfg["collectors"]["csv_sources"]:
        rows = list(csv.DictReader(io.StringIO(http_get(s["url"]).decode("utf-8", "replace"))))
        counts = defaultdict(int)
        for r in rows:
            d = (r.get(s["date_field"]) or "")[:7]
            if len(d) == 7:
                counts[d] += 1
        for month, n in counts.items():
            out.append(dict(kpi_id=s["kpi"], period=month, value=n, unit="reports per month",
                            geography=s["geography"], breakdown=s.get("breakdown", ""), source_url=s["url"],
                            data_type="official_statistic", verification="confirmed",
                            ai_causality="suspected", confidence="medium"))
    return out


REGISTRY = {"manual": manual, "indeed": indeed, "eurostat": eurostat, "ine": ine, "nvd": nvd,
            "csv_sources": csv_sources}
