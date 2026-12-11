"""Adapter provider akademik: OpenAlex, Crossref, Unpaywall, Semantic Scholar, GARUDA, SINTA."""
from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

_SOUP = None


def _soup(html: str):
    """Import BeautifulSoup saat benar-benar dipakai (cold start -0.6 s)."""
    global _SOUP
    if _SOUP is None:
        from bs4 import BeautifulSoup as BS
        _SOUP = BS
    return _SOUP(html, "lxml")

from . import config as cfg
from . import http as h
from .db import norm_title

_CLIENTS_UNUSED = None


def client() -> httpx.AsyncClient:
    """JSON API client (OpenAlex/Crossref/Unpaywall/S2) — keep-alive bersama."""
    return h.client("polite", headers={"User-Agent": cfg.POLITE_UA, "Accept": "application/json"})


def garuda_client() -> httpx.AsyncClient:
    """GARUDA client — UA browser + gzip/br (terbukti 5.8x lebih cepat)."""
    return h.client(
        "garuda",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
        },
    )


async def _get_json(url: str, params: dict[str, Any] | None = None, headers: dict | None = None) -> Any:
    return await h.get_json(url, params=params, headers=headers)


# ------------------------------------------------------------------ OpenAlex
def _oa_params() -> dict[str, Any]:
    p: dict[str, Any] = {"mailto": cfg.CONTACT_EMAIL}
    if cfg.OPENALEX_KEY:
        p["api_key"] = cfg.OPENALEX_KEY
    return p


def _oa_work(w: dict[str, Any]) -> dict[str, Any]:
    loc = w.get("best_oa_location") or w.get("primary_location") or {}
    src = (w.get("primary_location") or {}).get("source") or {}
    return {
        "provider": "openalex",
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1],
        "doi": (w.get("doi") or "").replace("https://doi.org/", "").lower() or None,
        "title": w.get("display_name") or w.get("title") or "",
        "year": w.get("publication_year"),
        "type": w.get("type"),
        "language": w.get("language"),
        "journal_name": src.get("display_name"),
        "issn": (src.get("issn") or [])[:2],
        "cited_by_count": w.get("cited_by_count"),
        "is_oa": bool((w.get("open_access") or {}).get("is_oa")),
        "oa_status": (w.get("open_access") or {}).get("oa_status"),
        "best_pdf_url": loc.get("pdf_url"),
        "best_landing_url": loc.get("landing_page_url") or (w.get("open_access") or {}).get("oa_url"),
        "license": loc.get("license"),
        "abstract": invert_abstract(w.get("abstract_inverted_index")),
        "authors": [
            {
                "name": (a.get("author") or {}).get("display_name", ""),
                "openalex_id": ((a.get("author") or {}).get("id") or "").rsplit("/", 1)[-1],
                "orcid": ((a.get("author") or {}).get("orcid") or "").replace("https://orcid.org/", "") or None,
                "affiliation": ", ".join(
                    i.get("display_name", "") for i in (a.get("institutions") or [])[:1]
                ) or None,
            }
            for a in (w.get("authorships") or [])
        ],
        "topics": [t.get("display_name") for t in (w.get("topics") or [])[:5]],
        "refs_count": w.get("referenced_works_count"),
        "concepts": [c.get("display_name") for c in (w.get("concepts") or [])[:8]],
    }


def invert_abstract(inv: dict[str, list[int]] | None) -> str:
    if not inv:
        return ""
    pos: list[tuple[int, str]] = []
    for word, idxs in inv.items():
        for i in idxs:
            pos.append((i, word))
    pos.sort()
    return " ".join(w for _, w in pos)


async def openalex_search(
    query: str,
    year_from: int = 0,
    year_to: int = 0,
    limit: int = 10,
    language: str = "",
    sort_by: str = "relevance",
    oa_only: bool = False,
    extra_filter: str = "",
) -> dict[str, Any]:
    filters = []
    if year_from and year_to:
        filters.append(f"publication_year:{year_from}-{year_to}")
    elif year_from:
        filters.append(f"publication_year:{year_from}-")
    elif year_to:
        filters.append(f"publication_year:-{year_to}")
    if oa_only:
        filters.append("is_oa:true")
    if language:
        filters.append(f"language:{language}")
    if extra_filter:
        filters.append(extra_filter)
    sort = {
        "relevance": "relevance_score:desc",
        "recent": "publication_year:desc",
        "cited": "cited_by_count:desc",
    }.get(sort_by, "relevance_score:desc")
    data = await _get_json(
        f"{cfg.OPENALEX_BASE}/works",
        {
            **_oa_params(),
            "search": query.strip() or None,
            "filter": ",".join(filters) or None,
            "sort": sort,
            "per-page": max(1, min(limit, 50)),
            "select": cfg.OPENALEX_SELECT,
        },
    ) or {}
    return {
        "provider": "openalex",
        "total": (data.get("meta") or {}).get("count"),
        "results": [_oa_work(w) for w in data.get("results", [])],
    }


async def openalex_work(ident: str) -> dict[str, Any] | None:
    s = ident.strip()
    if re.fullmatch(r"W\d+", s, re.I):
        path = s.upper()
    elif re.fullmatch(r"10\.\d{4,9}/\S+", s):
        path = "https://doi.org/" + s
    elif s.startswith("http"):
        path = s
    else:
        return None
    w = await _get_json(f"{cfg.OPENALEX_BASE}/works/{path}", _oa_params())
    return _oa_work(w) if w else None


async def openalex_citations(ident: str, limit: int = 20) -> dict[str, Any]:
    s = ident.strip()
    if re.fullmatch(r"W\d+", s, re.I):
        cited = s.upper()
    else:
        # OpenAlex butuh DOI polos, bukan URL penuh ("cites:10.1371/...").
        cited = "doi:" + s.lower().replace("https://doi.org/", "").replace("doi:", "")
    data = await _get_json(
        f"{cfg.OPENALEX_BASE}/works",
        {**_oa_params(), "filter": f"cites:{cited}", "per-page": max(1, min(limit, 50)),
         "select": cfg.OPENALEX_SELECT},
    ) or {}
    return {"total": (data.get("meta") or {}).get("count"), "results": [_oa_work(w) for w in data.get("results", [])]}


async def openalex_batch_works(idents: list[str]) -> list[dict[str, Any]]:
    """Ambil banyak work dalam SATU request (5 DOI: 814 ms → 353 ms)."""
    dois: list[str] = []
    wids: list[str] = []
    for i in idents:
        s = i.strip()
        if re.fullmatch(r"W\d+", s, re.I):
            wids.append(s.upper())
        elif "10." in s:
            dois.append(s.lower().replace("https://doi.org/", "").replace("doi:", ""))
    filters = []
    if dois:
        filters.append("doi:" + "|".join(dois))
    if wids:
        filters.append("openalex_id:" + "|".join(wids))
    if not filters:
        return []
    data = await _get_json(
        f"{cfg.OPENALEX_BASE}/works",
        {**_oa_params(), "filter": ",".join(filters), "per-page": 50, "select": cfg.OPENALEX_SELECT},
    ) or {}
    return [_oa_work(w) for w in data.get("results", [])]


# ------------------------------------------------------------------ Crossref
async def crossref_doi(doi: str) -> dict[str, Any] | None:
    d = doi.strip().lower().replace("https://doi.org/", "")
    data = await _get_json(f"{cfg.CROSSREF_BASE}/works/{d}")
    return _cr_work(data["message"]) if data and "message" in data else None


def _cr_work(m: dict[str, Any]) -> dict[str, Any]:
    authors = []
    for a in m.get("author") or []:
        name = " ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "")
        authors.append({
            "name": name,
            "orcid": (a.get("ORCID") or "").replace("http://orcid.org/", "") or None,
            "affiliation": ", ".join(x.get("name", "") for x in (a.get("affiliation") or [])[:1]) or None,
        })
    date_parts = ((m.get("published") or m.get("issued") or {}).get("date-parts") or [[None]])[0]
    year = date_parts[0] if date_parts else None
    return {
        "provider": "crossref",
        "doi": (m.get("DOI") or "").lower(),
        "title": (m.get("title") or [""])[0],
        "year": year,
        "published": "-".join(str(x) for x in date_parts if x),
        "type": m.get("type"),
        "container": (m.get("container-title") or [""])[0],
        "publisher": m.get("publisher"),
        "issn": m.get("ISSN") or [],
        "license": [
            {"url": l.get("URL"), "content_version": l.get("content-version")}
            for l in (m.get("license") or [])
        ],
        "authors": authors,
        "url": m.get("URL"),
        "references_count": m.get("reference-count"),
        "is_referenced_by_count": m.get("is-referenced-by-count"),
        "abstract": re.sub(r"<[^>]+>", " ", m.get("abstract") or "").strip() or "",
    }


async def crossref_match_title(title: str, author: str = "", limit: int = 5) -> dict[str, Any]:
    params: dict[str, Any] = {"query.bibliographic": title, "rows": max(1, min(limit, 10))}
    if author:
        params["query.author"] = author
    data = await _get_json(f"{cfg.CROSSREF_BASE}/works", params) or {}
    items = data.get("message", {}).get("items", [])
    return {"provider": "crossref", "results": [_cr_work(m) for m in items]}


# ------------------------------------------------------------------ Unpaywall
async def unpaywall(doi: str) -> dict[str, Any] | None:
    d = doi.strip().lower().replace("https://doi.org/", "")
    data = await _get_json(f"{cfg.UNPAYWALL_BASE}/{d}", {"email": cfg.CONTACT_EMAIL})
    if not data:
        return None
    best = data.get("best_oa_location") or {}
    locs = []
    for loc in data.get("oa_locations") or []:
        locs.append({
            "host_type": loc.get("host_type"),
            "url": loc.get("url"),
            "url_for_pdf": loc.get("url_for_pdf"),
            "url_for_landing_page": loc.get("url_for_landing_page"),
            "version": loc.get("version"),
            "license": loc.get("license"),
            "repository_institution": loc.get("repository_institution"),
        })
    return {
        "provider": "unpaywall",
        "doi": data.get("doi"),
        "title": data.get("title"),
        "year": data.get("year"),
        "journal": data.get("journal_name"),
        "is_oa": data.get("is_oa"),
        "oa_status": data.get("oa_status"),
        "best": {
            "host_type": best.get("host_type"),
            "pdf": best.get("url_for_pdf"),
            "landing": best.get("url_for_landing_page") or best.get("url"),
            "license": best.get("license"),
            "version": best.get("version"),
        } if best else None,
        "locations": locs,
        "published_date": data.get("published_date"),
    }


# ------------------------------------------------------- Semantic Scholar
def _s2_headers() -> dict[str, str]:
    return {"x-api-key": cfg.S2_KEY} if cfg.S2_KEY else {}


async def s2_paper(ident: str, fields: str = "title,abstract,year,venue,authors,externalIds,openAccessPdf,citationCount,referenceCount,publicationTypes,journal") -> dict | None:
    s = ident.strip()
    key = s if s.startswith(("DOI:", "ARXIV:", "CorpusId:", "PMID:")) else (
        "DOI:" + s.lower().replace("https://doi.org/", "")
    )
    try:
        return await _get_json(f"{cfg.S2_BASE}/paper/{key}", {"fields": fields}, _s2_headers())
    except httpx.HTTPError:
        return None


async def s2_references(ident: str, limit: int = 20) -> dict[str, Any]:
    s = ident.strip()
    key = s if s.startswith("DOI:") else "DOI:" + s.lower().replace("https://doi.org/", "")
    try:
        data = await _get_json(
            f"{cfg.S2_BASE}/paper/{key}/references",
            {"fields": "title,year,externalIds,authors", "limit": max(1, min(limit, 100))},
            _s2_headers(),
        )
        return {"provider": "semanticscholar", "results": [d.get("citedPaper") for d in (data or {}).get("data", [])]}
    except httpx.HTTPError as e:
        return {"provider": "semanticscholar", "error": str(e), "results": []}


async def s2_citations(ident: str, limit: int = 20) -> dict[str, Any]:
    s = ident.strip()
    key = s if s.startswith("DOI:") else "DOI:" + s.lower().replace("https://doi.org/", "")
    try:
        data = await _get_json(
            f"{cfg.S2_BASE}/paper/{key}/citations",
            {"fields": "title,year,externalIds,authors", "limit": max(1, min(limit, 100))},
            _s2_headers(),
        )
        return {"provider": "semanticscholar", "results": [d.get("citingPaper") for d in (data or {}).get("data", [])]}
    except httpx.HTTPError as e:
        return {"provider": "semanticscholar", "error": str(e), "results": []}


# ------------------------------------------------------------------- GARUDA
def _clean(t: str | None) -> str:
    return re.sub(r"\s+", " ", (t or "")).strip()


def parse_garuda_articles(html: str, limit: int = 20) -> list[dict[str, Any]]:
    soup = _soup(html)
    out = []
    for item in soup.select("div.article-item"):
        a = item.select_one("a.title-article")
        if not a:
            continue
        href = a.get("href", "")
        m = re.search(r"/documents/detail/(\d+)", href)
        subs = [_clean(x.get_text(" ", strip=True)) for x in item.select("xmp.subtitle-article")]
        rec = {
            "provider": "garuda",
            "garuda_id": m.group(1) if m else None,
            "title": _clean(a.get_text(" ", strip=True)),
            "authors": [{"name": _clean(x.get_text(" ", strip=True))} for x in item.select("a.author-article")],
            "journal_name": subs[0] if subs else "",
            "publisher": subs[1] if len(subs) > 1 else "",
            "url": cfg.GARUDA_BASE + href,
            "pdf_url": None,
            "landing": None,
            "issn": "",
            "year": None,
        }
        m2 = re.search(r"(19|20)\d{2}", rec["journal_name"])
        if m2:
            rec["year"] = int(m2.group(0))
        for link in item.select("a"):
            h = link.get("href", "")
            label = _clean(link.get_text(" ", strip=True)).lower()
            if "download.garuda" in h:
                rec["pdf_url"] = h
            elif "article/download" in h:
                rec["pdf_url"] = rec["pdf_url"] or h
            elif "article/view" in h:
                rec["landing"] = h
            if "full pdf" in label and h:
                rec["pdf_url"] = h
        out.append(rec)
        if len(out) >= limit:
            break
    return out


async def garuda_search(query: str, page: int = 1, limit: int = 20, field: str = "title",
                       year_from: int = 0, year_to: int = 0, pdf_only: bool = False) -> dict[str, Any]:
    params: dict[str, Any] = {"q": query.strip(), "select": field, "page": max(1, page)}
    if year_from:
        params["from"] = year_from
    if year_to:
        params["to"] = year_to
    if pdf_only:
        params["pdf"] = 1
    r = await h.get_text(f"{cfg.GARUDA_BASE}/documents", params=params, host_key="garuda")
    if r["status"] != 200:
        return {"provider": "garuda", "error": f"HTTP {r['status']}", "results": [], "accessible": False}
    soup = _soup(r["text"])
    pages = [int(m.group(1)) for a in soup.select("a[href*='page=']")
             if (m := re.search(r"page=(\d+)", a.get("href", "")))]
    return {
        "provider": "garuda",
        "accessible": True,
        "page": page,
        "pages_available": max(pages) if pages else 1,
        "results": parse_garuda_articles(r["text"], limit=limit),
    }


async def garuda_article(art_id: str) -> dict[str, Any] | None:
    m = re.search(r"(\d+)", str(art_id))
    if not m:
        return None
    aid = m.group(1)
    r = await h.get_text(f"{cfg.GARUDA_BASE}/documents/detail/{aid}", host_key="garuda")
    if r["status"] != 200:
        return {"provider": "garuda", "error": f"HTTP {r['status']}", "garuda_id": aid}
    soup = _soup(r["text"])
    xs = [_clean(x.get_text(" ", strip=True)) for x in soup.select("div.article-display xmp")]
    abstract = ""
    ab = soup.select_one("xmp.abstract-article")
    if ab:
        abstract = _clean(ab.get_text(" ", strip=True))
    keywords = ""
    if "Keywords:" in abstract:
        abstract, _, kw = abstract.partition("Keywords:")
        keywords = kw.strip()
        abstract = abstract.strip()
    links: dict[str, str] = {}
    for a in soup.select("a[href]"):
        h = a.get("href", "")
        if "download.garuda" in h:
            links["garuda_pdf"] = h
        elif re.search(r"article/download", h):
            links.setdefault("download_original", h)
        elif re.search(r"article/view", h):
            links.setdefault("original_source", h)
        elif "/journal/view/" in h:
            links.setdefault("journal", cfg.GARUDA_BASE + h)
    jn = soup.select_one("a[href*='/journal/view/'] xmp")
    doi = ""
    mdoi = re.search(r"10\.\d{4,9}/[^\s\"'<>]+", r["text"])
    if mdoi:
        doi = mdoi.group(0).rstrip(".,;)")
    return {
        "provider": "garuda",
        "garuda_id": aid,
        "title": xs[2] if len(xs) > 2 else (xs[-1] if xs else ""),
        "journal_name": xs[0] if xs else "",
        "issue": xs[1] if len(xs) > 1 else "",
        "authors": [{"name": _clean(a.get_text(" ", strip=True))}
                    for a in soup.select("div.article-display a[href*='/author/view/']")],
        "abstract": abstract,
        "keywords": keywords,
        "doi": doi or None,
        "url": f"{cfg.GARUDA_BASE}/documents/detail/{aid}",
        "journal_url": (cfg.GARUDA_BASE + jn.parent.get("href") if False else None),
        "links": links,
    }


# -------------------------------------------------------------------- SINTA
SINTA_ACCREDITATION_ORDER = ["S1", "S2", "S3", "S4", "S5", "S6"]


_sinta_proxy_ok: str | None = None
_SINTA_CACHE = None


def _sinta_pool_file():
    return cfg.CACHE_DIR / "sinta_proxy_pool.txt"


async def _refresh_pool(force: bool = False) -> list[str]:
    """Ambil daftar proxy IP Indonesia dari proxyscrape (cache 6 jam), gabung dengan env."""
    import time
    f = _sinta_pool_file()
    pool: list[str] = []
    fresh = f.exists() and (time.time() - f.stat().st_mtime) < 6 * 3600
    if fresh and not force:
        pool = [l.strip() for l in f.read_text().splitlines() if l.strip()]
    if not pool and cfg.SINTA_AUTO_PROXY:
        try:
            r = await h.get_text("https://api.proxyscrape.com/v4/free-proxy-list/get",
                                 params={"request": "display_proxies", "country": "id",
                                         "proxy_format": "ipport", "format": "text",
                                         "protocol": "http"},
                                 host_key="proxy-list", timeout=25.0, use_cache=False)
            if r["status"] == 200:
                pool = [l.strip() for l in r["text"].split() if ":" in l]
                f.write_text("\n".join(pool))
        except Exception:
            pass
    merged = list(dict.fromkeys(list(cfg.SINTA_PROXIES) + pool))
    return merged[:120]


def _sinta_cache_path():
    return cfg.CACHE_DIR / "sinta_proxies.json"


def _load_sinta_cache() -> None:
    global _SINTA_CACHE
    if _SINTA_CACHE is not None:
        return
    _SINTA_CACHE = {}
    try:
        import json as _json
        raw = _json.loads(_sinta_cache_path().read_text())
        if isinstance(raw, dict):
            _SINTA_CACHE = {k: v for k, v in raw.items() if isinstance(v, (int, float))}
    except Exception:
        pass


def _save_sinta_cache() -> None:
    try:
        import json as _json
        _sinta_cache_path().write_text(_json.dumps(_SINTA_CACHE or {}))
    except Exception:
        pass


def _sinta_ua() -> dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
    }


def _client_via(px: str | None) -> httpx.AsyncClient:
    kw: dict[str, Any] = {}
    if px:
        kw["proxy"] = px if "://" in px else f"http://{px}"
    return httpx.AsyncClient(headers=_sinta_ua(), timeout=httpx.Timeout(30.0, connect=10.0),
                             follow_redirects=True, **kw)


async def _sinta_probe(px: str) -> tuple[str, bool, float]:
    """Cek cepat: proxy bisa buka SINTA dan hasilnya benar-benar SINTA."""
    import time
    t0 = time.time()
    try:
        async with _client_via(px) as c:
            r = await c.get(f"{cfg.SINTA_BASE}/journals", params={"q": "25032801"}, timeout=8)
            ok = r.status_code == 200 and "Total Journals" in r.text
    except Exception:
        ok = False
    return px, ok, round(time.time() - t0, 1)


async def _sinta_candidates(refresh: bool = False) -> list[str | None]:
    """Urutan jalur SINTA. Proxy bebas mati cepat → probe paralel lalu cache yang hidup."""
    global _sinta_proxy_ok
    _load_sinta_cache()
    pool = await _refresh_pool(force=refresh)
    if not pool:
        return [None]
    need_probe = [p for p in pool if p not in _SINTA_CACHE]
    if refresh or not _SINTA_CACHE or need_probe and len(_SINTA_CACHE) < 2:
        todo = need_probe if need_probe else pool
        res = await asyncio.gather(*[_sinta_probe(p) for p in todo[:60]])
        for px, ok, dt in res:
            if ok:
                _SINTA_CACHE[px] = dt
            else:
                _SINTA_CACHE.pop(px, None)
        _save_sinta_cache()
    alive = sorted(_SINTA_CACHE, key=lambda k: _SINTA_CACHE[k])
    return alive or [None]


async def _sinta_get(path: str, params: dict[str, Any] | None = None,
                     tries: int = 2, data: dict[str, Any] | None = None) -> tuple[Any | None, str]:
    """GET (atau POST bila data diberikan) halaman SINTA lewat proxy Indonesia pertama yang berhasil."""
    notes: list[str] = []
    ckey = h._key("GET" if data is None else "POST", cfg.SINTA_BASE + path, params, data)
    hit = h.cache_get(ckey, 6 * 3600)
    if hit:
        class _Cached:
            def __init__(self, payload):
                self.text = payload["content"].decode("utf-8", "replace")
                self.status_code = payload["status"]
                self.url = payload["url"]
        return _Cached(hit), "cache"
    for attempt in range(tries):
        cands = await _sinta_candidates(refresh=attempt > 0)
        for px in cands:
            try:
                async with _client_via(px) as c:
                    if data is not None:
                        r = await c.post(f"{cfg.SINTA_BASE}{path}", params=params, data=data)
                    else:
                        r = await c.get(f"{cfg.SINTA_BASE}{path}", params=params)
            except httpx.HTTPError as e:
                notes.append(f"{px or 'direct'}: {type(e).__name__}")
                if px:
                    _SINTA_CACHE.pop(px, None)
                continue
            if r.status_code == 200 and len(r.text) > 3000:
                if px:
                    _SINTA_CACHE[px] = _SINTA_CACHE.get(px, 99)
                    _save_sinta_cache()
                h.cache_put(ckey, str(r.url), r.status_code, {}, r.content)
                return r, f"via {px or 'direct'}"
            notes.append(f"{px or 'direct'}: HTTP {r.status_code}")
            if px and r.status_code in (403, 429):
                _SINTA_CACHE.pop(px, None)
    return None, "; ".join(notes[:4]) or "tidak ada jalur"


def _sinta_cards(soup) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for c in soup.select("div.list-item"):
        a = c.select_one("div.affil-name a")
        if not a:
            continue
        href = a.get("href", "")
        rank_el = c.select_one("span.num-stat.accredited")
        rank = None
        if rank_el:
            m = re.search(r"\bS([1-6])\b", rank_el.get_text(" ", strip=True))
            rank = f"S{m.group(1)}" if m else None
        body = _clean(c.get_text(" ", strip=True))
        cards.append({
            "name": _clean(a.get_text(" ", strip=True)),
            "url": href if href.startswith("http") else cfg.SINTA_BASE + href,
            "sinta_rank": rank,
            "issn_found": re.findall(r"\b\d{4}-?\d{3}[\dXx]\b", body)[:4],
            "publisher": _clean((c.select_one("div.affil-loc") or c).get_text(" ", strip=True))[:120],
        })
    return cards


def _sinta_history(html: str) -> dict[str, Any]:
    """Ambil tabel History Accreditation dari halaman profil jurnal."""
    soup = _soup(html)
    out: dict[str, Any] = {"current": None, "by_year": {}}
    for el in soup.select("span.num-stat.accredited, div.accredited"):
        m = re.search(r"\bS([1-6])\b", el.get_text(" ", strip=True))
        if m:
            out["current"] = f"S{m.group(1)}"
            break
    for table in soup.select("table"):
        years = [td.get_text(strip=True) for td in table.select("tr:first-child td")]
        if not years or not all(re.fullmatch(r"20\d{2}", y or "") for y in years):
            continue
        cells = table.select("tr:nth-child(2) td")
        for y, td in zip(years, cells):
            t = td.get("title") or ""
            m = re.search(r"S(?:inta)?\s*([1-6])", t, re.I)
            out["by_year"][y] = f"S{m.group(1)}" if m else None
        break
    return out


async def sinta_search_journals(query: str = "", ranks: list[str] | None = None,
                              limit: int = 20, pages: int = 1,
                              max_pages: int = 10) -> dict[str, Any]:
    """Cari jurnal di SINTA (langsung, via proxy ID) lalu filter peringkat S1..S6.

    pages: ambil berapa halaman hasil (lintas halaman, dedupe). max_pages membatasi bila pages=0 (auto).
    """
    out: dict[str, Any] = {"provider": "sinta", "query": query, "count": 0, "results": [],
                           "pages_fetched": 0, "note": "", "errors": []}
    cards_all: list[dict[str, Any]] = []
    seen: set[str] = set()
    routes: list[str] = []
    page = 1
    want_pages = max_pages if pages <= 0 else pages
    while page <= want_pages:
        params = {"q": query}
        if page > 1:
            params["page"] = page
        try:
            r, route = await _sinta_get("/journals", params, tries=3)
        except Exception as e:
            out["errors"].append(f"page{page}: {type(e).__name__}: {e}")
            break
        if r is None:
            out["errors"].append(f"page{page}: {route}")
            break
        routes.append(route)
        batch = _sinta_cards(_soup(r.text))
        out["pages_fetched"] += 1
        out["source_url"] = str(r.url)
        new = 0
        for c in batch:
            key = (c.get("name") or "").strip().lower()
            if key and key not in seen:
                seen.add(key)
                cards_all.append(c)
                new += 1
        if not batch or new == 0:
            break
        page += 1
    if ranks:
        want = {x.upper().replace("SINTA", "S").strip() for x in ranks}
        cards_all = [c for c in cards_all if (c.get("sinta_rank") or "") in want]
    out["count"] = len(cards_all)
    out["results"] = cards_all[: max(1, min(int(limit), 100))]
    out["route"] = routes[0] if routes else None
    out["note"] = ("Peringkat diambil dari badge 'S-N Accredited' di halaman hasil SINTA; "
                   "pakai verify_sinta_journal(issn=...) untuk masa berlaku per tahun.")
    if not out["errors"]:
        out.pop("errors")
    return out


async def sinta_check(issn: str = "", eissn: str = "", name: str = "", with_history: bool = True) -> dict[str, Any]:
    """Cek akreditasi SINTA. Return status jelas: verified/unambiguous/unverified/unavailable."""
    q = (issn or eissn or name).strip()
    result: dict[str, Any] = {
        "provider": "sinta",
        "query": {"issn": issn, "eissn": eissn, "name": name},
        "source_url": cfg.SINTA_BASE,
        "verified_at": None,
        "verification_status": "unverified",
        "confidence": 0.0,
        "note": "",
    }
    if not q:
        result["note"] = "perlu issn/eissn/nama"
        return result
    r, route = await _sinta_get("/journals", {"q": q})
    if r is None:
        result["verification_status"] = "unavailable"
        result["note"] = f"SINTA tidak dapat diakses — {route} (proxy IP Indonesia belum dikonfigurasi?)"
        return result
    result["source_url"] = str(r.url)
    result["verified_at"] = _now()
    result["route"] = route
    matches = _sinta_cards(_soup(r.text))
    if name and not issn and not eissn:
        matches = [m for m in matches if name.lower() in m["name"].lower()] or matches
    if not matches:
        result["note"] = "tidak ada kecocokan di SINTA"
        return result
    want = {x.replace("-", "").lower() for x in (issn, eissn) if x}
    exact = [m for m in matches if want & {i.replace("-", "").lower() for i in m["issn_found"]}]
    chosen = exact[0] if exact else matches[0]
    if exact:
        status, conf = "verified", 0.9
    elif len(matches) == 1 and name and name.lower() in chosen["name"].lower():
        status, conf = "verified", 0.6
    else:
        status, conf = "ambiguous", 0.4
    result.update({
        "journal": chosen,
        "matches": matches[:5],
        "verification_status": status,
        "confidence": conf,
        "sinta_rank": chosen.get("sinta_rank"),
    })
    if with_history:
        try:
            hr, hr_route = await _sinta_get(f"/journals/profile/{chosen['url'].rstrip('/').split('/')[-1]}", tries=3)
            if hr is not None:
                hist = _sinta_history(hr.text)
                result["accreditation_period"] = hist.get("by_year") or None
                if hist.get("current"):
                    result["sinta_rank"] = hist["current"]
                    result["journal"]["sinta_rank"] = hist["current"]
        except Exception as e:  # riwayat opsional, jangan gagalkan verifikasi
            result["history_note"] = f"{type(e).__name__}: {e}"
    return result


def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
