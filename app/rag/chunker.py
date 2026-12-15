"""Pemotongan dokumen Markdown menjadi potongan kecil yang siap di-embed."""

from __future__ import annotations

import re

from ..models import TextChunk
from ..text import clean_markdown_title

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _is_fence(line: str) -> str | None:
    stripped = line.strip()
    if stripped.startswith("```"):
        return "```"
    if stripped.startswith("~~~"):
        return "~~~"
    return None


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].lstrip("\n")
    return text


def _sections(markdown: str) -> list[tuple[str | None, str]]:
    """Pecah Markdown per heading, dengan jalur heading (hierarki) sebagai konteks."""
    sections: list[tuple[str | None, str]] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    current_heading: str | None = None
    fence: str | None = None

    def flush() -> None:
        nonlocal buf
        body = "\n".join(buf).strip()
        if body:
            sections.append((current_heading, body))
        buf = []

    for line in markdown.splitlines():
        marker = _is_fence(line)
        if marker:
            if fence is None:
                fence = marker
            elif marker == fence:
                fence = None
            buf.append(line)
            continue

        if fence is None:
            match = _HEADING_RE.match(line)
            if match:
                flush()
                level = len(match.group(1))
                title = clean_markdown_title(match.group(2)) or match.group(2).strip()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, title))
                current_heading = " > ".join(t for _, t in stack) if stack else None
                continue

        buf.append(line)

    flush()
    return sections


def _blocks(text: str) -> list[str]:
    """Pecah teks per blok paragraf, tetapi jaga blok kode tetap utuh."""
    blocks: list[str] = []
    buf: list[str] = []
    fence: str | None = None

    for line in text.splitlines():
        marker = _is_fence(line)
        if marker:
            if fence is None:
                fence = marker
            elif marker == fence:
                fence = None
            buf.append(line)
            continue

        if fence is None and not line.strip():
            if buf:
                block = "\n".join(buf).strip()
                if block:
                    blocks.append(block)
                buf = []
        else:
            buf.append(line)

    if buf:
        block = "\n".join(buf).strip()
        if block:
            blocks.append(block)
    return blocks


def _hard_split(text: str, max_chars: int, overlap: int) -> list[str]:
    """Potong teks yang lebih panjang dari max_chars pada batas baris."""
    out: list[str] = []
    start = 0
    size = len(text)
    while start < size:
        end = min(start + max_chars, size)
        if end < size:
            newline = text.rfind("\n", start + max_chars // 2, end)
            if newline != -1:
                end = newline
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= size:
            break
        start = max(end - overlap, start + 1)
    return out


def _split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current = ""
    for block in _blocks(text):
        if len(block) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_hard_split(block, max_chars, overlap))
            continue

        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = block

    if current:
        chunks.append(current)
    return chunks


def chunk_markdown(
    content: str,
    max_chars: int = 900,
    overlap: int = 120,
    min_chars: int = 30,
) -> list[TextChunk]:
    """Ubah Markdown menjadi daftar TextChunk dengan heading sebagai metadata."""
    content = _strip_frontmatter(content)
    result: list[TextChunk] = []

    for heading, body in _sections(content):
        for piece in _split_text(body, max_chars, overlap):
            if len(piece) < min_chars:
                continue
            result.append(TextChunk(heading=heading, text=piece))

    if not result and content.strip():
        result.append(TextChunk(heading=None, text=content.strip()[:max_chars]))

    return result


def chunk_fixed_size(
    content: str,
    max_chars: int = 900,
    overlap: int = 120,
    min_chars: int = 30,
) -> list[TextChunk]:
    """Strategi pembanding: Fixed-Size Chunking berbasis panjang karakter tetap + overlap.

    Mengabaikan struktur heading/paragraf sehingga cocok sebagai baseline perbandingan
    terhadap Recursive/Heading-Aware Chunking pada evaluasi ablasi UAS.
    """
    cleaned = _strip_frontmatter(content).strip()
    if not cleaned:
        return []

    step = max(1, max_chars - max(0, min(overlap, max_chars - 1)))
    result: list[TextChunk] = []
    size = len(cleaned)
    start = 0
    chunk_idx = 0

    while start < size:
        end = min(start + max_chars, size)
        piece = cleaned[start:end].strip()
        if len(piece) >= min_chars or (not result and piece):
            chunk_idx += 1
            result.append(TextChunk(heading=f"Fixed Chunk #{chunk_idx}", text=piece))
        if end >= size:
            break
        start += step

    return result


def chunk_document(
    content: str,
    strategy: str = "recursive",
    max_chars: int = 900,
    overlap: int = 120,
    min_chars: int = 30,
) -> list[TextChunk]:
    """Antarmuka terpadu untuk memilih strategi chunking ('recursive' atau 'fixed')."""
    normalized = (strategy or "recursive").strip().lower()
    if normalized in {"fixed", "fixed_size", "fixed-size"}:
        return chunk_fixed_size(
            content,
            max_chars=max_chars,
            overlap=overlap,
            min_chars=min_chars,
        )
    if normalized in {"recursive", "semantic", "markdown", "heading"}:
        return chunk_markdown(
            content,
            max_chars=max_chars,
            overlap=overlap,
            min_chars=min_chars,
        )
    raise ValueError(f"Strategi chunking tidak dikenal: {strategy!r}. Gunakan 'recursive' atau 'fixed'.")


def embedding_text(title: str, heading: str | None, text: str) -> str:
    """Teks yang di-embed: judul + heading + isi, agar konteks tidak hilang."""
    parts = [title, heading or "", text]
    return "\n".join(p for p in parts if p).strip()
