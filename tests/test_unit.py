"""Unit test offline: keamanan, dedupe, ranking, parsing bagian, ISSN, APA."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar.analysis import split_sections
from iar.journals import extract_issns, norm_issn
from iar.litreview import _apa7
from iar.ranking import dedupe, rank
from iar.security import UnsafeURLError, is_pdf_bytes, safe_filename, validate_url


def test_ssrf_loopback():
    with pytest.raises(UnsafeURLError):
        validate_url("http://127.0.0.1:8899/x.pdf")


def test_ssrf_localhost_and_scheme():
    with pytest.raises(UnsafeURLError):
        validate_url("http://localhost/x.pdf")
    with pytest.raises(UnsafeURLError):
        validate_url("file:///etc/passwd")


def test_ssrf_metadata():
    with pytest.raises(UnsafeURLError):
        validate_url("http://metadata.google.internal/")


def test_public_url_ok():
    assert validate_url("https://example.com/a.pdf").startswith("https://")


def test_pdf_signature():
    assert is_pdf_bytes(b"%PDF-1.7\n...")
    assert not is_pdf_bytes(b"<!DOCTYPE html>")


def test_safe_filename():
    assert safe_filename("../../etc/passwd") == ".._.._etc_passwd" or "/" not in safe_filename("../../etc/passwd")
    assert safe_filename("") == "paper"
    assert safe_filename(" .. ") == "paper"


def test_issn_normalization():
    assert norm_issn("2085-4145") == "2085-4145"
    assert norm_issn("20854145") == "2085-4145"
    assert norm_issn("2085-414X") == "2085-414X"
    out = extract_issns("JOURNAL ISSN : 2085-4145 EISSN : 2503-2205")
    assert out["issn"] == "2085-4145"
    assert out["eissn"] == "2503-2205"


def test_dedupe_by_doi():
    recs = [
        {"provider": "openalex", "doi": "10.1/abc", "title": "A", "year": 2020},
        {"provider": "crossref", "doi": "10.1/abc", "title": "A (dup)", "year": 2020, "abstract": "x"},
    ]
    out = dedupe(recs)
    assert len(out) == 1
    assert out[0]["abstract"] == "x"
    assert out[0]["_providers"] == ["crossref", "openalex"] or set(out[0]["_providers"]) == {"openalex", "crossref"}


def test_dedupe_by_title_year():
    recs = [
        {"provider": "garuda", "title": "Studi Kasus: Literasi Digital!", "year": 2021},
        {"provider": "openalex", "title": "studi kasus literasi digital", "year": 2021},
    ]
    assert len(dedupe(recs)) == 1


def test_rank_prefers_relevant_and_recent():
    q = "microplastic indonesia"
    recs = [
        {"provider": "openalex", "title": "Microplastic pollution in Indonesia", "year": 2023,
         "abstract": "microplastic indonesia river", "doi": "10.1/a", "cited_by_count": 10},
        {"provider": "openalex", "title": "Cooking recipes", "year": 1990, "doi": "10.1/b"},
    ]
    out = rank(q, recs)
    assert out[0]["doi"] == "10.1/a"
    assert set(out[0]["_score_parts"]) == {"semantic", "title", "recency", "completeness",
                                           "source_quality", "citations"}


def test_section_split_keeps_pages():
    pages = [(1, "Title line here\nAbstract\nBackground\nSome abstract text about things.\n"),
             (2, "Introduction\nBody text of introduction goes here and longer than eighty characters to avoid heading.\n"),
             (3, "Methods\nWe used a survey of 100 respondents in Bandung.\n"),
             (4, "Results\nMean score was 4.2 out of 5.\n"),
             (5, "Conclusion\nTherefore literacy improved.\n")]
    sections = split_sections(pages)
    names = [s["name"] for s in sections]
    assert "abstract" in names and "methods" in names and "results" in names and "conclusion" in names
    methods = next(s for s in sections if s["name"] == "methods")
    assert methods["start_page"] == 3
    assert "survey" in methods["text"]


def test_apa7_format():
    s = _apa7({"authors": [{"name": "Budi Santoso"}, {"name": "Siti Aminah"}], "year": 2022,
               "title": "Literasi Digital", "journal": "Jurnal Pendidikan", "doi": "10.1234/xyz"})
    assert s.startswith("Santoso, B., & Aminah, S. (2022).")
    assert "https://doi.org/10.1234/xyz" in s
