import re

from .config import CAPTION_MAX_CHARS

# Word chars only — IG hashtags allow letters/digits/underscore (unicode included).
_HASHTAG_RE = re.compile(r"#(\w+)", re.UNICODE)


def extract_hashtags(caption: str | None) -> list[str]:
    """Lowercased hashtags from a caption, '#' stripped, order kept, deduped."""
    if not caption:
        return []
    seen: dict[str, None] = {}
    for tag in _HASHTAG_RE.findall(caption):
        seen.setdefault(tag.lower())
    return list(seen)


def truncate_caption(caption: str | None) -> str | None:
    if not caption:
        return None
    return caption[:CAPTION_MAX_CHARS]


def post_url(shortcode: str) -> str:
    return f"https://www.instagram.com/p/{shortcode}/"
