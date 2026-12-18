"""Unit test: body besar tidak disimpan ke cache HTTP."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_put_skips_oversized_bodies(monkeypatch):
    h.cache_clear()
    monkeypatch.setattr(h.cfg, "HTTP_CACHE_MAX_BODY", 4)

    h.cache_put("k-big", "https://example.org/big", 200, {}, b"12345")
    assert h.cache_stats()["entries"] == 0

    h.cache_put("k-small", "https://example.org/small", 200, {}, b"123")
    assert h.cache_stats()["entries"] == 1
