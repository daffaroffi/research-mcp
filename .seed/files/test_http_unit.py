"""Unit test lapisan HTTP: cache key, TTL per host, encoding, statistik."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_cache_key_is_order_independent():
    a = h._key("GET", "https://example.org/x", {"q": "a", "page": 1}, None)
    b = h._key("GET", "https://example.org/x", {"page": 1, "q": "a"}, None)
    assert a == b
    c = h._key("GET", "https://example.org/x", {"q": "b"}, None)
    assert a != c


def test_cache_key_differs_by_method_and_data():
    get_key = h._key("GET", "https://example.org/x", None, None)
    post_key = h._key("POST", "https://example.org/x", None, {"a": 1})
    assert get_key != post_key


def test_ttl_per_host_and_default():
    assert h._ttl_for("https://api.openalex.org/works") == 24 * 3600
    assert h._ttl_for("https://sinta.kemdiktisaintek.go.id/authors") == 12 * 3600
    assert h._ttl_for("https://example.org/file") == h.DEFAULT_TTL


def test_accept_encoding_covers_gzip_and_deflate():
    enc = h._accept_encoding()
    assert "gzip" in enc
    assert "deflate" in enc


def test_cache_stats_shape():
    stats = h.cache_stats()
    assert {"entries", "bytes", "path", "enabled"} <= set(stats)
    assert stats["entries"] >= 0
