"""Phase 5 – builds dashboard/index.html: one self-contained page (data embedded as JSON)."""
import json
from collections import defaultdict

from .db import ROOT
from .scoring import pillar_code


# Display in metric (European) units. Stored values stay exactly as published by the source;
# conversion happens only here, and each converted point says so in its note.
METRIC = {
    "bn gallons": ("bn litres", 3.785411784, "US gallons"),
    "gallons": ("litres", 3.785411784, "US gallons"),
    "m gallons": ("m litres", 3.785411784, "US gallons"),
    "miles": ("km", 1.609344, "miles"),
}


def to_metric(unit, pts):
    conv = METRIC.get(unit)
    if not conv:
        return unit, pts
    new_unit, f, src_unit = conv
    out = []
    for p in pts:
        q = list(p)
        q[1] = round(p[1] * f, 2)
        q[7] = "; ".join(x for x in [p[7], f"converted from {p[1]:g} {unit} ({src_unit}) as published"] if x)
        out.append(q)
    return new_unit, out


def payload(con, cfg, changes, scores, changelog, alerts, run_id):
    cat = json.loads((ROOT / "catalogue" / "catalogue.json").read_text())
    kpis = []
    for k in cat["kpis"]:
        kpis.append(dict(id=k["id"], p=pillar_code(k["pillar"]), pl=k["pillar"], name=k["KPI"], core=k["core"] == "Y",
                         unit=k["unit"], dir=k["direction"], def_=k["definition"], src=k["source name"],
                         url=k["source URL"], geo=k["geography"], freq=k["update frequency"], timing=k["leading/lagging"],
                         dtype=k["data_type"], conf=k["confidence"], caus=k["ai_causality (typical)"],
                         since=k["history available since"], bias=k["known biases / limitations"],
                         ver=k["value verified in Phase 1"], latest=k["latest value & date"],
                         base=k["baseline value & date"], main=k.get("main series label", "")))
    series = defaultdict(list)
    grp = defaultdict(list)
    for r in con.execute("SELECT * FROM latest_observations ORDER BY period"):
        grp[(r["kpi_id"], r["geography"], r["breakdown"], r["unit"])].append(
            [r["period"], r["value"], r["data_type"], r["verification"], r["ai_causality"], r["confidence"],
             r["source_url"], r["note"], r["retrieved_at"][:10]])
    for (kid, geo, br, unit), pts in grp.items():
        unit, pts = to_metric(unit, pts)
        series[kid].append(dict(geo=geo, br=br, unit=unit, pts=pts))
    ch = {kid: dict(p=c["pillar"], geo=c["geo"], base=c["base"], short=c["short_history"], o=c["orient"],
                    scored=c["scored"], scorable=c["scorable"], x={str(y): round(x, 4) for y, x in c["x"].items()},
                    weak={str(y): w for y, w in c["weak"].items()}) for kid, c in changes.items()}
    events = []
    for e in con.execute("SELECT * FROM events ORDER BY date"):
        srcs = [dict(name=s["name"], url=s["url"]) for s in
                con.execute("SELECT name, url FROM event_sources WHERE event_id=?", (e["event_id"],))]
        events.append(dict(d=e["date"], t=e["title"], c=e["country"], sec=e["sector"], p=json.loads(e["pillars"]),
                           type=e["event_type"], sev=e["severity"], ver=e["verification"], caus=e["ai_causality"],
                           sent=e["sentiment"], aw=bool(e["ai_washing_flag"]), pr=bool(e["propaganda_flag"]),
                           ann=bool(e["annotate"]), src=srcs))
    runs = [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 12")]
    py_scores = [dict(p=p, y=y, s=r["score"], n=r["n"], k=r["kpis"]) for (p, y), r in scores.items()]
    return dict(run_id=run_id, cfg=dict(pillars=cfg["pillar_weights"], scoring=cfg["scoring"], scope=cfg["scope"]),
                kpis=kpis, series=series, ch=ch, scores=py_scores, events=events, changelog=changelog,
                alerts=alerts, briefs=(json.loads((ROOT / "data" / "briefs.json").read_text(encoding="utf-8")) if (ROOT / "data" / "briefs.json").exists() else []), gaps=cat["gaps"], sources=cat["sources"], coverage=cat["coverage"], runs=runs)


def build(con, cfg, changes, scores, changelog, alerts, run_id):
    data = json.dumps(payload(con, cfg, changes, scores, changelog, alerts, run_id), ensure_ascii=False,
                      separators=(",", ":")).replace("</", "<\\/")
    html = (ROOT / "dashboard" / "template.html").read_text(encoding="utf-8").replace("__DATA__", data)
    out = ROOT / "dashboard" / "index.html"
    out.write_text(html, encoding="utf-8")
    return out
