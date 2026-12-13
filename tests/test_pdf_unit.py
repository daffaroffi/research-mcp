"""Unit test helper PDF: host dan slug dari URL."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar.pdf import _host, _url_slug


def test_host_keeps_netloc_only():
    url = "https://journal.uny.ac.id/index.php/jp/article/download/1/1"
    assert _host(url) == "journal.uny.ac.id"


def test_url_slug_uses_path_stem_limited_to_40_chars():
    assert _url_slug("https://example.org/pdf/laporan-akhir-2026.pdf") == "laporan-akhir-2026"
    long_slug = "https://example.org/" + ("a" * 80) + ".pdf"
    assert len(_url_slug(long_slug)) == 40


def test_url_slug_empty_path_falls_back_to_empty_string():
    assert _url_slug("https://example.org/") == ""
