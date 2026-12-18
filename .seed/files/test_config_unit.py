"""Unit test konfigurasi: default, email kontak, batas HTTP dan batch."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import config as cfg


def test_contact_email_is_wired_into_user_agents():
    assert cfg.CONTACT_EMAIL in cfg.USER_AGENT
    assert "mailto:" in cfg.USER_AGENT
    assert cfg.CONTACT_EMAIL in cfg.POLITE_UA


def test_bases_have_no_trailing_slash():
    assert not cfg.GARUDA_BASE.endswith("/")
    assert not cfg.SINTA_BASE.endswith("/")
    assert cfg.OPENALEX_BASE.startswith("https://")


def test_http_limits_are_positive():
    assert cfg.HTTP_TIMEOUT > 0
    assert cfg.CONNECT_TIMEOUT > 0
    assert cfg.CONCURRENCY >= 1
    assert cfg.MAX_RETRY_WAIT > 0
    assert cfg.MAX_PDF_BYTES > 0


def test_sinta_proxies_is_a_list_of_strings():
    assert isinstance(cfg.SINTA_PROXIES, list)
    assert all(isinstance(proxy, str) for proxy in cfg.SINTA_PROXIES)


def test_openalex_select_keeps_minimum_fields():
    fields = {field.strip() for field in cfg.OPENALEX_SELECT.split(",")}
    assert {"id", "doi", "display_name", "publication_year"} <= fields
    assert "best_oa_location" in fields
