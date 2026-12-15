from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from ..models import SourceDoc
from ..text import clean_markdown_title as clean_title

USER_AGENT = "CyberGuardID/0.1 (RAG chatbot; defensive security knowledge base)"


class BaseSource(ABC):
    name: str

    @abstractmethod
    def fetch(self) -> list[SourceDoc]:
        """Ambil seluruh dokumen terbaru dari sumber. Harus thread-safe."""

    def _client(self, token: str = "") -> httpx.Client:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return httpx.Client(headers=headers, follow_redirects=True, timeout=60.0)


def extract_title(content: str, fallback: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            title = clean_title(stripped[2:].strip())
            if title:
                return title
            break
    return clean_title(fallback) or fallback


def humanize(stem: str) -> str:
    text = stem.replace("_Cheat_Sheet", "").replace("_", " ").strip()
    return text
