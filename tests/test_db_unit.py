"""Unit test db: dedupe upsert berdasarkan DOI lalu judul+tahun."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import db as D


def test_upsert_paper_creates_then_reuses_doi():
    D.init_db()
    with D.db() as conn:
        first = D.upsert_paper(
            conn, {"title": "Uji Dedupe DOI", "doi": "10.9999/UJI-DEDUPE-1", "year": 2024}
        )
        again = D.upsert_paper(
            conn, {"title": "Uji Dedupe DOI", "doi": "10.9999/uji-dedupe-1", "year": 2024}
        )
    assert first > 0
    assert again == first


def test_upsert_paper_dedupes_by_title_and_year():
    D.init_db()
    with D.db() as conn:
        first = D.upsert_paper(conn, {"title": "Studi Kasus: Literasi Digital?", "year": 2021})
        again = D.upsert_paper(conn, {"title": "studi kasus literasi digital", "year": 2021})
    assert first > 0
    assert again == first


def test_upsert_paper_skips_empty_titles():
    D.init_db()
    with D.db() as conn:
        assert D.upsert_paper(conn, {"title": "   "}) == 0


def test_norm_title_strips_html_and_punctuation():
    assert D.norm_title("<b>Judul</b> Penelitian!") == "judul penelitian"
    assert D.norm_title("  A   B  ") == "a b"
