"""Unit test helper pembersih cache HTTP."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_clear_empties_the_cache():
    h.cache_put("k-clear-1", "https://example.org/a", 200, {"content-type": "text/plain"}, b"a")
    h.cache_put("k-clear-2", "https://example.org/b", 200, {"content-type": "text/plain"}, b"b")
    removed = h.cache_clear()
    stats = h.cache_stats()
    assert removed >= 2
    assert stats["entries"] == 0
