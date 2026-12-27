"""Right-to-left layout of published digests."""
import asyncio
from collections import defaultdict
from pathlib import Path

import pytest
from rich.console import Console

from src.ai.localization import isolate, isolate_ltr, is_rtl
from src.models import Config
from src.processing import ProfileRegistry
from src.services.publisher import DigestPublisher
from src.storage.manager import StorageManager

PROFILES = Path(__file__).resolve().parents[1] / "profiles"


@pytest.mark.parametrize("language,expected", [
    ("ar", True), ("ar-SA", True), ("ar_EG", True), ("fa", True), ("he", True), ("ur", True),
    ("en", False), ("zh", False), ("ru", False), ("fr", False), ("arc", False),
])
def test_is_rtl(language, expected) -> None:
    assert is_rtl(language) is expected


def test_each_left_to_right_paragraph_is_isolated_on_its_own() -> None:
    text = "One.\n\nمرحبا\n\nTwo?"

    assert isolate_ltr(text, "ar") == "\u2066One.\u2069\n\nمرحبا\n\n\u2066Two?\u2069"
    assert isolate_ltr(text, "en") == text
    assert isolate_ltr("", "ar") == ""


def test_a_tag_takes_its_direction_from_its_first_letter() -> None:
    assert isolate("`#وسم`", "ar") == "\u2068`#وسم`\u2069"
    assert isolate("`#AI`", "en") == "`#AI`"


def test_isolation_survives_loose_blank_lines_and_stray_marks() -> None:
    assert isolate_ltr("One.\n \n\nTwo?", "ar") == "\u2066One.\u2069\n \n\n\u2066Two?\u2069"
    assert isolate_ltr("a\u2069b", "ar") == "\u2066ab\u2069"
    assert isolate("`#\u2069x`", "ar") == "\u2068`#x`\u2069"
