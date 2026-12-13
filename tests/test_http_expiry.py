"""Unit test: cache_get mengabaikan entri yang sudah kedaluwarsa."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_get_ignores_expired_rows():
    h.cache_clear()
    h.cache_put("k-exp", "https://example.org/x", 200, {"content-type": "text/plain"}, b"data")
    db = h._cache()
    db.execute("UPDATE http_cache SET t = t - 1000 WHERE k = ?", ("k-exp",))
    db.commit()

    assert h.cache_get("k-exp", ttl=60) is None
    hit = h.cache_get("k-exp", ttl=3600)
    assert hit is not None
    assert hit["content"] == b"data"


def test_cache_get_disabled_ttl_returns_none():
    h.cache_put("k-ttl0", "https://example.org/y", 200, {}, b"data")
    assert h.cache_get("k-ttl0", ttl=0) is None
