"""Phase 3 – news & press signal layer.

Pipeline: fetch (GDELT DOC API + RSS) -> extract (LLM with a fixed JSON schema, or a
rule-based fallback) -> label -> deduplicate into events with several sources -> store.

News measures attention and early warnings. Events never become statistics: they feed
the signals explorer, the timeline and the changelog only.
"""
import hashlib
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from .collectors import CollectorError, http_get
from .db import ROOT, now

STOP = set("the a an of to in on for and or with by from at as is are was were be ai artificial intelligence "
           "la el los las de del y en por para con un una le les des et du à die der das und mit für von".split())

PILLAR_RULES = {
    "P1": r"deepfake|chatbot|lawsuit|demanda|plainte|klage|privacy|biometric|facial recognition|autonomous vehicle|robotaxi|suicide|minor|child",
    "P2": r"cyber|phishing|ransomware|malware|vulnerab|exploit|prompt injection|breach|hack|ciberataque|cyberattaque|cyberangriff",
    "P3": r"military|defen[cs]e|drone|weapon|pentagon|army|armed forces|militar|armée|bundeswehr|autonomous weapon",
    "P4": r"election|disinformation|propaganda|influence operation|elecciones|désinformation|desinformación|wahl",
    "P5": r"layoff|job cut|jobs|employment|workers|despidos|licenciement|entlassung|hiring|wage",
    "P6": r"investment|funding|capex|valuation|chip|export control|data cent(er|re)|ipo|antitrust",
    "P7": r"electricity|energy|water|emission|grid|power demand|consumo eléctrico",
    "P8": r"drug discovery|diagnos|clinical|medical device|cure|accessibility|scientific breakthrough",
    "P9": r"frontier model|benchmark|capabilit|safety evaluation|alignment|model release|agi",
}
TYPE_RULES = [
    ("incident", r"incident|accident|crash|leak|outage|harm"), ("attack", r"attack|hack|breach|ransomware|phishing"),
    ("layoff", r"layoff|job cut|despidos|licenciement|entlassung"), ("regulation", r"regulation|law|act |bill|ley|loi|gesetz"),
    ("enforcement", r"fine|sanction|multa|amende|bußgeld|investigation"), ("lawsuit", r"lawsuit|sues|demanda|plainte|klage"),
    ("investment", r"invest|funding|raises|capex"), ("contract", r"contract|deal|agreement|pentagon"),
    ("study", r"study|report|survey|estudio|rapport|studie"), ("product launch", r"launch|release|unveil"),
    ("benefit", r"cure|diagnos|breakthrough|saves"), ("deployment", r"deploy|rollout|adopt"),
]
CONFLICT_PARTY_DOMAINS = {"rt.com", "tass.ru", "ria.ru", "sputniknews.com", "globaltimes.cn", "presstv.ir"}

LLM_SCHEMA = {
    "date": "YYYY-MM-DD", "title": "neutral one-line summary", "country": "ISO-2 or EU/GLOBAL",
    "sector": "string", "pillars": ["P1-P9 codes"], "event_type": "incident|attack|layoff|deployment|regulation|"
    "enforcement|investment|contract|lawsuit|study|product launch|benefit", "entities": ["string"],
    "quantitative_claims": [{"figure": "number", "unit": "string", "claim_by": "string"}],
    "verification": "confirmed|credible_reporting|claim_by_interested_party|unverified",
    "ai_causality": "confirmed_cause|claimed_cause|suspected|correlation_only",
    "severity": "1-5 per rubric or null", "sentiment": "positive|neutral|negative",
    "ai_washing_flag": "true if AI is credited/blamed without evidence", "propaganda_flag": "true if source is party to a conflict"}

SEVERITY_RUBRIC = ("1 minor/isolated; 2 limited harm to individuals or one organisation; 3 significant harm to many "
                   "people or a sector; 4 serious national-level or large financial impact; 5 loss of life or systemic impact")


def tokens(text):
    return {t for t in re.findall(r"[a-zà-ÿ0-9]{3,}", text.lower()) if t not in STOP}


def fingerprint(date, title):
    week = datetime.strptime(date, "%Y-%m-%d").strftime("%G-%V")
    return hashlib.sha1((week + " " + " ".join(sorted(tokens(title))[:12])).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- fetch
def fetch_gdelt(cfg):
    g = cfg["news"]["gdelt"]
    items = []
    for q in g["queries"]:
        url = g["url"] + "?" + urllib.parse.urlencode(
            {"query": q, "mode": "ArtList", "format": "json", "maxrecords": g["max_records"], "timespan": g["timespan"]})
        js = json.loads(http_get(url) or b"{}")
        for a in js.get("articles", []):
            d = a.get("seendate", "")[:8]
            items.append(dict(date=f"{d[:4]}-{d[4:6]}-{d[6:8]}", title=a.get("title", ""), url=a.get("url", ""),
                              source=a.get("domain", ""), language=a.get("language", ""), country=a.get("sourcecountry", "")))
    return items


def fetch_rss(cfg):
    items = []
    for f in cfg["news"]["rss"]:
        root = ET.fromstring(http_get(f["url"]))
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            pub = it.findtext("pubDate") or ""
            try:
                d = datetime.strptime(pub[:16].strip(), "%a, %d %b %Y").strftime("%Y-%m-%d")
            except ValueError:
                d = now()[:10]
            items.append(dict(date=d, title=title, url=link, source=f["name"], language="", country=""))
    return items


# ---------------------------------------------------------------- extract
def extract_llm(item, cfg):
    key = os.environ.get(cfg["news"]["llm"]["api_key_env"])
    model = os.environ.get(cfg["news"]["llm"]["model_env"])
    if not key or not model:
        return None
    prompt = ("Extract one event record from this news item about AI. Reply with JSON only, matching this schema: "
              f"{json.dumps(LLM_SCHEMA)}. Severity rubric: {SEVERITY_RUBRIC}. Distinguish evidence from claims; "
              "a claim by a company, government or party to a conflict about itself is claim_by_interested_party. "
              f"If the item is not about AI's impact, reply {{\"skip\": true}}.\n\nTitle: {item['title']}\n"
              f"Source: {item['source']}\nDate: {item['date']}\nURL: {item['url']}")
    body = json.dumps({"model": model, "max_tokens": 800, "messages": [{"role": "user", "content": prompt}]}).encode()
    import urllib.request
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = json.loads(r.read())["content"][0]["text"]
    rec = json.loads(text[text.find("{"): text.rfind("}") + 1])
    return None if rec.get("skip") else rec


def extract_rules(item):
    t = item["title"].lower()
    pillars = [p for p, rx in PILLAR_RULES.items() if re.search(rx, t)]
    if not pillars:
        return None
    etype = next((name for name, rx in TYPE_RULES if re.search(rx, t)), "study")
    domain = urllib.parse.urlparse(item["url"]).netloc.replace("www.", "")
    return dict(date=item["date"], title=item["title"], country=item.get("country") or "GLOBAL", sector="",
                pillars=pillars, event_type=etype, entities=[], quantitative_claims=[], verification="unverified",
                ai_causality="suspected", severity=None, sentiment="neutral",
                ai_washing_flag=etype == "layoff", propaganda_flag=domain in CONFLICT_PARTY_DOMAINS)


# ---------------------------------------------------------------- store with dedup
def store_event(con, ev, sources):
    fp = fingerprint(ev["date"], ev["title"])
    row = con.execute("SELECT event_id FROM events WHERE fingerprint=?", (fp,)).fetchone()
    if row is None:
        # fuzzy merge: same pillar, +/-3 days, Jaccard >= 0.6
        d0 = datetime.strptime(ev["date"], "%Y-%m-%d")
        lo, hi = (d0 - timedelta(days=3)).strftime("%Y-%m-%d"), (d0 + timedelta(days=3)).strftime("%Y-%m-%d")
        tk = tokens(ev["title"])
        for cand in con.execute("SELECT event_id, title FROM events WHERE date BETWEEN ? AND ?", (lo, hi)):
            ct = tokens(cand["title"])
            if tk and ct and len(tk & ct) / len(tk | ct) >= 0.6:
                row = cand
                break
    if row is None:
        cur = con.execute(
            """INSERT INTO events (date,title,country,sector,pillars,event_type,entities,quantitative_claims,severity,
               verification,ai_causality,sentiment,ai_washing_flag,propaganda_flag,annotate,fingerprint,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ev["date"], ev["title"], ev.get("country"), ev.get("sector"), json.dumps(ev.get("pillars", [])),
             ev.get("event_type"), json.dumps(ev.get("entities", [])), json.dumps(ev.get("quantitative_claims", [])),
             ev.get("severity"), ev.get("verification"), ev.get("ai_causality"), ev.get("sentiment"),
             int(bool(ev.get("ai_washing_flag"))), int(bool(ev.get("propaganda_flag"))), int(bool(ev.get("annotate"))),
             fp, now()))
        eid, new = cur.lastrowid, True
    else:
        eid, new = row["event_id"], False
    for s in sources:
        con.execute("INSERT OR IGNORE INTO event_sources VALUES (?,?,?,?,?)",
                    (eid, s.get("name"), s.get("url"), s.get("language", ""), now()))
    return new


def seed(con):
    n = 0
    for ev in json.loads((ROOT / "data" / "events_seed.json").read_text()):
        n += store_event(con, ev, ev["sources"])
    con.commit()
    return n


def run(con, cfg, log):
    items, new = [], 0
    for name, fn in (("gdelt", fetch_gdelt), ("rss", fetch_rss)):
        try:
            items += fn(cfg)
        except (CollectorError, ET.ParseError, ValueError) as e:
            log.append(f"news source {name} failed: {e}")
    for it in items:
        try:
            ev = extract_llm(it, cfg) or extract_rules(it)
        except Exception as e:  # noqa: BLE001 - fall back to rules on any LLM failure
            log.append(f"llm extraction failed, using rules: {e}")
            ev = extract_rules(it)
        if ev:
            new += store_event(con, ev, [dict(name=it["source"], url=it["url"], language=it.get("language", ""))])
    con.commit()
    log.append(f"news: {len(items)} items, {new} new events")
    return new
