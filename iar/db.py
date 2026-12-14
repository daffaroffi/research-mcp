"""Skema SQLite + helper (WAL, FTS5, migrasi versi)."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

from .config import DB_PATH

SCHEMA_VERSION = 1

DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT);

CREATE TABLE IF NOT EXISTS papers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doi TEXT UNIQUE,
  title TEXT NOT NULL,
  title_norm TEXT NOT NULL,
  year INTEGER,
  abstract TEXT,
  language TEXT,
  type TEXT,
  journal_id INTEGER REFERENCES journals(id),
  journal_name TEXT,
  cited_by_count INTEGER,
  is_oa INTEGER,
  oa_status TEXT,
  best_pdf_url TEXT,
  best_landing_url TEXT,
  license TEXT,
  openalex_id TEXT,
  source TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi);
CREATE INDEX IF NOT EXISTS idx_papers_title_norm ON papers(title_norm);
CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year);

CREATE TABLE IF NOT EXISTS journals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  issn TEXT,
  eissn TEXT,
  publisher TEXT,
  homepage TEXT,
  sinta_rank TEXT,
  sinta_url TEXT,
  sinta_verified_at TEXT,
  sinta_status TEXT DEFAULT 'unverified',
  openalex_id TEXT,
  garuda_id TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_journals_issn ON journals(issn);
CREATE INDEX IF NOT EXISTS idx_journals_eissn ON journals(eissn);
CREATE INDEX IF NOT EXISTS idx_journals_rank ON journals(sinta_rank);

CREATE TABLE IF NOT EXISTS authors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  name_norm TEXT NOT NULL,
  orcid TEXT,
  openalex_id TEXT,
  affiliation TEXT,
  h_index INTEGER,
  works_count INTEGER,
  UNIQUE(name_norm, orcid)
);
CREATE INDEX IF NOT EXISTS idx_authors_norm ON authors(name_norm);

CREATE TABLE IF NOT EXISTS paper_authors (
  paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  author_id INTEGER NOT NULL REFERENCES authors(id) ON DELETE CASCADE,
  position INTEGER,
  PRIMARY KEY (paper_id, author_id)
);

CREATE TABLE IF NOT EXISTS accreditation_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journal_id INTEGER REFERENCES journals(id),
  issn TEXT,
  sinta_rank TEXT,
  period_start TEXT,
  period_end TEXT,
  status TEXT,
  source_url TEXT,
  verified_at TEXT,
  confidence REAL,
  raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_accred_issn ON accreditation_records(issn);

CREATE TABLE IF NOT EXISTS paper_sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER REFERENCES papers(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  provider_id TEXT,
  url TEXT,
  fetched_at TEXT DEFAULT CURRENT_TIMESTAMP,
  raw_json TEXT,
  UNIQUE(paper_id, provider, provider_id)
);

CREATE TABLE IF NOT EXISTS pdf_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER REFERENCES papers(id) ON DELETE CASCADE,
  url TEXT NOT NULL,
  path TEXT NOT NULL,
  bytes INTEGER,
  sha256 TEXT,
  source TEXT,
  license TEXT,
  retrieved_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(paper_id, sha256)
);
CREATE INDEX IF NOT EXISTS idx_pdf_sha ON pdf_documents(sha256);

CREATE TABLE IF NOT EXISTS extracted_pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pdf_id INTEGER REFERENCES pdf_documents(id) ON DELETE CASCADE,
  page_number INTEGER NOT NULL,
  text TEXT,
  char_count INTEGER,
  method TEXT,
  UNIQUE(pdf_id, page_number)
);

CREATE TABLE IF NOT EXISTS citations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  citing_doi TEXT,
  cited_doi TEXT,
  provider TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(citing_doi, cited_doi, provider)
);

CREATE TABLE IF NOT EXISTS analysis_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER REFERENCES papers(id) ON DELETE CASCADE,
  analysis_type TEXT,
  payload_json TEXT,
  model TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS retrieval_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  arg TEXT,
  status TEXT DEFAULT 'pending',
  detail TEXT,
  started_at TEXT DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT
);
"""

FTS_DDL = """
CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
  title, abstract, journal_name, content='papers', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS papers_ai AFTER INSERT ON papers BEGIN
  INSERT INTO papers_fts(rowid, title, abstract, journal_name)
  VALUES (new.id, new.title, coalesce(new.abstract,''), coalesce(new.journal_name,''));
END;
CREATE TRIGGER IF NOT EXISTS papers_ad AFTER DELETE ON papers BEGIN
  INSERT INTO papers_fts(papers_fts, rowid, title, abstract, journal_name)
  VALUES ('delete', old.id, old.title, coalesce(old.abstract,''), coalesce(old.journal_name,''));
END;
CREATE TRIGGER IF NOT EXISTS papers_au AFTER UPDATE ON papers BEGIN
  INSERT INTO papers_fts(papers_fts, rowid, title, abstract, journal_name)
  VALUES ('delete', old.id, old.title, coalesce(old.abstract,''), coalesce(old.journal_name,''));
  INSERT INTO papers_fts(rowid, title, abstract, journal_name)
  VALUES (new.id, new.title, coalesce(new.abstract,''), coalesce(new.journal_name,''));
END;
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_initialized = False


def init_db(force: bool = False) -> dict[str, Any]:
    global _initialized
    if _initialized and not force:
        return {"status": "already_initialized", "path": str(DB_PATH)}
    with db() as conn:
        conn.executescript(DDL)
        try:
            conn.executescript(FTS_DDL)
            fts = True
        except sqlite3.OperationalError:
            fts = False
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        )
        conn.execute("INSERT INTO papers_fts(papers_fts) VALUES('rebuild')") if fts else None
    _initialized = True
    return {"status": "ok", "path": str(DB_PATH), "fts5": fts, "schema_version": SCHEMA_VERSION}


def norm_title(title: str) -> str:
    import re
    t = (title or "").lower()
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[^a-z0-9\u00c0-\u024f ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def upsert_paper(conn: sqlite3.Connection, rec: dict[str, Any]) -> int:
    """Simpan paper, dedupe via DOI lalu normalized title+year. Return paper id."""
    title = (rec.get("title") or "").strip()
    if not title:
        return 0
    doi = (rec.get("doi") or "").strip().lower() or None
    nt = norm_title(title)
    row = None
    if doi:
        row = conn.execute("SELECT id FROM papers WHERE doi=?", (doi,)).fetchone()
    if not row:
        row = conn.execute(
            "SELECT id FROM papers WHERE title_norm=? AND coalesce(year,0)=coalesce(?,0)",
            (nt, rec.get("year")),
        ).fetchone()
    fields = dict(
        doi=doi, title=title, title_norm=nt, year=rec.get("year"), abstract=rec.get("abstract"),
        language=rec.get("language"), type=rec.get("type"), journal_name=rec.get("journal_name"),
        cited_by_count=rec.get("cited_by_count"), is_oa=1 if rec.get("is_oa") else 0,
        oa_status=rec.get("oa_status"), best_pdf_url=rec.get("best_pdf_url"),
        best_landing_url=rec.get("best_landing_url"), license=rec.get("license"),
        openalex_id=rec.get("openalex_id"), source=rec.get("source"),
    )
    if row:
        pid = row["id"]
        sets = ", ".join(f"{k}=coalesce(?, {k})" for k in fields)
        conn.execute(
            f"UPDATE papers SET {sets}, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (*fields.values(), pid),
        )
        return pid
    cols = ", ".join(fields)
    qs = ", ".join("?" for _ in fields)
    cur = conn.execute(f"INSERT INTO papers ({cols}) VALUES ({qs})", tuple(fields.values()))
    return int(cur.lastrowid)


def log_job(kind: str, arg: str, status: str, detail: str = "") -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO retrieval_jobs(kind, arg, status, detail, finished_at) VALUES (?,?,?,?,CURRENT_TIMESTAMP)",
            (kind, arg, status, detail[:2000]),
        )


def stats() -> dict[str, int]:
    """Return row counts for the main tables (for health/status output)."""
    counts: dict[str, int] = {}
    with db() as conn:
        for table in ("papers", "journals", "authors", "pdf_documents", "extracted_pages"):
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
            counts[table] = int(row["c"])
    return counts
