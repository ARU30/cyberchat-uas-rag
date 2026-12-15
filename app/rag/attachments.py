from __future__ import annotations

import re

from ..models import ChatAttachment, SearchHit
from .chunker import chunk_markdown
from .utils import fts_tokens

MAX_ATTACHMENT_CHARS = 60_000

_OWASP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "A01: Broken Access Control",
        re.compile(r"\b(a0?1(?::\d{4})?|broken access control|idor|access control)\b", re.I),
    ),
    (
        "A02: Cryptographic Failures",
        re.compile(r"\b(a0?2(?::\d{4})?|cryptographic failures?|sensitive data exposure)\b", re.I),
    ),
    (
        "A03: Injection",
        re.compile(r"\b(a0?3(?::\d{4})?|sql injection|sqli|command injection|nosql injection|xss)\b", re.I),
    ),
    (
        "A04: Insecure Design",
        re.compile(r"\b(a0?4(?::\d{4})?|insecure design|threat modeling)\b", re.I),
    ),
    (
        "A05: Security Misconfiguration",
        re.compile(r"\b(a0?5(?::\d{4})?|security misconfiguration|misconfiguration)\b", re.I),
    ),
    (
        "A06: Vulnerable and Outdated Components",
        re.compile(
            r"\b(a0?6(?::\d{4})?|vulnerable and outdated components?|outdated components?|software supply chain)\b",
            re.I,
        ),
    ),
    (
        "A07: Identification and Authentication Failures",
        re.compile(
            r"\b(a0?7(?::\d{4})?|identification and authentication failures?|broken authentication)\b",
            re.I,
        ),
    ),
    (
        "A08: Software and Data Integrity Failures",
        re.compile(
            r"\b(a0?8(?::\d{4})?|software and data integrity failures?|insecure deserialization)\b",
            re.I,
        ),
    ),
    (
        "A09: Security Logging and Monitoring Failures",
        re.compile(
            r"\b(a0?9(?::\d{4})?|security logging and monitoring failures?|logging and alerting)\b",
            re.I,
        ),
    ),
    (
        "A10: Server-Side Request Forgery (SSRF)",
        re.compile(
            r"\b(a10(?::\d{4})?|server[- ]side request forgery|ssrf|mishandling of exceptional conditions)\b",
            re.I,
        ),
    ),
)

_UPLOAD_ACTION_RE = re.compile(
    r"\b(upload|mengupload|diupload|unggah|mengunggah|diunggah|lampir|melampirkan|lampirkan|"
    r"attach|attaching|kirim|masukkan|tambahkan|tambah|impor|import)\b",
    re.I,
)
_DOCUMENT_NOUN_RE = re.compile(
    r"\b(dokumen|document|file|berkas|pdf|docx|word|csv|markdown|md|txt|jurnal|paper|materi|laporan|panduan|catatan|owasp)\b",
    re.I,
)
_USER_INTENT_CUE_RE = re.compile(
    r"\b(saya|aku|kami|user|pengguna|ingin|mau|hendak|bisa|bisakah|dapatkah|bolehkah|"
    r"gimana|bagaimana|cara|tutorial|langkah|fitur|tombol|di\s*sini|ke\s*(?:chatbot|bot|sistem|cyberguard|cyberchat|aplikasi)|"
    r"how\s+to|can\s+i|want\s+to|upload\s+dokumen|unggah\s+dokumen|lampirkan\s+dokumen)\b",
    re.I,
)
_SECURITY_UPLOAD_TOPIC_RE = re.compile(
    r"\b(kerentanan|vulnerability|vulnerabilities|celah|eksploit|exploit|serangan|attack|"
    r"webshell|shell|malware|bypass|unrestricted|rce|mime|magic\s*bytes|path\s*traversal|"
    r"cegah|mencegah|mitigasi|amankan|mengamankan|keamanan\s+fitur\s+upload|"
    r"file\s+upload\s+(?:cheat\s*sheet|security|vulnerability|attack|prevention|mitigation))\b",
    re.I,
)
_SUMMARY_INTENT_RE = re.compile(
    r"\b(ringkas|ringkasan|rangkum|rangkuman|analisis|analisa|jelaskan\s+(?:isi\s+)?dokumen|"
    r"isi\s+dokumen|bahas\s+dokumen|evaluasi|review|summarize|summary|overview|poin\s+utama)\b",
    re.I,
)
_OWASP_CODE_RE = re.compile(r"\ba(?:0?[1-9]|10)\b", re.I)


def detect_owasp_topics(text: str) -> list[str]:
    """Deteksi kategori OWASP Top 10 yang disebut di dalam dokumen."""
    found: list[str] = []
    for label, pattern in _OWASP_PATTERNS:
        if pattern.search(text):
            found.append(label)
    return found


def is_upload_intent(message: str) -> bool:
    """Deteksi apakah pengguna bertanya atau ingin mengunggah dokumen ke chatbot."""
    text = message.strip()
    if not text:
        return False
    if _SECURITY_UPLOAD_TOPIC_RE.search(text):
        return False
    if not _UPLOAD_ACTION_RE.search(text):
        return False
    if not _DOCUMENT_NOUN_RE.search(text):
        return False
    return bool(_USER_INTENT_CUE_RE.search(text))


def build_upload_guide_answer(serverless: bool, message: str = "") -> str:
    """Jawaban panduan Bahasa Indonesia saat user ingin mengunggah dokumen (termasuk OWASP Top 10)."""
    max_mb = 4 if serverless else 10
    mentions_owasp = bool(re.search(r"\bowasp\b", message, re.I))
    intro = (
        "Anda bisa langsung mengunggah dokumen **OWASP Top 10** di halaman chat ini agar "
        "CyberGuard membaca isinya, mendeteksi kategori **A01–A10** yang dibahas, dan "
        "menjawab pertanyaan Anda berdasarkan dokumen tersebut sekaligus memadukannya dengan "
        "referensi resmi OWASP."
        if mentions_owasp
        else (
            "Anda bisa langsung mengunggah dokumen keamanan siber (termasuk **OWASP Top 10**) "
            "di halaman chat ini agar CyberGuard membaca isinya dan menjawab pertanyaan Anda "
            "berdasarkan dokumen tersebut."
        )
    )
    return (
        f"{intro}\n\n"
        "### Cara Mengunggah Dokumen di Chat\n"
        "1. Klik tombol **ikon klip (Lampirkan dokumen)** di sebelah kiri kolom pertanyaan "
        "atau seret file (*drag & drop*) langsung ke area chat.\n"
        f"2. Pilih file dengan format **`.pdf`**, **`.docx`**, **`.md`**, **`.markdown`**, **`.txt`**, atau **`.csv`** "
        f"(ukuran maksimal **{max_mb} MB**).\n"
        "3. Setelah file terunggah, CyberGuard otomatis menganalisis dokumen tersebut dan "
        "melampirkannya pada sesi percakapan ini — Anda bisa langsung menanyakan detail, "
        "ringkasan, atau langkah mitigasi dari isi dokumen.\n\n"
        "### Privasi & Cakupan\n"
        "- **Khusus sesi chat (tanpa token admin):** dokumen lampiran hanya dipakai untuk "
        "percakapan aktif Anda dan tidak mengubah basis pengetahuan OWASP global.\n"
        "- **Basis pengetahuan bawaan:** CyberGuard juga sudah memuat **OWASP Top 10** dan "
        "**OWASP Cheat Sheet Series**, sehingga isi dokumen Anda bisa langsung dibandingkan "
        "atau dilengkapi dengan panduan mitigasi resmi.\n"
        "- **Penyimpanan permanen (khusus admin):** jika admin ingin menyimpan dokumen secara "
        "permanen ke basis pengetahuan bersama, gunakan endpoint `POST /api/admin/upload` "
        "dengan header `X-Admin-Token`.\n\n"
        "### Contoh Pertanyaan Setelah Unggah\n"
        "- *\"Ringkas temuan utama di dokumen OWASP Top 10 ini dan langkah mitigasinya.\"*\n"
        "- *\"Kategori OWASP Top 10 apa saja yang dibahas pada dokumen ini?\"*\n"
        "- *\"Jelaskan rekomendasi perbaikan untuk A01 atau SQL Injection berdasarkan dokumen ini.\"*"
    )


def retrieve_attachment_hits(
    attachments: list[ChatAttachment],
    question: str,
    chunk_size: int = 900,
    chunk_overlap: int = 120,
    limit: int = 4,
) -> list[SearchHit]:
    """Ambil potongan paling relevan dari dokumen yang dilampirkan pada sesi chat."""
    if not attachments or limit <= 0:
        return []

    query_tokens = set(fts_tokens(question))
    query_codes = {code.lower().replace("a0", "a") for code in _OWASP_CODE_RE.findall(question)}
    wants_summary = bool(_SUMMARY_INTENT_RE.search(question)) or len(query_tokens) <= 2

    scored: list[tuple[float, int, int, SearchHit]] = []
    for doc_index, attachment in enumerate(attachments):
        chunks = chunk_markdown(
            attachment.content,
            max_chars=chunk_size,
            overlap=chunk_overlap,
        )
        if not chunks:
            continue
        doc_id = f"session/{doc_index}/{attachment.title}"
        total = len(chunks)
        for ordinal, chunk in enumerate(chunks):
            heading = chunk.heading or ""
            body_tokens = set(fts_tokens(f"{attachment.title} {heading} {chunk.text}"))
            heading_tokens = set(fts_tokens(f"{attachment.title} {heading}"))
            overlap_count = len(query_tokens & body_tokens)
            heading_overlap = len(query_tokens & heading_tokens)

            chunk_codes = {
                code.lower().replace("a0", "a")
                for code in _OWASP_CODE_RE.findall(f"{heading} {chunk.text}")
            }
            code_bonus = 4.0 * len(query_codes & chunk_codes)

            # Prioritaskan kecocokan kata kunci, sambil memberi cakupan awal dokumen untuk ringkasan.
            lexical_score = overlap_count * 1.5 + heading_overlap * 2.0 + code_bonus
            position_bonus = (1.0 - (ordinal / max(total, 1))) * (1.2 if wants_summary else 0.15)
            score = lexical_score + position_bonus

            hit = SearchHit(
                chunk_id=f"{doc_id}::{ordinal}",
                doc_id=doc_id,
                source="session-upload",
                title=attachment.title,
                url=None,
                heading=chunk.heading,
                text=chunk.text,
                score=score,
            )
            scored.append((score, doc_index, ordinal, hit))

    if not scored:
        return []

    if wants_summary and all(item[0] < 2.0 for item in scored):
        # Ambil sampel tersebar dari awal hingga akhir agar ringkasan mencakup keseluruhan dokumen.
        ordered = sorted(scored, key=lambda item: (item[1], item[2]))
        if len(ordered) <= limit:
            return [item[3] for item in ordered]
        step = (len(ordered) - 1) / max(limit - 1, 1)
        picked_indices = sorted({round(i * step) for i in range(limit)})
        return [ordered[idx][3] for idx in picked_indices]

    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [item[3] for item in scored[:limit]]
