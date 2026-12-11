"""Ranking relevansi + dedupe lintas provider."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .db import norm_title

WEIGHTS = {
    "semantic": 0.40,
    "title": 0.20,
    "recency": 0.15,
    "completeness": 0.10,
    "source_quality": 0.10,
    "citations": 0.05,
}

SOURCE_QUALITY = {
    "garuda": 1.0, "openalex": 0.85, "crossref": 0.9, "unpaywall": 0.8,
    "semanticscholar": 0.75, "sinta": 1.0,
}


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2}


def title_score(query: str, title: str) -> float:
    q, t = _tokens(query), _tokens(title)
    if not q or not t:
        return 0.0
    inter = q & t
    return min(1.0, len(inter) / len(q)) * (1.0 if inter else 0.0)


def semantic_score(query: str, text: str) -> float:
    """Proxy leksikal (cosine token) karena tidak pakai model lokal."""
    q, t = _tokens(query), _tokens(text)
    if not q or not t:
        return 0.0
    dot = len(q & t)
    return dot / ((len(q) ** 0.5) * (len(t) ** 0.5)) * 3.0 if dot else 0.0


def recency_score(year: int | None) -> float:
    if not year:
        return 0.3
    now = datetime.now(timezone.utc).year
    age = max(0, now - int(year))
    return max(0.0, 1.0 - age / 25.0)


def completeness_score(rec: dict[str, Any]) -> float:
    keys = ["title", "abstract", "year", "doi", "journal_name"]
    have = sum(1 for k in keys if rec.get(k))
    bonus = 0.2 if rec.get("best_pdf_url") else 0.0
    return min(1.0, have / len(keys) + bonus)


def citation_score(count: int | None) -> float:
    if not count:
        return 0.0
    import math
    return min(1.0, math.log10(count + 1) / 3.0)


def score_record(query: str, rec: dict[str, Any]) -> float:
    sem = semantic_score(query, f"{rec.get('title','')} {rec.get('abstract','')}")
    sem = min(1.0, sem)
    parts = {
        "semantic": sem,
        "title": title_score(query, rec.get("title", "")),
        "recency": recency_score(rec.get("year")),
        "completeness": completeness_score(rec),
        "source_quality": SOURCE_QUALITY.get(rec.get("provider") or rec.get("source") or "", 0.5),
        "citations": citation_score(rec.get("cited_by_count")),
    }
    total = sum(WEIGHTS[k] * v for k, v in parts.items())
    rec["_score"] = round(total, 4)
    rec["_score_parts"] = {k: round(v, 3) for k, v in parts.items()}
    return total


def dedupe(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dedupe: DOI dulu, lalu normalized title + tahun."""
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for r in records:
        doi = (r.get("doi") or "").lower().strip()
        key = f"doi:{doi}" if doi else f"t:{norm_title(r.get('title',''))}|{r.get('year') or 0}"
        if key in by_key:
            cur = by_key[key]
            for k, v in r.items():
                if k.startswith("_"):
                    continue
                if v and not cur.get(k):
                    cur[k] = v
            cur["_providers"] = sorted(set(cur.get("_providers", []) + [r.get("provider", "?")]))
            continue
        rec = dict(r)
        rec["_providers"] = [r.get("provider", "?")]
        by_key[key] = rec
        order.append(key)
    return [by_key[k] for k in order]


def rank(query: str, records: list[dict[str, Any]], sort_by: str = "relevance") -> list[dict[str, Any]]:
    deduped = dedupe(records)
    for r in deduped:
        score_record(query, r)
    if sort_by == "recent":
        deduped.sort(key=lambda r: (r.get("year") or 0, r["_score"]), reverse=True)
    elif sort_by == "cited":
        deduped.sort(key=lambda r: (r.get("cited_by_count") or 0, r["_score"]), reverse=True)
    elif sort_by == "sinta":
        deduped.sort(key=lambda r: (r.get("sinta_rank") or "S9", -r["_score"]))
    elif sort_by == "fulltext":
        deduped.sort(key=lambda r: (bool(r.get("best_pdf_url")), r["_score"]), reverse=True)
    else:
        deduped.sort(key=lambda r: r["_score"], reverse=True)
    return deduped
