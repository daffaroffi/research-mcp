"""Unit test parse_retry_after untuk header Retry-After."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import http as h


def test_parse_retry_after_seconds():
    assert h.parse_retry_after("5") == 5.0
    assert h.parse_retry_after("0") == 0.0


def test_parse_retry_after_default():
    assert h.parse_retry_after(None, default=3.0) == 3.0
    assert h.parse_retry_after("garbage", default=3.0) == 3.0


def test_parse_retry_after_http_date():
    when = datetime.now(timezone.utc) + timedelta(seconds=30)
    wait = h.parse_retry_after(format_datetime(when))
    assert 25 <= wait <= 35
