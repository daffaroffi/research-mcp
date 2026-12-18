"""Unit test: ekstraksi PDF menulis file teks secara atomik."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import db as D
from iar import pdf as P


def test_extract_pages_writes_text_file_without_tmp(tmp_path):
    fitz = pytest.importorskip("fitz")
    D.init_db()

    pdf_path = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Abstract\nThis is a sample paper text with enough characters.")
    doc.save(str(pdf_path))
    doc.close()

    with D.db() as conn:
        paper_id = D.upsert_paper(conn, {"title": "Uji Ekstraksi PDF Atomik"})
        cur = conn.execute(
            "INSERT INTO pdf_documents(paper_id, url, path, bytes, sha256, source) VALUES (?,?,?,?,?,?)",
            (paper_id, "https://example.org/sample.pdf", str(pdf_path), 0, "sha-atomic-1", "example.org"),
        )
        pdf_id = cur.lastrowid

    result = P.extract_pages(pdf_id)
    assert result["status"] == "ok"
    text_file = Path(result["text_file"])
    assert text_file.exists()
    assert not text_file.with_name(text_file.name + ".tmp").exists()
    assert "[hal 1]" in text_file.read_text(encoding="utf-8")
