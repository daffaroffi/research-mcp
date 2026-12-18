"""Unit test: cache_put lalu cache_get mengembalikan payload utuh."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_roundtrip_keeps_headers_and_status():
    h.cache_clear()
    h.cache_put("k-rt", "https://example.org/rt", 201, {"content-type": "application/pdf"}, b"%PDF-1.7")
    hit = h.cache_get("k-rt", ttl=60)
    assert hit["status"] == 201
    assert hit["headers"] == {"content-type": "application/pdf"}
    assert hit["content"] == b"%PDF-1.7"
    assert hit["cached"] is True


def test_cache_put_replaces_same_key():
    h.cache_clear()
    h.cache_put("k-same", "https://example.org/a", 200, {}, b"lama")
    h.cache_put("k-same", "https://example.org/a", 200, {}, b"baru")
    assert h.cache_stats()["entries"] == 1
    assert h.cache_get("k-same", ttl=60)["content"] == b"baru"
