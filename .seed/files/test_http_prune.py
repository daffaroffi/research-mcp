"""Unit test cache_prune: cache HTTP dibatasi jumlah entrinya."""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_prune_keeps_newest_entries():
    h.cache_clear()
    for i in range(5):
        h.cache_put(f"k-prune-{i}", f"https://example.org/{i}", 200, {}, b"x")
        time.sleep(0.01)

    removed = h.cache_prune(2)
    assert removed == 3
    assert h.cache_stats()["entries"] == 2


def test_cache_prune_treats_zero_as_one():
    h.cache_clear()
    h.cache_put("k-zero-1", "https://example.org/z1", 200, {}, b"x")
    time.sleep(0.01)
    h.cache_put("k-zero-2", "https://example.org/z2", 200, {}, b"x")

    assert h.cache_prune(0) == 1
    assert h.cache_stats()["entries"] == 1
