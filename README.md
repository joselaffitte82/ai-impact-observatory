# AI Impact Observatory

An evidence-based time-series observatory on AI's impact, covering safety, cybersecurity, military use, information integrity, labour, the economy, the environment, benefits and frontier capabilities. Its focus is Europe: the EU as a whole and its member states (including Spain, France, Germany and Belgium), compared with the US, the UK, China and global figures. It runs from 2019 to today.

Every number in the store carries its source URL, retrieval date, vintage, data type, verification status, AI-causality label and confidence. If a value is missing, the store records "no data". Nothing is interpolated or forward-filled.

## Quick start

```bash
python3 run.py all --offline   # curated values + cached Indeed file, no network
python3 run.py all             # full run: collectors + news scan + scoring + page
open dashboard/index.html
```

You need Python 3.10 or later. The project uses the standard library only.

The news extraction step works without an API key. If you set `ANTHROPIC_API_KEY` (and optionally `OBSERVATORY_LLM_MODEL`), it uses an LLM for extraction. Without a key it falls back to EN/ES/FR/DE keyword rules.

## Stages and cadence

| Command | What it does | Suggested cadence |
|---|---|---|
| `run.py news` | GDELT and RSS scan, extraction, dedup, AI-washing and propaganda flags | weekly |
| `run.py collect` | statistics collectors (Indeed, Eurostat, INE, NVD, CSV sources) | monthly |
| `run.py all` | collect, news, validation, scoring and dashboard | monthly |
| `run.py build` | rebuild the page from the database | any time |

Scheduling examples are in `schedule/`:

- `crontab.txt`
- `Dockerfile` (cron inside a container)
- `gitlab-ci.yml` (pipeline schedules)
- `github/observatory.yml` (Actions)

Every run writes a row to the `runs` table. The Changelog page shows new rows, revisions, failed sources and the full log.

## Layout

```
catalogue/catalogue.json   Phase 1 KPI catalogue, gaps, sources, weights, coverage
config.json                scope, scoring parameters, pillar weights, collectors, news queries
data/manual_observations.csv   curated values from official/institutional reports (one row per value)
data/events_seed.json      labelled key events (timeline + chart annotations)
db/schema.sql              append-only store (observations, events, scores, runs, anomalies)
observatory/               collectors, news pipeline, scoring, validation, dashboard builder
dashboard/template.html    single-page dashboard (7 pages), data injected at build time
```

## Adding data

- **A value from a report:** add a row to `data/manual_observations.csv` with its source URL and labels, then run `run.py collect`. If you add a different value for an existing period, it is stored as a new vintage. The old value is kept.
- **A new API series:** add a function to `observatory/collectors/__init__.py` that returns rows in the store format. Register it in `REGISTRY` and add its settings to `config.json`.
- **A new KPI:** add it to `catalogue/catalogue.json`. Use the Phase 1 workbook to keep the catalogue and weights aligned.

## Before the first live run

Some settings could not be checked from the build environment because it had no network access to these sites. Verify them against the live APIs:

- Eurostat dataset codes under `collectors.eurostat`
- the INE Tempus table id (`TO_CONFIGURE`)
- the NHTSA CSV URL

The collectors fail loudly on a wrong code and log it. They never write a guessed value.

## Scoring in one paragraph

Each KPI is reduced to one value per year: the last value published that year. That value is compared with its baseline as a log ratio. The baseline is 2022, or the latest year up to 2022, or otherwise the first year observed, which is flagged as short history. Each KPI is then oriented and weighted. Core KPIs get weight 2 and others get 1. That weight is multiplied by a confidence factor: high 1.0, medium 0.6, low 0.3.

In its first scored year, a pillar score is 100 × exp(weighted mean). Later years are chain-linked: the score moves from the previous scored year by the weighted mean change of the KPIs measured in both years, so a KPI entering or dropping out of the basket does not move the score (a year with no comparable set is re-based and flagged). Each step needs at least two KPIs, and vendor or news-derived values cannot carry it alone. The risk index needs at least three scored pillars in a year and is chain-linked the same way on pillars scored in both years (at least two). The benefit index is P8 and is never merged with risk. All weights can be edited on the Methodology page, and the scores recompute in the browser.

## Licences

The Indeed Hiring Lab data is CC BY 4.0. Other sources are linked per value. Use them under their own terms.
