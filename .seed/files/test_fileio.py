"""Unit test penulisan file atomik."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar.fileio import atomic_write_text


def test_atomic_write_creates_parent_and_content(tmp_path):
    target = tmp_path / "nested" / "out.txt"
    path = atomic_write_text(target, "halo\n")
    assert path == target
    assert target.read_text(encoding="utf-8") == "halo\n"
    assert not (tmp_path / "nested" / "out.txt.tmp").exists()


def test_atomic_write_replaces_existing_file(tmp_path):
    target = tmp_path / "out.txt"
    target.write_text("lama", encoding="utf-8")
    atomic_write_text(target, "baru")
    assert target.read_text(encoding="utf-8") == "baru"


def test_atomic_write_keeps_original_when_fsync_fails(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"
    target.write_text("lama", encoding="utf-8")

    def boom(fd):
        raise OSError("fsync gagal")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        atomic_write_text(target, "baru")
    assert target.read_text(encoding="utf-8") == "lama"
