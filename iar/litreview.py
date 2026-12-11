"""literature review dari bukti teks ter-ekstrak (tanpa mengarang sitasi)."""
from __future__ import annotations

import re
from typing import Any

from .analysis import heuristic_analysis
from .db import db


def _apa7(ref: dict[str, Any]) -> str:
    authors = ref.get("authors") or []
    names = []
    for a in authors:
        n = (a.get("name") or "").strip()
        if not n:
            continue
        parts = n.split()
        if len(parts) == 1:
            names.append(parts[0])
        else:
            names.append(f"{parts[-1]}, {' '.join(p[0] + '.' for p in parts[:-1])}")
    if not names:
        who = "Anonim"
    elif len(names) == 1:
        who = names[0]
    elif len(names) <= 20:
        who = ", ".join(names[:-1]) + ", & " + names[-1]
    else:
        who = ", ".join(names[:19]) + ", ... " + names[-1]
    year = ref.get("year") or "n.d."
    title = (ref.get("title") or "").strip().rstrip(".")
    journal = (ref.get("journal") or "").strip()
    doi = ref.get("doi") or ""
    tail = f"https://doi.org/{doi}" if doi else (ref.get("url") or "")
    return f"{who} ({year}). {title}. {journal}." + (f" {tail}" if tail else "")


def _paper_row(paper_id: int) -> dict[str, Any] | None:
    with db() as conn:
        r = conn.execute(
            "SELECT p.*, (SELECT sinta_rank FROM journals j WHERE j.id=p.journal_id) AS sinta_rank "
            "FROM papers p WHERE p.id=?", (paper_id,)
        ).fetchone()
        if not r:
            return None
        pdf = conn.execute(
            "SELECT id, path, sha256 FROM pdf_documents WHERE paper_id=? ORDER BY id DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        authors = [dict(x) for x in conn.execute(
            "SELECT a.name FROM paper_authors pa JOIN authors a ON a.id=pa.author_id "
            "WHERE pa.paper_id=? ORDER BY pa.position", (paper_id,)).fetchall()]
    d = dict(r)
    d["pdf"] = dict(pdf) if pdf else None
    d["authors"] = authors
    return d


def build(paper_ids: list[int], research_topic: str, citation_style: str = "apa7") -> dict[str, Any]:
    style = (citation_style or "apa7").lower().replace(" ", "").replace("-", "")
    if style not in ("apa7", "apa"):
        return {"status": "gagal", "reason": f"citation_style '{citation_style}' belum didukung (apa7)"}
    papers, missing_pdf, analyses = [], [], []
    for pid in paper_ids:
        p = _paper_row(pid)
        if not p:
            missing_pdf.append({"paper_id": pid, "reason": "paper tidak ada di DB"})
            continue
        papers.append(p)
        if p["pdf"]:
            a = heuristic_analysis(p["pdf"]["id"])
            a["paper_id"] = pid
            analyses.append(a)
        else:
            missing_pdf.append({"paper_id": pid, "reason": "belum ada PDF terunduh"})

    themes: dict[str, list[dict[str, Any]]] = {}
    for a in analyses:
        if a.get("status") != "ok":
            continue
        f = a["findings"]
        meth = (f.get("methodology") or {}).get("evidence", "")
        key = "Kuantitatif" if re.search(r"\b(kuantitatif|quantitative|survey|regression|statistic)\b", meth, re.I) else (
            "Kualitatif" if re.search(r"\b(kualitatif|qualitative|interview|wawancara|ethnograph)\b", meth, re.I) else "Tidak terklasifikasi"
        )
        themes.setdefault(key, []).append({
            "paper_id": a["paper_id"],
            "objective": (f.get("objectives") or {}).get("evidence"),
            "method": meth[:300] or None,
            "results": (f.get("results") or {}).get("evidence"),
            "limitations": (f.get("limitations") or {}).get("evidence"),
            "pages": (f.get("methodology") or {}).get("pages"),
        })

    refs = []
    for p in papers:
        refs.append(_apa7({
            "authors": p["authors"], "year": p["year"], "title": p["title"],
            "journal": p["journal_name"], "doi": p["doi"], "url": p.get("best_landing_url"),
        }))
        # sinkronkan sitasi ke DB
        with db() as conn:
            conn.execute(
                "INSERT INTO paper_sources(paper_id, provider, provider_id, url) VALUES (?,?,?,?) "
                "ON CONFLICT DO NOTHING",
                (p["id"], "iar_litreview", f"rev_{research_topic[:40]}", p.get("best_landing_url")),
            )

    gaps = []
    for k, items in themes.items():
        with_lim = [i for i in items if i.get("limitations")]
        if with_lim:
            gaps.append({"theme": k, "evidence": with_lim[0]["limitations"],
                         "paper_id": with_lim[0]["paper_id"]})

    return {
        "status": "ok" if analyses else "sebagian",
        "research_topic": research_topic,
        "citation_style": "APA 7",
        "papers_count": len(papers),
        "analyzed_count": len([a for a in analyses if a.get("status") == "ok"]),
        "introduction": (
            f"Topik '{research_topic}' ditinjau dari {len(analyses)} paper yang teks lengkapnya tersedia. "
            "Ringkasan di bawah hanya memuat kutipan verbatim dari PDF yang terunduh."
        ),
        "themes": themes,
        "methodological_differences": [
            {"theme": k, "methods": [i.get("method") for i in v if i.get("method")]} for k, v in themes.items()
        ],
        "research_gaps": gaps,
        "synthesis": (
            "Sintesis otomatis terbatas pada bagian yang terdeteksi (tujuan, metode, hasil, keterbatasan). "
            "Bagian tanpa kutipan tidak boleh diisi tanpa membaca PDF."
        ),
        "references": refs,
        "warnings": missing_pdf,
        "provenance": "Setiap kutipan berasal dari extracted_pages (nomor halaman dipertahankan).",
    }
