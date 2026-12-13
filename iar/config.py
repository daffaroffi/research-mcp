"""Konfigurasi terpusat IAR (Indonesian Academic Research)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("IAR_DATA_DIR", "/root/research-data")).resolve()
DB_PATH = Path(os.environ.get("IAR_DB_PATH", str(ROOT / "database" / "research.db")))
PDF_DIR = ROOT / "pdf"
EXTRACT_DIR = ROOT / "extracted"
CACHE_DIR = ROOT / "cache"
LOG_DIR = ROOT / "logs"
EXPORT_DIR = ROOT / "exports"

CONTACT_EMAIL = os.environ.get("IAR_CONTACT_EMAIL", "gopix9262@gmail.com")
USER_AGENT = f"research-mcp/2.0 (mailto:{CONTACT_EMAIL})"
POLITE_UA = f"research-mcp/2.0 (mailto:{CONTACT_EMAIL})"

OPENALEX_BASE = os.environ.get("OPENALEX_BASE", "https://api.openalex.org")
OPENALEX_KEY = os.environ.get("OPENALEX_API_KEY", "").strip()
CROSSREF_BASE = "https://api.crossref.org"
UNPAYWALL_BASE = "https://api.unpaywall.org/v2"
S2_BASE = os.environ.get("S2_BASE", "https://api.semanticscholar.org/graph/v1")
S2_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
GARUDA_BASE = os.environ.get("GARUDA_BASE_URL", "https://garuda.kemdiktisaintek.go.id").rstrip("/")
SINTA_BASE = os.environ.get("SINTA_MCP_BASE_URL", "https://sinta.kemdiktisaintek.go.id").rstrip("/")
# SINTA memblokir IP non-Indonesia (403 awselb). Isi daftar proxy IP Indonesia, pisah koma.
SINTA_PROXIES = [p.strip() for p in os.environ.get("IAR_SINTA_PROXIES", "").split(",") if p.strip()]
# Auto-unduh pool proxy publik = opt-in. Default mati (policy rilis: pool milik operator).
SINTA_AUTO_PROXY = os.environ.get("IAR_SINTA_AUTO_PROXY", "").strip() in ("1", "true", "yes")

# --- lapisan HTTP: cache respons + keep-alive client
HTTP_CACHE_ENABLED = os.environ.get("IAR_HTTP_CACHE", "1").strip() not in ("0", "false", "no")
HTTP_CACHE_PATH = os.environ.get("IAR_HTTP_CACHE_PATH", str(CACHE_DIR / "http.db"))
HTTP_CACHE_TTL = int(os.environ.get("IAR_HTTP_CACHE_TTL", str(15 * 60)))
HTTP_CACHE_MAX_BODY = int(os.environ.get("IAR_HTTP_CACHE_MAX_BYTES", str(4 * 1024 * 1024)))

MAX_PDF_BYTES = int(os.environ.get("IAR_MAX_PDF_BYTES", str(50 * 1024 * 1024)))
HTTP_TIMEOUT = float(os.environ.get("IAR_HTTP_TIMEOUT", "30"))
CONNECT_TIMEOUT = float(os.environ.get("IAR_CONNECT_TIMEOUT", "10"))
CONCURRENCY = int(os.environ.get("IAR_CONCURRENCY", "4"))
# Batas tunggu Retry-After; di atas ini request langsung gagal (kuota habis, bukan error sementara).
MAX_RETRY_WAIT = float(os.environ.get("IAR_MAX_RETRY_WAIT", "3"))

# Field OpenAlex minimal untuk daftar hasil (291 KB → puluhan KB per halaman).
OPENALEX_SELECT = os.environ.get(
    "IAR_OPENALEX_SELECT",
    "id,doi,display_name,title,publication_year,type,language,primary_location,best_oa_location,"
    "open_access,cited_by_count,authorships,topics,referenced_works_count,concepts,abstract_inverted_index",
)

# LLM opsional untuk analisis naratif (dipakai hanya bila dikonfigurasi).
LLM_BASE = os.environ.get("IAR_LLM_BASE_URL", "")
LLM_KEY = os.environ.get("IAR_LLM_API_KEY", "")
LLM_MODEL = os.environ.get("IAR_LLM_MODEL", "")

for d in (DB_PATH.parent, PDF_DIR, EXTRACT_DIR, CACHE_DIR, LOG_DIR, EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)
