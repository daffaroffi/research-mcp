"""Pencarian jurnal: GARUDA (live) + OpenAlex sources + normalisasi ISSN."""
from __future__ import annotations

import re
from typing import Any

from . import config as cfg
from . import http as h
from .providers import _clean, _get_json, _oa_params, _soup, garuda_client

ISSN_RE = re.compile(r"\b(\d{4})-?(\d{3}[\dXx])\b")


def norm_issn(s: str | None) -> str | None:
    if not s:
        return None
    m = ISSN_RE.search(s.replace(" ", ""))
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2).upper()}"


def extract_issns(text: str) -> dict[str, str]:
    out = {"issn": "", "eissn": ""}
    if not text:
        return out
    m1 = re.search(r"ISSN\s*[:=]?\s*(\d{4}-?\d{3}[\dXx])", text, re.I)
    m2 = re.search(r"E-?ISSN\s*[:=]?\s*(\d{4}-?\d{3}[\dXx])", text, re.I)
    m3 = re.search(r"p-?ISSN\s*[:=]?\s*(\d{4}-?\d{3}[\dXx])", text, re.I)
    if m1:
        out["issn"] = norm_issn(m1.group(1)) or ""
    if m3:
        out["issn"] = out["issn"] or (norm_issn(m3.group(1)) or "")
    if m2:
        out["eissn"] = norm_issn(m2.group(1)) or ""
    if not out["issn"] and not out["eissn"]:
        allf = ISSN_RE.findall(text)
        if allf:
            out["issn"] = norm_issn(f"{allf[0][0]}-{allf[0][1]}") or ""
            if len(allf) > 1:
                out["eissn"] = norm_issn(f"{allf[1][0]}-{allf[1][1]}") or ""
    return out


async def garuda_journals(query: str = "", page: int = 1, limit: int = 20) -> dict[str, Any]:
    r = await h.get_text(f"{cfg.GARUDA_BASE}/journal", params={"q": query.strip(), "page": max(1, page)}, host_key="garuda")
    if r["status"] != 200:
        return {"provider": "garuda", "accessible": False, "error": f"HTTP {r['status']}", "results": []}
    soup = _soup(r["text"])
    out = []
    for a in soup.select("a.title-journal"):
        href = a.get("href", "")
        m = re.search(r"/journal/view/(\d+)", href)
        node = a
        body = ""
        for _ in range(4):
            if node.parent is None:
                break
            node = node.parent
            t = _clean(node.get_text(" | ", strip=True))
            if len(t) > len(_clean(a.get_text(" ", strip=True))) + 20:
                body = t
                break
        parts = [p.strip() for p in body.split(" | ") if p.strip()]
        publisher = ""
        for i, p in enumerate(parts):
            if p.upper() == "JOURNAL" and i + 1 < len(parts):
                publisher = parts[i + 1]
                break
        issns = extract_issns(body.replace(" ", ""))
        out.append({
            "provider": "garuda",
            "garuda_id": m.group(1) if m else None,
            "name": _clean(a.get_text(" ", strip=True)),
            "publisher": " ".join(parts[1:2]) if len(parts) > 1 else "",
            "publisher_alt": publisher,
            "subject": " | ".join(parts[parts.index("JOURNAL") + 2:]) if "JOURNAL" in parts else "",
            "issn": issns["issn"],
            "eissn": issns["eissn"],
            "url": cfg.GARUDA_BASE + href if href.startswith("/") else href,
        })
        if len(out) >= limit:
            break
    return {"provider": "garuda", "accessible": True, "page": page, "results": out}


async def garuda_journal(jid: str) -> dict[str, Any] | None:
    m = re.search(r"(\d+)", str(jid))
    if not m:
        return None
    r = await h.get_text(f"{cfg.GARUDA_BASE}/journal/view/{m.group(1)}", host_key="garuda")
    if r["status"] != 200:
        return {"provider": "garuda", "error": f"HTTP {r['status']}", "garuda_id": m.group(1)}
    soup = _soup(r["text"])
    title = soup.select_one("div.j-meta-title, h1")
    abbrev = soup.select_one("div.j-meta-abbrev")
    body = _clean(soup.get_text(" ", strip=True))
    issns = extract_issns(body)
    pub = re.search(r"Published by\s*(.{3,120}?)(?:Contact|$)", body, re.I)
    site = re.search(r"Website\s*:?\s*(https?://\S+)", body, re.I)
    return {
        "provider": "garuda",
        "garuda_id": m.group(1),
        "name": _clean(title.get_text(" ", strip=True)) if title else "",
        "abbrev": _clean(abbrev.get_text(" ", strip=True))[:200] if abbrev else "",
        "publisher": _clean(pub.group(1)) if pub else "",
        "homepage": site.group(1) if site else "",
        "issn": issns["issn"],
        "eissn": issns["eissn"],
        "url": f"{cfg.GARUDA_BASE}/journal/view/{m.group(1)}",
    }


async def openalex_sources(query: str = "", issn: str = "", limit: int = 10) -> dict[str, Any]:
    filt = f"issn:{norm_issn(issn)}" if issn else ""
    params = {**_oa_params(), "search": query or None, "filter": filt or None,
              "per-page": max(1, min(limit, 25))}
    data = await _get_json(f"{cfg.OPENALEX_BASE}/sources", params) or {}
    out = []
    for s in data.get("results", []):
        stats = s.get("summary_stats") or {}
        issn_list = s.get("issn") or []
        out.append({
            "provider": "openalex",
            "openalex_id": (s.get("id") or "").rsplit("/", 1)[-1],
            "name": s.get("display_name"),
            "issn": norm_issn(issn_list[0]) if issn_list else "",
            "eissn": norm_issn(issn_list[1]) if len(issn_list) > 1 else "",
            "issn_all": issn_list,
            "publisher": s.get("host_organization_name"),
            "is_oa": s.get("is_oa"),
            "works_count": s.get("works_count"),
            "h_index": stats.get("h_index"),
            "apc_usd": s.get("apc_usd"),
            "homepage": s.get("homepage_url"),
        })
    return {"provider": "openalex", "total": (data.get("meta") or {}).get("count"), "results": out}
