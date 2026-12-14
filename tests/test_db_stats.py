"""Unit test db.stats(): ringkasan jumlah baris tiap tabel."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import db as D


def test_stats_reports_all_tables():
    D.init_db()
    stats = D.stats()
    assert {"papers", "journals", "authors", "pdf_documents", "extracted_pages"} <= set(stats)
    assert all(isinstance(value, int) for value in stats.values())


def test_stats_counts_a_new_paper():
    D.init_db()
    with D.db() as conn:
        before = D.stats()["papers"]
        D.upsert_paper(conn, {"title": "Uji Statistik Jumlah Paper"})
    assert D.stats()["papers"] == before + 1
