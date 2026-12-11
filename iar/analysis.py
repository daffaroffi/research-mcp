"""Analisis paper berbasis bukti dari teks ter-ekstrak (halaman dipertahankan)."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from . import config as cfg
from .pdf import full_text

# Pola judul bagian umum (ID + EN).
SECTION_PATTERNS = {
    "abstract": r"^\s*(abstrak|abstract)\b",
    "introduction": r"^\s*(\d+\.?\s*)?(pendahuluan|introduction|latar belakang|background)\b",
    "objectives": r"^\s*(\d+\.?\s*)?(tujuan|research objective|objective[s]?|aim[s]?)\b",
    "questions": r"^\s*(\d+\.?\s*)?(rumusan masalah|research question|pertanyaan penelitian)\b",
    "methods": r"^\s*(\d+\.?\s*)?(metode|metodologi|method[s]?|methodology|materials? and methods?|bahan dan metode|study design|statistical analysis|analisis data)\b",
    "population": r"^\s*(\d+\.?\s*)?(populasi|sampel|population|sample|subjects?|participants?)\b",
    "variables": r"^\s*(\d+\.?\s*)?(variabel|variable[s]?)\b",
    "instruments": r"^\s*(\d+\.?\s*)?(instrumen|instrument[s]?|kuesioner|questionnaire)\b",
    "results": r"^\s*(\d+\.?\s*)?(hasil|results?|findings?)\b",
    "results_discussion": r"^\s*(\d+\.?\s*)?(hasil dan pembahasan)\b",
    "discussion": r"^\s*(\d+\.?\s*)?(pembahasan|discussion)\b",
    "limitations": r"^\s*(\d+\.?\s*)?(keterbatasan|limitasi|limitation[s]?)\b",
    "conclusion": r"^\s*(\d+\.?\s*)?(kesimpulan|simpulan|conclusion[s]?)\b",
    "recommendations": r"^\s*(\d+\.?\s*)?(saran|rekomendasi|recommendation[s]?|future research|penelitian selanjutnya)\b",
    "references": r"^\s*(\d+\.?\s*)?(daftar pustaka|references|bibliography)\b",
}


NOISE_RE = re.compile(
    r"(?i)^(plos one\b|https?://doi\.org/\S+$|\d+\s*/\s*\d+$|page \d+|issn\b|e-?issn\b|"
    r"downloaded from\b|this article is protected\b|all rights reserved\.?$)"
)


def _norm_line(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _is_noise(line: str) -> bool:
    return bool(NOISE_RE.match(line.strip()))


ABSTRACT_SUBHEADS = {"background", "methods", "materials and methods", "results", "conclusions",
                     "conclusion", "objective", "objectives", "purpose", "aim", "findings"}


def split_sections(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    """Pecah teks jadi segmen per bagian; tiap segmen simpan halaman awal/akhir."""
    sections: list[dict[str, Any]] = []
    current = {"name": "front_matter", "start_page": pages[0][0] if pages else 1,
               "end_page": pages[0][0] if pages else 1, "text": ""}
    for pno, text in pages:
        # abstrak praktis selalu satu halaman; jangan telan halaman berikutnya
        if current["name"] == "abstract" and pno != current["start_page"] and current["text"].strip():
            current["end_page"] = pno - 1
            sections.append(current)
            current = {"name": "body", "start_page": pno, "end_page": pno, "text": ""}
        for raw_line in (text or "").splitlines():
            line = _norm_line(raw_line)
            if not line:
                current["text"] += "\n"
                continue
            if _is_noise(line):
                continue
            low = line.lower().rstrip(":")
            # subjudul di dalam blok abstrak (gaya PLOS/Elsevier) bukan bagian baru
            if current["name"] == "abstract" and low in ABSTRACT_SUBHEADS:
                current["text"] += line + " "
                continue
            # judul bagian biasanya pendek dan tidak diakhiri titik
            if len(line) <= 80:
                for name, pat in SECTION_PATTERNS.items():
                    if re.match(pat, low, re.I) and not re.search(r"[.]\s*$", line):
                        if current["text"].strip():
                            current["end_page"] = pno
                            sections.append(current)
                            current = {"name": name, "start_page": pno, "end_page": pno,
                                       "heading": line, "text": ""}
                        else:
                            current.update({"name": name, "heading": line, "start_page": pno})
                        break
                else:
                    current["text"] += line + "\n"
                continue
            current["text"] += line + "\n"
        current["end_page"] = pno
    if current["text"].strip():
        sections.append(current)
    for s in sections:
        s["text"] = s["text"].strip()
    return sections


def _first_sentences(text: str, n: int = 4, max_chars: int = 900) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    sents = re.split(r"(?<=[.!?])\s+", t)
    out = " ".join(sents[:n])
    return out[:max_chars]


def _sentences_with(text: str, keywords: list[str], limit: int = 5) -> list[str]:
    sents = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    hits = []
    for s in sents:
        low = s.lower()
        if any(k in low for k in keywords) and 30 < len(s) < 600:
            hits.append(s.strip())
        if len(hits) >= limit:
            break
    return hits


def _evidence(pdf_id: int, section: dict[str, Any], snippet: str) -> dict[str, Any]:
    return {
        "section": section.get("name"),
        "pages": [section.get("start_page"), section.get("end_page")],
        "evidence": snippet[:600],
        "pdf_id": pdf_id,
    }


def heuristic_analysis(pdf_id: int) -> dict[str, Any]:
    joined, pages = full_text(pdf_id)
    if not joined.strip():
        return {"status": "gagal", "reason": "tidak ada teks ter-ekstrak (mungkin PDF pindaian)"}
    sections = split_sections(pages)
    by = {}
    for s in sections:
        by.setdefault(s["name"], s)
    findings: dict[str, Any] = {}

    def grab(name: str, keywords: list[str] | None = None, n: int = 4) -> dict[str, Any] | None:
        s = by.get(name)
        if not s:
            return None
        snippet = _first_sentences(s["text"], n) if not keywords else " ".join(
            _sentences_with(s["text"], keywords, n)) or _first_sentences(s["text"], 2)
        if not snippet:
            return None
        return _evidence(pdf_id, s, snippet)

    findings["abstract"] = grab("abstract", n=5)
    findings["objectives"] = grab("objectives", ["tujuan", "aim", "objective", "bertujuan"])
    findings["research_questions"] = grab("questions", ["rumusan", "question", "pertanyaan"])
    findings["methodology"] = grab("methods", ["design", "metode", "sample", "data", "analisis", "instrument"])
    findings["population_sample"] = grab("population", ["populasi", "sampel", "responden", "participant", "subject"])
    findings["variables"] = grab("variables")
    findings["instruments"] = grab("instruments", ["instrumen", "kuesioner", "questionnaire", "test", "uji"])
    findings["results"] = grab("results", ["hasil", "menunjukkan", "found", "significant", "signifikan"], 5)
    findings["limitations"] = grab("limitations", ["keterbatasan", "limit", "namun", "however"])
    findings["conclusions"] = grab("conclusion", ["kesimpulan", "conclude", "disimpulkan"])
    findings["future_research"] = grab("recommendations", ["saran", "recommend", "future", "selanjutnya"])

    if not findings["objectives"] and findings["abstract"]:
        findings["objectives"] = dict(findings["abstract"])
        findings["objectives"]["section"] = "abstract (inferred)"
    if not findings["methodology"]:
        for s in sections:
            if re.search(r"\b(metode|method|design|sampling)\b", s["text"][:400], re.I):
                findings["methodology"] = _evidence(pdf_id, s, _first_sentences(s["text"], 3))
                break

    missing = [k for k, v in findings.items() if not v]
    return {
        "status": "ok",
        "pdf_id": pdf_id,
        "method": "heuristic_section_extraction",
        "pages": len(pages),
        "sections_found": [s["name"] for s in sections],
        "findings": findings,
        "missing": missing,
        "caveat": "Kutipan diambil verbatim dari teks PDF; 'missing' berarti bagian tidak terdeteksi otomatis, bukan berarti tidak ada.",
    }


PROMPT_ANALYZE = """Kamu asisten riset akademik. Dari TEKS PAPER berikut (tiap halaman ditandai [hal N]),
isi setiap kategori. Aturan ketat:
- Setiap klaim harus disertai kutipan verbatim + nomor halaman, format {"claim": "...", "quote": "...", "page": N}.
- Jika kategori tidak ada di teks, tulis null. JANGAN mengarang.
- Keluarkan JSON valid saja.
Kategori: abstract_summary, objectives, research_questions, methodology, population_sample, variables,
instruments, results, limitations, conclusions, future_research.
TEKS:
"""


async def llm_json(prompt: str, max_tokens: int = 2200) -> dict[str, Any] | None:
    if not (cfg.LLM_BASE and cfg.LLM_KEY and cfg.LLM_MODEL):
        return None
    try:
        async with httpx.AsyncClient(timeout=180.0) as c:
            r = await c.post(
                cfg.LLM_BASE.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {cfg.LLM_KEY}"},
                json={"model": cfg.LLM_MODEL, "temperature": 0.1,
                      "messages": [{"role": "user", "content": prompt}],
                      "max_tokens": max_tokens},
            )
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", txt, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception:
        return None


async def analyze_pdf(pdf_id: int, analysis_type: str = "full") -> dict[str, Any]:
    base = heuristic_analysis(pdf_id)
    if base.get("status") != "ok":
        return base
    if analysis_type not in ("full", "summary", "objectives", "methodology", "results"):
        analysis_type = "full"
    joined, _ = full_text(pdf_id, limit_chars=70000)
    llm = await llm_json(PROMPT_ANALYZE + joined)
    if llm:
        base["method"] = "heuristic + llm"
        base["findings_llm"] = llm
        base.pop("caveat", None)
    base["analysis_type"] = analysis_type
    return base


def compare(pdf_ids: list[int], dimensions: list[str] | None = None) -> dict[str, Any]:
    dims = dimensions or ["objectives", "methodology", "population_sample", "variables",
                          "results", "limitations"]
    rows = []
    for pid in pdf_ids:
        a = heuristic_analysis(pid)
        if a.get("status") != "ok":
            rows.append({"pdf_id": pid, "error": a.get("reason")})
            continue
        f = a["findings"]
        row = {"pdf_id": pid, "pages": a["pages"]}
        for d in dims:
            v = f.get(d)
            row[d] = v["evidence"][:400] if v else None
            row[f"{d}_pages"] = v["pages"] if v else None
        rows.append(row)
    gaps = [d for d in dims if all(r.get(d) is None for r in rows if "error" not in r)]
    return {
        "dimensions": dims,
        "papers": rows,
        "missing_dimensions": gaps,
        "note": "Nilai = kutipan verbatim per dimensi. Perbedaan metodologi/gap harus ditafsirkan "
                "hati-hati; label 'interpretation' bukan temuan langsung.",
    }
