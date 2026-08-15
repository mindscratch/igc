from igc.config import CAPTION_MAX_CHARS
from igc.textutils import extract_hashtags, post_url, truncate_caption


def test_extract_hashtags_basic():
    assert extract_hashtags("Try this! #LegDay #hypertrophy") == ["legday", "hypertrophy"]


def test_extract_hashtags_dedupes_preserving_order():
    assert extract_hashtags("#a #b #A") == ["a", "b"]


def test_extract_hashtags_unicode():
    assert extract_hashtags("#übung today") == ["übung"]


def test_extract_hashtags_empty_and_none():
    assert extract_hashtags(None) == []
    assert extract_hashtags("") == []
    assert extract_hashtags("no tags here") == []


def test_truncate_caption_boundary():
    long = "x" * (CAPTION_MAX_CHARS + 100)
    assert len(truncate_caption(long)) == CAPTION_MAX_CHARS
    assert truncate_caption("short") == "short"
    assert truncate_caption(None) is None
    assert truncate_caption("") is None


def test_post_url():
    assert post_url("AbC12_-x") == "https://www.instagram.com/p/AbC12_-x/"
