"""Ekstraktor dokumen multi-format untuk pipeline ingestion & upload chat.

Mendukung seluruh format wajib UAS:
- `.pdf` (via pypdf)
- `.docx` (Word OOXML via stdlib zipfile + ElementTree, tanpa dependensi biner tambahan)
- `.txt`, `.md`, `.markdown` (teks / Markdown UTF-8)
- `.csv` (konversi baris terstruktur ke teks/Markdown yang mudah di-chunk)
"""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".docx", ".txt", ".md", ".markdown", ".csv"}
)

_WORD_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def extract_pdf_bytes(data: bytes, max_pages: int = 200) -> str:
    """Ekstrak teks dari dokumen PDF."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages: list[str] = []
    for page in reader.pages[:max_pages]:
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(text)
    return "\n\n".join(pages).strip()


def extract_docx_bytes(data: bytes) -> str:
    """Ekstrak teks paragraf dan tabel dari file Microsoft Word (.docx)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("File .docx tidak memiliki word/document.xml yang valid.")
        xml_bytes = archive.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    blocks: list[str] = []

    body = root.find("w:body", _WORD_NS)
    if body is None:
        return ""

    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            texts = [t.text for t in child.findall(".//w:t", _WORD_NS) if t.text]
            paragraph = "".join(texts).strip()
            if not paragraph:
                continue
            # Deteksi gaya heading Word agar tetap terjaga saat chunking Markdown
            p_style = child.find("./w:pPr/w:pStyle", _WORD_NS)
            style_val = (
                p_style.attrib.get(f"{{{_WORD_NS['w']}}}val", "") if p_style is not None else ""
            )
            if style_val.lower().startswith("heading"):
                level_digits = "".join(ch for ch in style_val if ch.isdigit())
                level = max(1, min(int(level_digits), 6)) if level_digits else 2
                blocks.append(f"{'#' * level} {paragraph}")
            else:
                blocks.append(paragraph)
        elif tag == "tbl":
            rows_text: list[str] = []
            for row in child.findall(".//w:tr", _WORD_NS):
                cells: list[str] = []
                for cell in row.findall(".//w:tc", _WORD_NS):
                    cell_texts = [t.text for t in cell.findall(".//w:t", _WORD_NS) if t.text]
                    cells.append(" ".join("".join(cell_texts).split()))
                if any(cells):
                    rows_text.append(" | ".join(cells))
            if rows_text:
                blocks.append("\n".join(rows_text))

    return "\n\n".join(blocks).strip()


def extract_csv_bytes(data: bytes, title: str = "Dataset CSV") -> str:
    """Ekstrak dokumen CSV terstruktur menjadi teks Markdown yang ramah retrieval."""
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return text.strip()

    sections: list[str] = [f"# {title}"]
    for idx, row in enumerate(reader, start=1):
        items = [
            f"- **{key.strip()}**: {(value or '').strip()}"
            for key, value in row.items()
            if key and (value or "").strip()
        ]
        if not items:
            continue
        heading_candidate = (
            row.get("title")
            or row.get("judul")
            or row.get("question")
            or row.get("pertanyaan")
            or row.get("topic")
            or f"Entri {idx}"
        )
        sections.append(f"## {str(heading_candidate).strip()[:140]}\n" + "\n".join(items))
    return "\n\n".join(sections).strip()


def extract_text_from_bytes(filename: str, data: bytes) -> str:
    """Ekstrak teks dari bytes berdasarkan ekstensi file."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Format '{suffix or '(tanpa ekstensi)'}' tidak didukung. "
            f"Format yang didukung: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    if suffix == ".pdf":
        return extract_pdf_bytes(data)
    if suffix == ".docx":
        return extract_docx_bytes(data)
    if suffix == ".csv":
        return extract_csv_bytes(data, title=Path(filename).stem.replace("_", " ").title())
    return data.decode("utf-8", errors="replace").strip()


def extract_text_from_path(path: str | Path) -> str:
    """Baca file dari disk dan ekstrak teksnya sesuai format."""
    file_path = Path(path)
    return extract_text_from_bytes(file_path.name, file_path.read_bytes())
