"""Pipeline prapemrosesan teks (NLP Preprocessing) untuk dokumen dan kueri RAG.

Mencakup tahapan eksplisit:
1. Case folding (konversi huruf kecil)
2. Pembersihan markup (HTML, gambar Markdown, spasi berlebih)
3. Normalisasi tanda baca & karakter non-alfanumerik
4. Tokenizing
5. Stopword removal (Bahasa Indonesia & Bahasa Inggris)
6. Perhitungan kemiripan leksikal (Jaccard / overlap) untuk pencocokan input pengguna
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL_RE = re.compile(r"https?://\S+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s\-_:]")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-_:][a-z0-9]+)*")
_WHITESPACE_RE = re.compile(r"\s+")

# Stopword Bahasa Indonesia & Inggris untuk meningkatkan presisi pencocokan istilah teknis
STOPWORDS_ID: frozenset[str] = frozenset(
    {
        "ada",
        "adalah",
        "adanya",
        "agar",
        "akan",
        "aku",
        "anda",
        "antara",
        "apa",
        "apakah",
        "atau",
        "bagai",
        "bagaimana",
        "bagi",
        "bahwa",
        "banyak",
        "baru",
        "beberapa",
        "berikut",
        "bila",
        "bisa",
        "bisakah",
        "buat",
        "buatkan",
        "bukan",
        "cara",
        "coba",
        "dalam",
        "dan",
        "dapat",
        "dari",
        "dengan",
        "di",
        "dimana",
        "dua",
        "gimana",
        "hal",
        "hanya",
        "harus",
        "ia",
        "ini",
        "itu",
        "jadi",
        "jika",
        "jelaskan",
        "juga",
        "kami",
        "kapan",
        "karena",
        "ke",
        "kemudian",
        "kenapa",
        "kepada",
        "ketika",
        "kita",
        "lagi",
        "lain",
        "lebih",
        "maka",
        "masih",
        "mau",
        "melalui",
        "mengapa",
        "mengenai",
        "menjadi",
        "mereka",
        "misalnya",
        "namun",
        "oleh",
        "pada",
        "para",
        "perlu",
        "saat",
        "saja",
        "sama",
        "sangat",
        "satu",
        "saya",
        "sebagai",
        "sebuah",
        "secara",
        "sedang",
        "sehingga",
        "selain",
        "semua",
        "seperti",
        "serta",
        "setiap",
        "siapa",
        "sudah",
        "supaya",
        "tanpa",
        "tapi",
        "telah",
        "tentang",
        "terhadap",
        "tersebut",
        "tetapi",
        "tidak",
        "tolong",
        "untuk",
        "yaitu",
        "yang",
    }
)

STOPWORDS_EN: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "all",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "describe",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "explain",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "me",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "you",
        "your",
    }
)

STOPWORDS: frozenset[str] = STOPWORDS_ID | STOPWORDS_EN


@dataclass(slots=True)
class PreprocessedText:
    """Hasil lengkap tahapan prapemrosesan NLP untuk inspeksi dan retrieval."""

    original: str
    cleaned: str
    case_folded: str
    tokens: list[str]
    filtered_tokens: list[str]


def clean_text(text: str) -> str:
    """Bersihkan tag HTML, sintaks gambar/tautan Markdown, dan spasi berlebih."""
    text = _MD_IMAGE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def case_fold(text: str) -> str:
    """Konversi teks ke huruf kecil secara konsisten (case folding)."""
    return text.lower()


def tokenize(text: str, remove_stopwords: bool = False) -> list[str]:
    """Tokenisasi teks menjadi daftar kata/istilah teknis (termasuk kode seperti a01, cve-2024)."""
    folded = case_fold(clean_text(text))
    normalized = _NON_ALNUM_RE.sub(" ", folded)
    raw_tokens = _TOKEN_RE.findall(normalized)
    tokens: list[str] = []
    for tok in raw_tokens:
        if len(tok) < 2:
            continue
        if remove_stopwords and tok in STOPWORDS:
            continue
        tokens.append(tok)
    return tokens


def preprocess(text: str) -> PreprocessedText:
    """Jalankan pipeline prapemrosesan lengkap pada satu teks."""
    cleaned = clean_text(text)
    folded = case_fold(cleaned)
    all_tokens = tokenize(folded, remove_stopwords=False)
    filtered = [tok for tok in all_tokens if tok not in STOPWORDS]
    return PreprocessedText(
        original=text,
        cleaned=cleaned,
        case_folded=folded,
        tokens=all_tokens,
        filtered_tokens=filtered,
    )


def lexical_overlap_score(query: str, document: str) -> float:
    """Hitung skor cakupan token kueri terhadap dokumen (0.0 - 1.0)."""
    q_tokens = set(tokenize(query, remove_stopwords=True))
    if not q_tokens:
        q_tokens = set(tokenize(query, remove_stopwords=False))
    if not q_tokens:
        return 0.0
    d_tokens = set(tokenize(document, remove_stopwords=True))
    if not d_tokens:
        return 0.0
    return len(q_tokens & d_tokens) / len(q_tokens)


def jaccard_similarity(text_a: str, text_b: str) -> float:
    """Hitung Jaccard similarity berbasis token bebas stopword."""
    a = set(tokenize(text_a, remove_stopwords=True))
    b = set(tokenize(text_b, remove_stopwords=True))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
