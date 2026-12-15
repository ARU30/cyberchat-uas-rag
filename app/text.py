from __future__ import annotations

import re

_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_ATTR_RE = re.compile(r"\{:[^}]*\}")
_HTML_RE = re.compile(r"<[^>]+>")


def clean_markdown_title(text: str) -> str:
    """Buang markup gambar, atribut Kramdown, dan tag HTML dari judul/heading."""
    text = _IMAGE_RE.sub(" ", text)
    text = _ATTR_RE.sub(" ", text)
    text = _HTML_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -–—:|")
