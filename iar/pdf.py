"""Unduh PDF legal, validasi, ekstraksi teks per halaman (PyMuPDF)."""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import httpx

from . import config as cfg
from . import http as h
from .db import db
from .fileio import atomic_write_text
from .security import safe_filename, stream_download, validate_url


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


async def download_one(paper_id: int, url: str, storage_mode: str = "local") -> dict[str, Any]:
    if storage_mode not in ("local", "cache_only"):
        return {"status": "gagal", "reason": f"storage_mode tidak didukung: {storage_mode}"}
    try:
        validate_url(url)
    except Exception as e:
        return {"status": "ditolak", "reason": f"URL tidak aman: {e}"}

    with db() as conn:
        row = conn.execute("SELECT sha256, path FROM pdf_documents WHERE url=?", (url,)).fetchone()
    if row and Path(row["path"]).exists():
        return {"status": "duplikat", "path": row["path"], "sha256": row["sha256"]}

    name = safe_filename(f"paper_{paper_id}_{_url_slug(url)}", f"paper_{paper_id}.pdf")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    dest = cfg.PDF_DIR / name
    client = h.client("pdf", headers={"User-Agent": cfg.USER_AGENT, "Accept": "application/pdf,*/*"},
                      timeout=180.0)
    res = await stream_download(url, dest, cfg.MAX_PDF_BYTES, client)
    if res.get("status") != "ok":
        return res
    sha = _sha256(dest)
    with db() as conn:
        dup = conn.execute("SELECT id, path FROM pdf_documents WHERE sha256=?", (sha,)).fetchone()
        if dup:
            dest.unlink(missing_ok=True)
            return {"status": "duplikat", "path": dup["path"], "sha256": sha}
        cur = conn.execute(
            "INSERT INTO pdf_documents(paper_id, url, path, bytes, sha256, source, license) VALUES (?,?,?,?,?,?,?)",
            (paper_id, url, str(dest), res["bytes"], sha, _host(url), None),
        )
        pdf_id = cur.lastrowid
    return {"status": "ok", "pdf_id": pdf_id, "path": str(dest), "bytes": res["bytes"],
            "sha256": sha, "url": url, "source": _host(url)}


def _host(url: str) -> str:
    from urllib.parse import urlparse
    return urlparse(url).netloc


def _url_slug(url: str) -> str:
    from urllib.parse import urlparse
    tail = Path(urlparse(url).path).stem
    return (tail or "")[:40]


def extract_pages(pdf_id: int, method: str = "pymupdf") -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT path FROM pdf_documents WHERE id=?", (pdf_id,)).fetchone()
    if not row:
        return {"status": "gagal", "reason": f"pdf_id {pdf_id} tidak ditemukan"}
    path = Path(row["path"])
    if not path.exists():
        return {"status": "gagal", "reason": f"file hilang: {path}"}
    if method not in ("pymupdf", "auto", "grobid", "ocr"):
        return {"status": "gagal", "reason": f"extraction_method tidak didukung: {method}"}
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {"status": "gagal", "reason": "PyMuPDF tidak terpasang"}
    doc = fitz.open(str(path))
    pages = []
    used = "pymupdf"
    with db() as conn:
        conn.execute("DELETE FROM extracted_pages WHERE pdf_id=?", (pdf_id,))
        for i, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            if method in ("ocr", "auto") and len(text.strip()) < 20:
                ocr = _ocr_page(page)
                if ocr:
                    text, used = ocr, "tesseract"
            conn.execute(
                "INSERT INTO extracted_pages(pdf_id, page_number, text, char_count, method) VALUES (?,?,?,?,?)",
                (pdf_id, i, text, len(text), used),
            )
            pages.append({"page": i, "chars": len(text), "preview": text[:160].replace("\n", " ")})
    n = len(pages)
    doc.close()
    txt_out = cfg.EXTRACT_DIR / f"pdf_{pdf_id}.txt"
    with db() as conn:
        rows = conn.execute(
            "SELECT page_number, text FROM extracted_pages WHERE pdf_id=? ORDER BY page_number", (pdf_id,)
        ).fetchall()
    atomic_write_text(txt_out, "\n".join(f"=== [hal {r['page_number']}] ===\n{r['text']}" for r in rows))
    total_chars = sum(p["chars"] for p in pages)
    return {"status": "ok" if total_chars > 0 else "kosong", "pdf_id": pdf_id, "pages": n,
            "total_chars": total_chars, "method": used, "text_file": str(txt_out),
            "page_index": pages[:40],
            "catatan": None if total_chars else "dokumen kemungkinan pindaian; OCR tidak tersedia/aktif"}


def _ocr_page(page) -> str:
    try:
        import pytesseract
        from PIL import Image
        import io
        pix = page.get_pixmap(dpi=200)
        return pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png"))))
    except Exception:
        return ""


def page_text(pdf_id: int, page_number: int) -> str:
    with db() as conn:
        r = conn.execute("SELECT text FROM extracted_pages WHERE pdf_id=? AND page_number=?",
                         (pdf_id, page_number)).fetchone()
    return r["text"] if r else ""


def full_text(pdf_id: int, limit_chars: int = 0) -> tuple[str, list[tuple[int, str]]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT page_number, text FROM extracted_pages WHERE pdf_id=? ORDER BY page_number", (pdf_id,)
        ).fetchall()
    all_pages = [(r["page_number"], r["text"] or "") for r in rows]
    joined = "\n".join(f"[hal {n}] {t}" for n, t in all_pages)
    if limit_chars and len(joined) > limit_chars:
        joined = joined[:limit_chars]
    return joined, all_pages


async def find_and_download(paper: dict[str, Any], providers: list[str] | None = None) -> dict[str, Any]:
    """Strategi berurutan: GARUDA → OpenAlex OA → Unpaywall → publisher OA."""
    from . import providers as prov
    pid = paper["id"]
    candidates: list[tuple[str, str]] = []
    for url, src in (
        (paper.get("best_pdf_url"), "openalex"),
    ):
        if url:
            candidates.append((url, src))
    up = None
    if paper.get("doi") and not candidates:
        try:
            up = await prov.unpaywall(paper["doi"])
        except httpx.HTTPError:
            up = None
        if up and (up.get("best") or {}).get("pdf"):
            candidates.append((up["best"]["pdf"], "unpaywall"))
        for loc in (up or {}).get("locations", []):
            if loc.get("url_for_pdf") and not candidates:
                candidates.append((loc["url_for_pdf"], "unpaywall:repo"))
    tried: list[dict[str, Any]] = []
    for url, src in candidates:
        res = await download_one(pid, url)
        res["source"] = src
        tried.append(res)
        if res.get("status") in ("ok", "duplikat"):
            out = dict(res)
            out["paper_id"] = pid
            out["tried"] = tried
            return out
    return {"status": "gagal", "reason": "tidak ada URL PDF OA legal", "tried": tried, "paper_id": pid}


async def download_many(items: list[dict[str, Any]], concurrency: int = 3) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(max(1, min(concurrency, cfg.CONCURRENCY)))

    async def one(it):
        async with sem:
            for attempt in range(3):
                res = await download_one(it["paper_id"], it["url"], it.get("storage_mode", "local"))
                if res.get("status") in ("ok", "duplikat", "ditolak"):
                    return res
                await asyncio.sleep(2 ** attempt)
            return res

    return await asyncio.gather(*(one(i) for i in items))
