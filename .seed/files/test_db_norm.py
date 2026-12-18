"""Unit test norm_title untuk huruf non-ASCII, tanda baca, dan spasi ganda."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iar import db as D


def test_norm_title_folds_case_and_punctuation():
    assert D.norm_title("ÉTUDE sur l’ÉDUCATION") == "étude sur l éducation"


def test_norm_title_drops_non_latin_scripts():
    assert D.norm_title("دراسة حالة") == ""


def test_norm_title_collapses_newlines_and_tabs():
    assert D.norm_title("a\n\tb") == "a b"
