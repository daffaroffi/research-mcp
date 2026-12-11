"""research-mcp — MCP server (FastMCP).

Kapabilitas: pencarian paper (GARUDA/OpenAlex/Crossref/S2), jurnal Indonesia + verifikasi SINTA,
verifikasi metadata, cari PDF OA legal, unduh + validasi PDF, ekstraksi per halaman,
analisis paper, perbandingan, dan literature review berbasis bukti.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from typing import Any, Literal

from fastmcp import FastMCP

from iar import analysis as ana
from iar import config as cfg
from iar import http as h
from iar import journals as jrn
from iar import litreview as lr
from iar import pdf as pdfmod
from iar import providers as prov
from iar import ranking
from iar.db import db, init_db, norm_title, upsert_paper

mcp = FastMCP("research-mcp")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _persist(rec: dict[str, Any]) -> int:
    if not rec.get("best_pdf_url") and rec.get("pdf_url"):
        rec["best_pdf_url"] = rec["pdf_url"]
    if not rec.get("best_landing_url"):
        rec["best_landing_url"] = rec.get("landing") or rec.get("url")
    with db() as conn:
        pid = upsert_paper(conn, rec)
        for pos, a in enumerate(rec.get("authors") or []):
            nm = (a.get("name") or "").strip()
            if not nm:
                continue
            nn = norm_title(nm)
            row = conn.execute("SELECT id FROM authors WHERE name_norm=? LIMIT 1", (nn,)).fetchone()
            if row:
                aid = row["id"]
            else:
                cur = conn.execute(
                    "INSERT INTO authors(name, name_norm, orcid, openalex_id, affiliation) VALUES (?,?,?,?,?)",
                    (nm, nn, a.get("orcid"), a.get("openalex_id"), a.get("affiliation")),
                )
                aid = cur.lastrowid
            conn.execute(
                "INSERT OR IGNORE INTO paper_authors(paper_id, author_id, position) VALUES (?,?,?)",
                (pid, aid, pos),
            )
        if rec.get("provider"):
            conn.execute(
                "INSERT OR IGNORE INTO paper_sources(paper_id, provider, provider_id, url) VALUES (?,?,?,?)",
                (pid, rec["provider"], rec.get("openalex_id") or rec.get("garuda_id") or rec.get("doi"),
                 rec.get("best_landing_url") or rec.get("url")),
            )
    return pid


def _paper_by_id(paper_id: int) -> dict[str, Any] | None:
    with db() as conn:
        r = conn.execute("SELECT * FROM papers WHERE id=?", (paper_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        pdf = conn.execute(
            "SELECT id, path, sha256, bytes, url FROM pdf_documents WHERE paper_id=? ORDER BY id DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        d["pdf"] = dict(pdf) if pdf else None
        d["authors"] = [dict(x) for x in conn.execute(
            "SELECT a.name, a.orcid FROM paper_authors pa JOIN authors a ON a.id=pa.author_id "
            "WHERE pa.paper_id=? ORDER BY pa.position", (paper_id,)).fetchall()]
    return d


async def _resolve_paper_async(paper_id: int | str) -> dict[str, Any] | None:
    if isinstance(paper_id, int) or str(paper_id).isdigit():
        p = _paper_by_id(int(paper_id))
        if p:
            return p
    ident = str(paper_id)
    try:
        rec = await prov.openalex_work(ident)
    except Exception:
        rec = None
    if rec:
        pid = _persist(rec)
        return _paper_by_id(pid)
    return None


def _resolve_paper(paper_id: int | str) -> dict[str, Any] | None:
    if isinstance(paper_id, int) or str(paper_id).isdigit():
        return _paper_by_id(int(paper_id))
    return None


# --------------------------------------------------------------------- tools
@mcp.tool
async def search_papers(
    query: str,
    year_from: int = 0,
    year_to: int = 0,
    sources: list[str] | None = None,
    limit: int = 10,
    language: str = "",
    sort_by: Literal["relevance", "recent", "cited", "sinta", "fulltext"] = "relevance",
) -> dict[str, Any]:
    """Cari paper lintas sumber akademik (dedupe DOI → judul+tahun) dan ranking relevansi.

    sources: "garuda" (default, Indonesia), "openalex", "crossref", "semanticscholar".
    Hasil disimpan ke SQLite dan mengembalikan paper_id untuk dipakai tool lain.
    """
    init_db()
    srcs = [s.lower() for s in (sources or ["garuda", "openalex"]) if s]
    limit = max(1, min(int(limit), 50))
    collected: list[dict[str, Any]] = []
    errors: dict[str, str] = {}

    async def _one(s: str):
        try:
            if s == "garuda":
                g = await prov.garuda_search(query, limit=limit, year_from=year_from, year_to=year_to)
                if not g.get("accessible", True):
                    errors["garuda"] = g.get("error", "tidak dapat diakses")
                return g.get("results", [])
            if s == "openalex":
                oa = await prov.openalex_search(query, year_from, year_to, limit, language, sort_by)
                return oa.get("results", [])
            if s == "crossref":
                cr = await prov.crossref_match_title(query, limit=limit)
                return [{
                    "provider": "crossref", "doi": r["doi"], "title": r["title"], "year": r["year"],
                    "journal_name": r["container"], "abstract": r["abstract"],
                    "authors": r["authors"], "best_landing_url": r["url"],
                    "cited_by_count": r["is_referenced_by_count"],
                } for r in cr.get("results", [])]
            if s == "semanticscholar":
                data = await prov.h.get_json(
                    f"{cfg.S2_BASE}/paper/search",
                    params={"query": query, "limit": limit,
                            "fields": "title,abstract,year,venue,authors,externalIds,openAccessPdf,citationCount"},
                    headers=prov._s2_headers(), host_key="s2",
                ) or {}
                return [{
                    "provider": "semanticscholar",
                    "doi": ((it.get("externalIds") or {}).get("DOI") or "").lower() or None,
                    "title": it.get("title") or "", "year": it.get("year"),
                    "journal_name": it.get("venue"), "abstract": it.get("abstract") or "",
                    "cited_by_count": it.get("citationCount"),
                    "best_pdf_url": (it.get("openAccessPdf") or {}).get("url"),
                    "authors": [{"name": a.get("name")} for a in it.get("authors") or []],
                } for it in (data.get("data") or [])]
            errors[s] = "sumber tidak dikenal"
            return []
        except Exception as e:
            errors[s] = f"{type(e).__name__}: {e}"
            return []

    # Providers jalan paralel: 1.36 s sekuensial → ~0.85 s.
    for part in await asyncio.gather(*[_one(s) for s in srcs]):
        collected += part

    ranked = ranking.rank(query, collected, sort_by=sort_by)[:limit]
    out = []
    for r in ranked:
        try:
            pid = _persist(r)
        except sqlite3.Error as e:
            pid = 0
            errors.setdefault("db", str(e))
        item = {k: v for k, v in r.items() if not k.startswith("_")}
        item["paper_id"] = pid
        item["providers"] = r.get("_providers")
        item["relevance_score"] = r.get("_score")
        item["score_parts"] = r.get("_score_parts")
        out.append(item)
    return {"query": query, "count": len(out), "sources_used": srcs, "source_errors": errors or None,
            "ranking_weights": ranking.WEIGHTS, "results": out}


@mcp.tool
async def search_indonesian_journals(
    query: str = "",
    issn: str = "",
    publisher: str = "",
    sinta_rank: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """Cari jurnal akademik Indonesia via GARUDA + OpenAlex sources.

    sinta_rank ("S1".."S6") memfilter hasil dari cache DB yang sudah terverifikasi SINTA;
    peringkat tidak pernah ditebak dari GARUDA/OpenAlex.
    """
    init_db()
    limit = max(1, min(int(limit), 50))
    results: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    q = query or ""
    if issn:
        q = q or issn
    try:
        gj = await jrn.garuda_journals(q, limit=limit)
        if not gj.get("accessible", True):
            errors["garuda"] = gj.get("error", "tidak dapat diakses")
        results += gj.get("results", [])
    except Exception as e:
        errors["garuda"] = f"{type(e).__name__}: {e}"
    try:
        results += (await jrn.openalex_sources(q, issn=issn, limit=limit)).get("results", [])
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        errors["openalex"] = "HTTP 429: kuota keyless OpenAlex habis (set OPENALEX_API_KEY)" if "429" in msg else msg

    if publisher:
        results = [r for r in results if publisher.lower() in (r.get("publisher") or "").lower()]

    for r in results:
        with db() as conn:
            row = None
            if r.get("issn"):
                row = conn.execute("SELECT sinta_rank, sinta_status, sinta_url, sinta_verified_at "
                                   "FROM journals WHERE issn=? OR eissn=?", (r["issn"], r["issn"])).fetchone()
            r["sinta_rank"] = row["sinta_rank"] if row else None
            r["sinta_status"] = row["sinta_status"] if row else "unverified"

    if sinta_rank:
        results = [r for r in results if (r.get("sinta_rank") or "").upper() == sinta_rank.upper()]
    return {"query": q, "count": len(results[:limit]), "errors": errors or None, "results": results[:limit],
            "note": "sinta_rank hanya terisi bila sudah diverifikasi lewat verify_sinta_journal."}


@mcp.tool
async def search_sinta_journals(
    query: str = "",
    sinta_rank: str = "",
    limit: int = 20,
    pages: int = 1,
) -> dict[str, Any]:
    """Cari jurnal di SINTA langsung (via proxy IP Indonesia) dan filter peringkat.

    sinta_rank: "S1".."S6" atau daftar dipisah koma ("S1,S2,S3"). Kosong = semua.
    pages: jumlah halaman hasil yang diambil (1 halaman = 10 jurnal); 0 = auto sampai 10 halaman.
    Peringkat diambil dari badge di halaman hasil SINTA (bukan ditebak).
    """
    init_db()
    ranks = [x.strip() for x in sinta_rank.split(",") if x.strip()] if sinta_rank else None
    return await prov.sinta_search_journals(query=query, ranks=ranks, limit=limit, pages=pages)


@mcp.tool
async def verify_sinta_journal(
    journal_name: str = "",
    issn: str = "",
    eissn: str = "",
) -> dict[str, Any]:
    """Verifikasi akreditasi SINTA sebuah jurnal (identitas + peringkat + masa berlaku).

    verification_status: verified (ISSN cocok), ambiguous (nama mirip), unverified (tak ada bukti),
    unavailable (SINTA tak dapat diakses). Tidak pernah menebak peringkat.
    """
    init_db()
    res = await prov.sinta_check(issn=issn, eissn=eissn, name=journal_name)
    if res.get("verification_status") in ("verified", "ambiguous") and res.get("journal"):
        j = res["journal"]
        issns = jrn.extract_issns(json.dumps(j))
        acc_issn = issn or eissn or next(iter(j.get("issn_found") or []), "")
        with db() as conn:
            conn.execute(
                "INSERT INTO accreditation_records(journal_id, issn, sinta_rank, status, source_url, verified_at, confidence, raw) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (None, acc_issn, j.get("sinta_rank"), res["verification_status"], j.get("url"),
                 res.get("verified_at"), res.get("confidence"), json.dumps(j)),
            )
            existing = conn.execute("SELECT id FROM journals WHERE issn=? OR eissn=?",
                                    (issns["issn"] or "-", issns["eissn"] or "-")).fetchone()
            if existing:
                conn.execute(
                    "UPDATE journals SET sinta_rank=?, sinta_url=?, sinta_verified_at=?, sinta_status=? WHERE id=?",
                    (j.get("sinta_rank"), j.get("url"), res.get("verified_at"),
                     res["verification_status"], existing["id"]),
                )
    res["accreditation_period"] = res.get("accreditation_period", None)
    res["warning"] = ("Jurnal di GARUDA/OpenAlex bukan otomatis SINTA. Status 'unverified' berarti "
                      "belum ada bukti, bukan peringkat rendah.")
    return res


@mcp.tool
async def verify_paper_metadata(
    title: str = "",
    doi: str = "",
    authors: list[str] | None = None,
    year: int = 0,
) -> dict[str, Any]:
    """Cocokkan metadata paper ke Crossref dan OpenAlex; laporkan field yang setuju/berbeda."""
    init_db()
    cr = await prov.crossref_doi(doi) if doi else None
    if not cr and title:
        m = await prov.crossref_match_title(title, (authors or [""])[0], limit=3)
        cr = (m.get("results") or [None])[0]
    oa = await prov.openalex_work(doi or title) if (doi or title) else None
    fields = ["title", "year", "journal", "publisher", "doi"]
    comparison: dict[str, Any] = {}
    for f in fields:
        c = None
        o = None
        if cr:
            c = {"title": cr.get("title"), "year": cr.get("year"), "journal": cr.get("container"),
                 "publisher": cr.get("publisher"), "doi": cr.get("doi")}.get(f)
        if oa:
            o = {"title": oa.get("title"), "year": oa.get("year"), "journal": oa.get("journal_name"),
                 "publisher": None, "doi": oa.get("doi")}.get(f)
        agree = None
        if c and o:
            if f == "title":
                agree = norm_title(str(c)) == norm_title(str(o))
            elif f == "year":
                agree = str(c) == str(o)
            else:
                agree = str(c).lower().strip() == str(o).lower().strip()
        comparison[f] = {"crossref": c, "openalex": o, "agree": agree}
    author_check = None
    if authors and cr:
        cr_names = {norm_title(a["name"]) for a in cr.get("authors", [])}
        author_check = [{"given": a, "found_in_crossref": norm_title(a) in cr_names} for a in authors]
    confidence = 0.0
    if comparison:
        vals = [v["agree"] for v in comparison.values() if v["agree"] is not None]
        confidence = round(sum(vals) / len(vals), 2) if vals else 0.0
    return {
        "input": {"title": title, "doi": doi, "authors": authors, "year": year},
        "crossref": cr, "openalex": oa, "field_comparison": comparison,
        "author_check": author_check,
        "confidence": confidence,
        "status": "verified" if confidence >= 0.6 else ("partial" if confidence > 0 else "unverified"),
        "note": "Tanpa kecocokan DOI, 'verified' berarti dua sumber independen sepakat pada metadata.",
    }


@mcp.tool
async def find_open_access_pdf(
    doi: str = "",
    title: str = "",
    authors: list[str] | None = None,
    year: int = 0,
    preferred_sources: list[str] | None = None,
) -> dict[str, Any]:
    """Cari PDF full-text legal (GARUDA → OpenAlex → Unpaywall → publisher OA)."""
    init_db()
    chain = [s.lower() for s in (preferred_sources or ["garuda", "openalex", "unpaywall"])]
    found: list[dict[str, Any]] = []
    notes: list[str] = []

    if "garuda" in chain and title:
        try:
            g = await prov.garuda_search(title, limit=5)
            if not g.get("accessible", True):
                notes.append(f"GARUDA: {g.get('error')}")
            for r in g.get("results", [])[:3]:
                if r.get("pdf_url"):
                    found.append({"pdf_url": r["pdf_url"], "landing": r.get("landing"),
                                  "source": "garuda", "license": None, "confidence": 0.7,
                                  "retrieval_method": "garuda_public_page"})
                detail = await prov.garuda_article(r.get("garuda_id") or "")
                if detail and detail.get("links", {}).get("download_original"):
                    found.append({"pdf_url": detail["links"]["download_original"],
                                  "landing": detail["url"], "source": "garuda",
                                  "license": None, "confidence": 0.65,
                                  "retrieval_method": "garuda_download_original"})
        except Exception as e:
            notes.append(f"GARUDA gagal: {type(e).__name__}")
    if "openalex" in chain:
        try:
            w = None
            if doi:
                w = await prov.openalex_work(doi)
            elif title:
                hits = (await prov.openalex_search(title, limit=1)).get("results") or []
                w = hits[0] if hits else None
            if w and w.get("best_pdf_url"):
                found.append({"pdf_url": w["best_pdf_url"], "landing": w.get("best_landing_url"),
                              "source": "openalex", "license": w.get("license"),
                              "confidence": 0.9, "retrieval_method": "openalex_best_oa_location"})
        except Exception as e:
            notes.append(f"OpenAlex gagal: {type(e).__name__}")
    if "unpaywall" in chain and doi:
        try:
            up = await prov.unpaywall(doi)
            if up:
                if (up.get("best") or {}).get("pdf"):
                    found.append({"pdf_url": up["best"]["pdf"], "landing": up["best"].get("landing"),
                                  "source": f"unpaywall:{up['best'].get('host_type') or '?'}",
                                  "license": up["best"].get("license"), "confidence": 0.95,
                                  "retrieval_method": "unpaywall_best_oa_location"})
                for loc in up.get("locations", []):
                    if loc.get("url_for_pdf") and loc.get("url_for_pdf") not in [f["pdf_url"] for f in found]:
                        found.append({"pdf_url": loc["url_for_pdf"], "landing": loc.get("url_for_landing_page"),
                                      "source": f"unpaywall:{loc.get('host_type') or '?'}",
                                      "license": loc.get("license"), "confidence": 0.8,
                                      "retrieval_method": "unpaywall_location"})
        except Exception as e:
            notes.append(f"Unpaywall gagal: {type(e).__name__}")

    seen, uniq = set(), []
    for f in found:
        if f["pdf_url"] in seen:
            continue
        seen.add(f["pdf_url"])
        if not f.get("license"):
            f["access_status"] = "open_url_license_unknown"
        else:
            f["access_status"] = "verified_open_access"
        uniq.append(f)
    uniq.sort(key=lambda x: x["confidence"], reverse=True)
    return {"doi": doi or None, "title": title, "candidates": uniq[:10], "count": len(uniq),
            "access_status": uniq[0]["access_status"] if uniq else "not_found",
            "notes": notes or None,
            "policy": "Lisensi tak dikenal tidak pernah dilabeli verified open access."}


@mcp.tool
async def download_paper(
    paper_id: int = 0,
    pdf_url: str = "",
    storage_mode: Literal["local", "cache_only"] = "local",
    name_hint: str = "",
) -> dict[str, Any]:
    """Unduh PDF dengan validasi: SSRF, redirect, ukuran, MIME, signature, SHA-256, anti-duplikat."""
    init_db()
    if pdf_url:
        target = await _resolve_paper_async(paper_id) if paper_id else None
        pid = target["id"] if target else (_persist({"title": name_hint or pdf_url[:120], "provider": "manual"}) if True else 0)
        res = await pdfmod.download_one(pid, pdf_url, storage_mode)
        res["paper_id"] = pid
        return res
    target = await _resolve_paper_async(paper_id)
    if not target:
        return {"status": "gagal", "reason": f"paper_id {paper_id} tidak ditemukan (jalankan search_papers dulu)"}
    if target.get("pdf"):
        return {"status": "duplikat", "paper_id": target["id"], "path": target["pdf"]["path"],
                "sha256": target["pdf"]["sha256"]}
    try:
        return await pdfmod.find_and_download(target)
    except Exception as e:
        return {"status": "gagal", "reason": f"{type(e).__name__}: {e}"}


@mcp.tool
async def extract_paper_text(
    paper_id: int,
    extraction_method: Literal["pymupdf", "auto", "ocr", "grobid"] = "pymupdf",
    pages: list[int] | None = None,
) -> dict[str, Any]:
    """Ekstraksi teks per halaman (nomor halaman dipertahankan). OCR bila tersedia."""
    init_db()
    p = await _resolve_paper_async(paper_id)
    if not p:
        return {"status": "gagal", "reason": f"paper_id {paper_id} tidak ditemukan"}
    if not p.get("pdf"):
        return {"status": "gagal", "reason": "PDF belum diunduh; pakai download_paper"}
    res = pdfmod.extract_pages(p["pdf"]["id"], extraction_method)
    if pages and res.get("status") == "ok":
        sel = []
        for n in pages:
            t = pdfmod.page_text(p["pdf"]["id"], n)
            sel.append({"page": n, "text": t[:4000], "chars": len(t)})
        res["selected_pages"] = sel
    res["paper_id"] = paper_id
    return res


@mcp.tool
async def analyze_paper(
    paper_id: int,
    analysis_type: Literal["full", "summary", "objectives", "methodology", "results"] = "full",
) -> dict[str, Any]:
    """Analisis isi paper dari teks ter-ekstrak; tiap temuan menyertakan halaman & kutipan."""
    init_db()
    p = await _resolve_paper_async(paper_id)
    if not p or not p.get("pdf"):
        return {"status": "gagal", "reason": "paper/PDF tidak tersedia"}
    with db() as conn:
        n = conn.execute("SELECT count(*) c FROM extracted_pages WHERE pdf_id=?", (p["pdf"]["id"],)).fetchone()["c"]
    if not n:
        ex = pdfmod.extract_pages(p["pdf"]["id"])
        if ex.get("status") != "ok":
            return {"status": "gagal", "reason": ex.get("reason") or "ekstraksi gagal", "extraction": ex}
    res = await ana.analyze_pdf(p["pdf"]["id"], analysis_type)
    res["paper_id"] = paper_id
    if res.get("status") == "ok":
        with db() as conn:
            conn.execute(
                "INSERT INTO analysis_results(paper_id, analysis_type, payload_json, model) VALUES (?,?,?,?)",
                (paper_id, analysis_type, json.dumps(res)[:200000], res.get("method")),
            )
    return res


@mcp.tool
def compare_papers(
    paper_ids: list[int],
    comparison_dimensions: list[str] | None = None,
) -> dict[str, Any]:
    """Bandingkan beberapa paper pada dimensi tertentu (kutipan verbatim per paper)."""
    init_db()
    pdf_ids = []
    mapping = {}
    for pid in paper_ids:
        p = _resolve_paper(pid)
        if p and p.get("pdf"):
            pdf_ids.append(p["pdf"]["id"])
            mapping[p["pdf"]["id"]] = pid
    if not pdf_ids:
        return {"status": "gagal", "reason": "tidak ada paper dengan PDF terunduh"}
    res = ana.compare(pdf_ids, comparison_dimensions)
    for row in res["papers"]:
        row["paper_id"] = mapping.get(row.get("pdf_id"))
    res["status"] = "ok"
    return res


@mcp.tool
def build_literature_review(
    paper_ids: list[int],
    research_topic: str,
    citation_style: str = "apa7",
) -> dict[str, Any]:
    """Susun literature review berbasis teks PDF; APA 7; tanpa sitasi karangan."""
    init_db()
    res = lr.build(paper_ids, research_topic, citation_style)
    if res.get("status") in ("ok", "sebagian"):
        path = cfg.EXPORT_DIR / f"litreview_{int(time.time())}.json"
        path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        res["export_path"] = str(path)
    return res


@mcp.tool
def search_local_library(query: str, limit: int = 10) -> dict[str, Any]:
    """Cari di cache lokal (FTS5) paper yang sudah pernah diambil."""
    init_db()
    with db() as conn:
        try:
            rows = conn.execute(
                "SELECT p.id, p.title, p.year, p.doi, p.journal_name, p.best_pdf_url "
                "FROM papers_fts f JOIN papers p ON p.id=f.rowid "
                "WHERE papers_fts MATCH ? ORDER BY rank LIMIT ?",
                (query, max(1, min(limit, 50))),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = conn.execute(
                "SELECT id, title, year, doi, journal_name, best_pdf_url FROM papers "
                "WHERE title LIKE ? LIMIT ?", (f"%{query}%", limit),
            ).fetchall()
    return {"query": query, "count": len(rows), "results": [dict(r) for r in rows]}


@mcp.tool
async def iar_status() -> dict[str, Any]:
    """Status sistem: path data, jumlah record, provider yang bisa diakses (cek paralel)."""
    init_db()
    checks: dict[str, Any] = {}

    async def _probe(name: str, url: str):
        try:
            r = await h.request("GET", url, host_key=name, timeout=20.0, cache_ttl=300, retries=0)
            checks[name] = r["status"]
        except Exception as e:
            checks[name] = f"{type(e).__name__}"

    await asyncio.gather(*[
        _probe("openalex", f"{cfg.OPENALEX_BASE}/works?per-page=1"),
        _probe("crossref", f"{cfg.CROSSREF_BASE}/works/10.1038/nature12373"),
        _probe("unpaywall", f"{cfg.UNPAYWALL_BASE}/10.1038/nature12373?email={cfg.CONTACT_EMAIL}"),
        _probe("semanticscholar", f"{cfg.S2_BASE}/paper/DOI:10.1038/nature12373?fields=title"),
        _probe("garuda", f"{cfg.GARUDA_BASE}/documents?q=test"),
        _probe("sinta", f"{cfg.SINTA_BASE}/journals?q=test"),
    ])
    with db() as conn:
        counts = {t: conn.execute(f"SELECT count(*) c FROM {t}").fetchone()["c"]
                  for t in ("papers", "journals", "authors", "pdf_documents", "extracted_pages", "analysis_results")}
    return {
        "data_root": str(cfg.ROOT), "db": str(cfg.DB_PATH), "provider_http": checks,
        "counts": counts,
        "pdfs_bytes": sum(f.stat().st_size for f in cfg.PDF_DIR.glob("*.pdf")),
        "llm_analysis": bool(cfg.LLM_BASE and cfg.LLM_KEY and cfg.LLM_MODEL),
        "http_cache": h.cache_stats(),
        "schema_version": 1, "time": _now(),
    }


if __name__ == "__main__":
    init_db()
    mcp.run()
