-- AI Impact Observatory – append-only store (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS kpis (
  kpi_id TEXT PRIMARY KEY,
  pillar TEXT NOT NULL,
  name TEXT NOT NULL,
  core INTEGER NOT NULL,
  unit TEXT, direction TEXT, definition TEXT, source_name TEXT, source_url TEXT,
  geography TEXT, update_frequency TEXT, timing TEXT, data_type TEXT, confidence TEXT,
  ai_causality TEXT, history_since TEXT, biases TEXT
);

-- Every value ever collected. Never UPDATE or DELETE: a revision is a new row with a new vintage.
CREATE TABLE IF NOT EXISTS observations (
  obs_id INTEGER PRIMARY KEY AUTOINCREMENT,
  kpi_id TEXT NOT NULL REFERENCES kpis(kpi_id),
  period TEXT NOT NULL,            -- YYYY | YYYY-Qn | YYYY-MM | YYYY-MM-DD
  value REAL NOT NULL,
  unit TEXT NOT NULL,
  geography TEXT NOT NULL,         -- ES, EU, FR, DE, UK, US, CN, GLOBAL, ...
  breakdown TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL,
  retrieved_at TEXT NOT NULL,      -- ISO timestamp of collection
  vintage TEXT NOT NULL,           -- publication / release identifier
  data_type TEXT NOT NULL,
  verification TEXT NOT NULL,
  ai_causality TEXT NOT NULL,
  confidence TEXT NOT NULL,
  collector TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_obs_key ON observations(kpi_id, geography, breakdown, period);

-- Latest vintage per (kpi, geography, breakdown, period)
CREATE VIEW IF NOT EXISTS latest_observations AS
SELECT o.* FROM observations o
JOIN (SELECT kpi_id, geography, breakdown, period, MAX(obs_id) AS max_id
      FROM observations GROUP BY kpi_id, geography, breakdown, period) m
  ON o.obs_id = m.max_id;

CREATE TABLE IF NOT EXISTS events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  title TEXT NOT NULL,
  country TEXT, sector TEXT, pillars TEXT, event_type TEXT,
  entities TEXT DEFAULT '', quantitative_claims TEXT DEFAULT '',
  severity INTEGER, verification TEXT, ai_causality TEXT, sentiment TEXT,
  ai_washing_flag INTEGER DEFAULT 0, propaganda_flag INTEGER DEFAULT 0,
  annotate INTEGER DEFAULT 0, fingerprint TEXT UNIQUE, created_at TEXT
);
CREATE TABLE IF NOT EXISTS event_sources (
  event_id INTEGER REFERENCES events(event_id), name TEXT, url TEXT, language TEXT, retrieved_at TEXT,
  UNIQUE(event_id, url)
);

CREATE TABLE IF NOT EXISTS scores (
  run_id TEXT, pillar TEXT, idx TEXT, year INTEGER, score REAL, n_kpis INTEGER, confidence REAL, kpis TEXT,
  PRIMARY KEY (run_id, pillar, year)
);

CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, started_at TEXT, finished_at TEXT, stage TEXT,
  sources_ok INTEGER, sources_failed INTEGER, new_rows INTEGER, revisions INTEGER, log TEXT
);
CREATE TABLE IF NOT EXISTS anomalies (
  run_id TEXT, kpi_id TEXT, kind TEXT, detail TEXT, created_at TEXT
);
