"""Unit test: CACHE_VERSION ikut menentukan cache key."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_key_changes_with_cache_version(monkeypatch):
    base = h._key("GET", "https://example.org/x", {"q": "a"}, None)
    monkeypatch.setattr(h, "CACHE_VERSION", "999")
    changed = h._key("GET", "https://example.org/x", {"q": "a"}, None)
    assert base != changed


def test_key_handles_none_params_and_bytes_data():
    with_params = h._key("GET", "https://example.org/x", {"q": "a"}, None)
    without_params = h._key("GET", "https://example.org/x", None, None)
    assert with_params != without_params
    with_data = h._key("POST", "https://example.org/x", None, b"raw-bytes")
    with_json = h._key("POST", "https://example.org/x", None, {"a": 1})
    assert with_data != with_json
