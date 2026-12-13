"""Unit test tambahan guard keamanan: nama file, path traversal, signature PDF."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar.security import (
    UnsafeURLError,
    _is_private_ip,
    is_pdf_bytes,
    resolve_under,
    safe_filename,
    validate_url,
)


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.1.2.3", "192.168.1.10", "169.254.169.254", "::1", "not-an-ip"],
)
def test_private_ips_rejected(ip):
    assert _is_private_ip(ip) is True


def test_public_ip_accepted():
    assert _is_private_ip("93.184.216.34") is False


def test_safe_filename_strips_separators_and_spaces():
    assert "/" not in safe_filename("../../etc/passwd")
    assert " " not in safe_filename("laporan akhir bab 1")
    assert safe_filename("   ") == "paper"
    assert len(safe_filename("x" * 500)) <= 120


def test_resolve_under_stays_inside_base(tmp_path):
    dest = resolve_under(tmp_path, "../../etc/passwd")
    assert dest.parent == tmp_path.resolve()


def test_resolve_under_keeps_plain_name(tmp_path):
    assert resolve_under(tmp_path, "paper.pdf") == tmp_path.resolve() / "paper.pdf"


def test_pdf_signature_variants():
    assert is_pdf_bytes(b"%PDF-1.7")
    assert is_pdf_bytes(b"%PDF-2.0\n")
    assert not is_pdf_bytes(b"")
    assert not is_pdf_bytes(b"   %PDF-1.4")


def test_validate_url_rejects_missing_host_and_other_schemes():
    with pytest.raises(UnsafeURLError):
        validate_url("https:///only-path.pdf")
    with pytest.raises(UnsafeURLError):
        validate_url("ftp://example.com/a.pdf")
