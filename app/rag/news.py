"""Berita keamanan siber terkini via Gemini API + Grounding with Google Search.

Modul ini memakai endpoint native Gemini (`generateContent`) dengan tool `google_search`
sehingga jawaban/berita diambil dari hasil pencarian Google yang aktual, lengkap dengan
sumber web (grounding chunks). Tidak membutuhkan database sehingga aman di Vercel.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GEMINI_NATIVE_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_NEWS_MODEL = "gemini-3.5-flash-lite"
FALLBACK_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")
LEGACY_GEMINI_MODELS = {
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.8-flash",
}
NEWS_CACHE_TTL_SECONDS = 3 * 60 * 60
MAX_NEWS_ITEMS = 8

REGION_INTERNATIONAL = "internasional"
REGION_NATIONAL = "nasional"
REGION_LABELS = {REGION_INTERNATIONAL: "Internasional", REGION_NATIONAL: "Nasional"}


@dataclass(frozen=True, slots=True)
class NewsFeed:
    """Satu feed RSS/Atom berita keamanan siber.

    `filter_cyber=True` dipakai untuk feed teknologi umum (mis. kanal tekno media nasional)
    sehingga hanya artikel yang relevan dengan keamanan siber yang diambil.
    """

    name: str
    url: str
    region: str = REGION_INTERNATIONAL
    filter_cyber: bool = False


_GOOGLE_NEWS_ID_QUERY = (
    "https://news.google.com/rss/search?q=%22keamanan+siber%22+OR+%22serangan+siber%22+OR+"
    "%22kebocoran+data%22+OR+peretasan+OR+ransomware+OR+BSSN+when:7d"
    "&hl=id&gl=ID&ceid=ID:id"
)

LIVE_CYBER_RSS_FEEDS: tuple[NewsFeed, ...] = (
    # ---- Internasional (media khusus keamanan siber)
    NewsFeed("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
    NewsFeed("BleepingComputer", "https://www.bleepingcomputer.com/feed/"),
    NewsFeed("SecurityWeek", "https://www.securityweek.com/feed/"),
    NewsFeed("Dark Reading", "https://www.darkreading.com/rss.xml"),
    NewsFeed("The Record", "https://therecord.media/feed"),
    NewsFeed("Krebs on Security", "https://krebsonsecurity.com/feed/"),
    NewsFeed("Cybersecurity Dive", "https://www.cybersecuritydive.com/feeds/news/"),
    NewsFeed("WeLiveSecurity (ESET)", "https://www.welivesecurity.com/en/rss/feed/"),
    NewsFeed("SANS Internet Storm Center", "https://isc.sans.edu/rssfeed_full.xml"),
    # ---- Nasional (Indonesia)
    NewsFeed("Google News Indonesia", _GOOGLE_NEWS_ID_QUERY, REGION_NATIONAL),
    NewsFeed("CNN Indonesia Teknologi", "https://www.cnnindonesia.com/teknologi/rss", REGION_NATIONAL, True),
    NewsFeed("CNBC Indonesia Tech", "https://www.cnbcindonesia.com/tech/rss", REGION_NATIONAL, True),
    NewsFeed("Antara Tekno", "https://www.antaranews.com/rss/tekno.xml", REGION_NATIONAL, True),
    NewsFeed("detikInet", "https://inet.detik.com/rss", REGION_NATIONAL, True),
    NewsFeed("Liputan6 Tekno", "https://feed.liputan6.com/rss/tekno", REGION_NATIONAL, True),
    NewsFeed("SindoNews Tekno", "https://tekno.sindonews.com/rss", REGION_NATIONAL, True),
)

_CYBER_RELEVANCE_RE = re.compile(
    r"(siber|cyber|keamanan\s+(?:digital|data|informasi)|peretas|diretas|meretas|retas|hacker|"
    r"hack|bocor|kebocoran|data\s+pribadi|uu\s+pdp|pelindungan\s+data|ransomware|malware|"
    r"phishing|spyware|trojan|botnet|virus\s+komputer|serangan\s+ddos|ddos|kerentanan|"
    r"celah\s+keamanan|vulnerab|exploit|eksploit|zero[- ]day|cve-\d|bssn|csirt|"
    r"pembobolan|dibobol|penipuan\s+(?:online|digital)|social\s+engineering|rekayasa\s+sosial|"
    r"skimming|deepfake|kredensial|credential|breach)",
    re.I,
)


def is_cyber_relevant(text: str) -> bool:
    return bool(_CYBER_RELEVANCE_RE.search(text or ""))


def parse_extra_feeds(raw: str) -> tuple[NewsFeed, ...]:
    """Parse `NEWS_EXTRA_FEEDS`: `Nama|URL|nasional;Nama2|URL2|internasional[|filter]`."""
    feeds: list[NewsFeed] = []
    for entry in (raw or "").split(";"):
        parts = [p.strip() for p in entry.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1].startswith(("https://", "http://")):
            continue
        region = parts[2].lower() if len(parts) > 2 and parts[2] else REGION_INTERNATIONAL
        if region not in REGION_LABELS:
            region = REGION_INTERNATIONAL
        use_filter = len(parts) > 3 and parts[3].lower() in {"filter", "1", "true", "ya"}
        feeds.append(NewsFeed(parts[0][:80], parts[1], region, use_filter))
    return tuple(feeds)


def all_news_feeds(extra: str = "") -> tuple[NewsFeed, ...]:
    return LIVE_CYBER_RSS_FEEDS + parse_extra_feeds(extra)

_NEWS_INTENT_RE = re.compile(
    r"\b(berita|kabar|news|headline|tajuk|terkini|terbaru|terupdate|ter-update|latest|recent|"
    r"breaking|hari\s+ini|minggu\s+ini|pekan\s+ini|bulan\s+ini|tahun\s+ini|kemarin|"
    r"baru[- ]baru\s+ini|belakangan\s+ini|sedang\s+(?:ramai|viral|trending)|trending|viral|"
    r"tren\s+(?:serangan|ancaman|keamanan)|insiden\s+terbaru|serangan\s+terbaru|"
    r"kebocoran\s+data\s+terbaru|cve\s+terbaru|zero[- ]day\s+terbaru|update\s+keamanan)\b",
    re.I,
)

NEWS_DIGEST_PROMPT = """Gunakan Google Search untuk mengumpulkan {limit} berita keamanan siber PALING TERBARU (prioritaskan 7 hari terakhir hingga hari ini, {today}) dari sumber kredibel global maupun Indonesia (misalnya BSSN, The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, CISA, Kompas Tekno, dsb.).

Cakup ragam topik: ransomware, kebocoran data, kerentanan kritis/CVE & zero-day yang dieksploitasi, serangan terhadap infrastruktur/pemerintahan, malware/phishing baru, serta kebijakan/regulasi keamanan siber.

Balas HANYA dengan JSON array valid (tanpa teks lain) dengan format:
[
  {{
    "title": "judul berita singkat dalam Bahasa Indonesia",
    "summary": "ringkasan 2-3 kalimat dalam Bahasa Indonesia: apa yang terjadi, siapa terdampak, dan dampaknya",
    "category": "Ransomware | Kebocoran Data | Kerentanan | Malware | Phishing | Regulasi | Infrastruktur | Lainnya",
    "severity": "Kritis | Tinggi | Sedang | Info",
    "date": "YYYY-MM-DD (perkiraan tanggal publikasi)",
    "source": "nama media/sumber utama",
    "action": "1 kalimat rekomendasi defensif singkat untuk organisasi"
  }}
]"""

NEWS_CHAT_ADDENDUM = """

Konteks tambahan (mode berita terkini):
- Anda memiliki akses Google Search. Gunakan pencarian untuk menjawab pertanyaan tentang berita, insiden, kerentanan, atau tren keamanan siber yang terbaru/aktual. Hari ini adalah {today}.
- Sebutkan tanggal kejadian/publikasi dan nama sumber untuk setiap berita yang dibahas.
- Setelah merangkum berita, berikan analisis dampak dan rekomendasi langkah defensif yang praktis.
- Jika informasi masih berkembang atau belum terkonfirmasi, nyatakan dengan jelas."""


@dataclass(slots=True)
class GroundedSource:
    title: str
    uri: str
    snippet: str = ""


@dataclass(slots=True)
class GroundedResult:
    text: str
    sources: list[GroundedSource] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)


class GeminiSearchError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def today_label() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def is_news_intent(message: str) -> bool:
    """Apakah pertanyaan meminta informasi aktual/berita terkini."""
    return bool(_NEWS_INTENT_RE.search(message or ""))


def resolve_news_model(model_name: str | None) -> str:
    name = (model_name or "").strip()
    if name.startswith("models/"):
        name = name[len("models/") :]
    name = LEGACY_GEMINI_MODELS.get(name.lower(), name)
    if name and "gemini" in name.lower() and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", name):
        return name
    return DEFAULT_NEWS_MODEL


def grounding_available(api_key: str | None, base_url: str | None = "") -> bool:
    key = (api_key or "").strip()
    if not key:
        return False
    return key.startswith("AIza") or "generativelanguage.googleapis.com" in (base_url or "")


def describe_search_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status in (400, 401, 403):
        return (
            f"API key Gemini ditolak atau tidak memiliki akses Google Search grounding (HTTP {status})."
        )
    if status == 404:
        return "Model Gemini untuk pencarian berita tidak ditemukan (HTTP 404)."
    if status == 429:
        return "Kuota/rate limit Gemini tercapai (HTTP 429). Coba lagi beberapa saat lagi."
    if status:
        return f"Layanan Gemini mengembalikan HTTP {status}."
    return "Tidak dapat terhubung ke layanan Gemini (periksa koneksi internet server)."


def _build_payload(
    contents: list[dict[str, Any]],
    system_instruction: str | None,
    temperature: float,
    max_output_tokens: int,
    use_google_search: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }
    if use_google_search:
        payload["tools"] = [{"google_search": {}}]
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    return payload


def add_inline_citations(text: str, supports: list[dict[str, Any]], source_count: int) -> str:
    """Sisipkan penanda [n] berdasarkan groundingSupports (indeks dalam byte UTF-8)."""
    if not text or not supports or source_count <= 0:
        return text
    raw = text.encode("utf-8")
    inserts: dict[int, list[int]] = {}
    for support in supports:
        segment = support.get("segment") or {}
        end = segment.get("endIndex")
        indices = support.get("groundingChunkIndices") or []
        if not isinstance(end, int) or end <= 0 or end > len(raw):
            continue
        valid = sorted({int(i) + 1 for i in indices if isinstance(i, int) and 0 <= i < source_count})
        if not valid:
            continue
        bucket = inserts.setdefault(end, [])
        for number in valid:
            if number not in bucket:
                bucket.append(number)

    for end in sorted(inserts, reverse=True):
        # Jangan memotong karakter multibyte: geser ke batas karakter terdekat.
        position = end
        while position < len(raw) and (raw[position] & 0xC0) == 0x80:
            position += 1
        marker = "".join(f"[{n}]" for n in inserts[end][:3]).encode("utf-8")
        raw = raw[:position] + marker + raw[position:]
    return raw.decode("utf-8", errors="replace")


def parse_grounded_response(body: dict[str, Any], with_inline_citations: bool = True) -> GroundedResult:
    candidates = body.get("candidates") or []
    if not candidates:
        feedback = body.get("promptFeedback") or {}
        reason = feedback.get("blockReason") or "tidak ada kandidat jawaban"
        raise GeminiSearchError(f"Gemini tidak mengembalikan jawaban ({reason}).")

    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts if isinstance(part, dict)).strip()

    metadata = candidate.get("groundingMetadata") or {}
    sources: list[GroundedSource] = []
    for chunk in metadata.get("groundingChunks") or []:
        web = (chunk or {}).get("web") or {}
        uri = str(web.get("uri") or "").strip()
        if not uri.startswith(("https://", "http://")):
            continue
        title = str(web.get("title") or "").strip() or "Sumber web"
        sources.append(GroundedSource(title=title[:200], uri=uri))

    supports = metadata.get("groundingSupports") or []
    for support in supports:
        segment_text = str((support.get("segment") or {}).get("text") or "").strip()
        if not segment_text:
            continue
        for index in support.get("groundingChunkIndices") or []:
            if isinstance(index, int) and 0 <= index < len(sources) and not sources[index].snippet:
                sources[index].snippet = segment_text[:280]

    if with_inline_citations and sources:
        text = add_inline_citations(text, supports, len(sources))

    queries = [str(q) for q in (metadata.get("webSearchQueries") or []) if q]
    if not text:
        raise GeminiSearchError("Gemini mengembalikan jawaban kosong.")
    return GroundedResult(text=text, sources=sources, queries=queries)


class GeminiSearchClient:
    """Klien minimal Gemini `generateContent` dengan Google Search grounding."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_NEWS_MODEL,
        timeout: float = 90.0,
        base_url: str = GEMINI_NATIVE_BASE_URL,
        transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise GeminiSearchError("API key Gemini belum diatur.")
        self.api_key = api_key
        self.model = resolve_news_model(model)
        self.timeout = timeout
        self.url = f"{base_url.rstrip('/')}/models/{self.model}:generateContent"
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json", "x-goog-api-key": self.api_key}

    @staticmethod
    def _handle(response: httpx.Response, inline: bool) -> GroundedResult:
        if response.status_code >= 400:
            detail = ""
            try:
                detail = str((response.json().get("error") or {}).get("message") or "")[:700]
            except ValueError:
                detail = ""
            raise GeminiSearchError(
                f"Gemini HTTP {response.status_code}: {detail}".strip(),
                status_code=response.status_code,
            )
        return parse_grounded_response(response.json(), with_inline_citations=inline)

    def generate(
        self,
        contents: list[dict[str, Any]],
        system_instruction: str | None = None,
        temperature: float = 0.3,
        max_output_tokens: int = 8192,
        inline_citations: bool = True,
        use_google_search: bool = True,
    ) -> GroundedResult:
        payload = _build_payload(
            contents,
            system_instruction,
            temperature,
            max_output_tokens,
            use_google_search=use_google_search,
        )
        kwargs: dict[str, Any] = {"timeout": httpx.Timeout(self.timeout, connect=15.0)}
        if self.transport is not None:
            kwargs["transport"] = self.transport
        try:
            with httpx.Client(**kwargs) as client:
                response = client.post(self.url, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise GeminiSearchError(f"Koneksi ke Gemini gagal: {type(exc).__name__}") from exc
        return self._handle(response, inline_citations)

    async def agenerate(
        self,
        contents: list[dict[str, Any]],
        system_instruction: str | None = None,
        temperature: float = 0.3,
        max_output_tokens: int = 8192,
        inline_citations: bool = True,
        use_google_search: bool = True,
    ) -> GroundedResult:
        payload = _build_payload(
            contents,
            system_instruction,
            temperature,
            max_output_tokens,
            use_google_search=use_google_search,
        )
        kwargs: dict[str, Any] = {"timeout": httpx.Timeout(self.timeout, connect=15.0)}
        if self.transport is not None:
            kwargs["transport"] = self.transport
        try:
            async with httpx.AsyncClient(**kwargs) as client:
                response = await client.post(self.url, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise GeminiSearchError(f"Koneksi ke Gemini gagal: {type(exc).__name__}") from exc
        return self._handle(response, inline_citations)


def history_to_contents(history: list[Any], question: str, limit: int = 6) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for message in history[-limit:]:
        role = "model" if getattr(message, "role", "user") == "assistant" else "user"
        text = str(getattr(message, "content", ""))[:2000]
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": question}]})
    return contents


# --------------------------------------------------------------------- digest


_SEVERITIES = {"kritis", "tinggi", "sedang", "info"}


def _extract_json_array(text: str) -> list[Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end <= start:
        raise GeminiSearchError("Format berita dari Gemini tidak dapat dibaca (JSON tidak ditemukan).")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise GeminiSearchError("Format berita dari Gemini tidak valid (JSON rusak).") from exc
    if not isinstance(data, list):
        raise GeminiSearchError("Format berita dari Gemini tidak valid (bukan array).")
    return data


def _clean_field(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def normalize_news_items(raw_items: list[Any], limit: int = MAX_NEWS_ITEMS) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        title = _clean_field(raw.get("title"), 180)
        summary = _clean_field(raw.get("summary"), 700)
        if not title or not summary:
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        severity = _clean_field(raw.get("severity"), 20).capitalize() or "Info"
        if severity.lower() not in _SEVERITIES:
            severity = "Info"
        item = {
            "id": hashlib.sha1(key.encode("utf-8")).hexdigest()[:12],
            "title": title,
            "summary": summary,
            "category": _clean_field(raw.get("category"), 40) or "Lainnya",
            "severity": severity,
            "date": _clean_field(raw.get("date"), 20),
            "source": _clean_field(raw.get("source"), 80),
            "action": _clean_field(raw.get("action"), 300),
        }
        url = _clean_field(raw.get("url"), 600)
        if url.startswith(("https://", "http://")):
            item["url"] = url
        region = _clean_field(raw.get("region"), 20).lower()
        if region in REGION_LABELS:
            item["region"] = region
        items.append(item)
        if len(items) >= limit:
            break
    return items


def build_news_digest(result: GroundedResult, model: str, limit: int = MAX_NEWS_ITEMS) -> dict[str, Any]:
    items = normalize_news_items(_extract_json_array(result.text), limit=limit)
    if not items:
        raise GeminiSearchError("Gemini tidak menemukan berita keamanan siber yang valid.")
    return {
        "available": True,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model,
        "items": items,
        "sources": [{"title": s.title, "url": s.uri} for s in result.sources[:12]],
        "queries": result.queries[:6],
    }


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", html.unescape(text or ""))).strip()


def _parse_rss_date(raw: str) -> tuple[float, str]:
    text = (raw or "").strip()
    if not text:
        return 0.0, today_label()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp(), dt.astimezone(UTC).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp(), dt.astimezone(UTC).strftime("%Y-%m-%d")
    except ValueError:
        return 0.0, text[:10]


def _classify_cyber_article(title: str, summary: str) -> tuple[str, str]:
    blob = f"{title} {summary}".lower()
    if any(k in blob for k in ("ransomware", "extortion", "lockbit", "clop", "ransom")):
        category = "Ransomware"
    elif any(k in blob for k in ("breach", "leak", "exposed", "stolen data", "kebocoran", "bocor", "data pribadi")):
        category = "Kebocoran Data"
    elif any(k in blob for k in ("cve-", "zero-day", "0-day", "vulnerability", "rce", "exploit", "flaw", "patch", "kerentanan", "celah keamanan")):
        category = "Kerentanan"
    elif any(k in blob for k in ("phishing", "scam", "credential", "social engineering", "penipuan", "rekayasa sosial")):
        category = "Phishing"
    elif any(k in blob for k in ("malware", "trojan", "botnet", "spyware", "infostealer", "backdoor", "virus")):
        category = "Malware"
    elif any(k in blob for k in ("cisa", "advisory", "regulation", "law", "policy", "compliance", "regulasi", "uu pdp", "undang-undang", "bssn")):
        category = "Regulasi"
    else:
        category = "Keamanan Siber"

    if any(k in blob for k in ("zero-day", "0-day", "actively exploited", "critical", "kritis", "rce", "kev")):
        severity = "Kritis"
    elif any(k in blob for k in ("ransomware", "breach", "high", "malware", "exploit", "cve-")):
        severity = "Tinggi"
    elif any(k in blob for k in ("phishing", "advisory", "update", "patch")):
        severity = "Sedang"
    else:
        severity = "Info"
    return category, severity


def _fetch_feed_xml(feed: NewsFeed) -> ET.Element | None:
    try:
        with httpx.Client(
            timeout=httpx.Timeout(12.0, connect=6.0),
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; CyberGuardID/0.3; +https://cyber-news-id.vercel.app)",
                "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
            },
        ) as client:
            res = client.get(feed.url)
            if res.status_code >= 400:
                logger.debug("Feed %s HTTP %s", feed.name, res.status_code)
                return None
            return ET.fromstring(res.content)
    except Exception as exc:
        logger.debug("Gagal memuat RSS %s: %s", feed.name, exc)
        return None


def parse_feed_entries(root: ET.Element, feed: NewsFeed, per_feed: int = 4) -> list[dict[str, Any]]:
    """Ubah XML RSS/Atom menjadi daftar artikel ter-normalisasi."""
    rows: list[dict[str, Any]] = []
    # Mendukung RSS <item> dan Atom <entry>
    entries = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    # Feed tekno umum perlu dipindai lebih banyak karena difilter berdasarkan relevansi siber.
    scan_limit = max(per_feed * 8, 40) if feed.filter_cyber else per_feed * 2
    for entry in entries[:scan_limit]:
        if len(rows) >= per_feed:
            break
        title = _strip_html(
            entry.findtext("title") or entry.findtext("{http://www.w3.org/2005/Atom}title") or ""
        )
        link = (entry.findtext("link") or "").strip()
        if not link:
            atom_link = entry.find("{http://www.w3.org/2005/Atom}link")
            if atom_link is not None:
                link = (atom_link.attrib.get("href") or "").strip()
        desc = _strip_html(
            entry.findtext("description")
            or entry.findtext("{http://www.w3.org/2005/Atom}summary")
            or entry.findtext("{http://www.w3.org/2005/Atom}content")
            or ""
        )
        pub = (
            entry.findtext("pubDate")
            or entry.findtext("{http://www.w3.org/2005/Atom}updated")
            or entry.findtext("{http://www.w3.org/2005/Atom}published")
            or ""
        )
        if not title:
            continue
        source_name = feed.name
        # Google News: ambil nama penerbit asli dan buang sufiks " - Penerbit" dari judul.
        publisher = _strip_html(entry.findtext("source") or "")
        if publisher:
            source_name = publisher[:80]
            if title.endswith(f" - {publisher}"):
                title = title[: -len(publisher) - 3].strip()
            if desc.startswith(title):
                desc = ""
        if feed.filter_cyber and not is_cyber_relevant(f"{title} {desc}"):
            continue
        ts, date_str = _parse_rss_date(pub)
        category, severity = _classify_cyber_article(title, desc)
        rows.append(
            {
                "ts": ts,
                "title": title[:180],
                "summary": (desc or title)[:1500],
                "category": category,
                "severity": severity,
                "date": date_str,
                "source": source_name,
                "feed": feed.name,
                "region": feed.region,
                "url": link if link.startswith(("https://", "http://")) else "",
                "action": "Periksa sistem terdampak, pantau indikator kompromi, dan terapkan pembaruan keamanan vendor.",
            }
        )
    return rows


def _fetch_single_rss(feed: NewsFeed, per_feed: int = 4) -> list[dict[str, Any]]:
    root = _fetch_feed_xml(feed)
    if root is None:
        return []
    try:
        return parse_feed_entries(root, feed, per_feed)
    except Exception as exc:  # feed rusak tidak boleh menggagalkan feed lain
        logger.debug("Gagal mem-parse RSS %s: %s", feed.name, exc)
        return []


def _dedupe_sorted(articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    articles = sorted(articles, key=lambda item: item.get("ts", 0.0), reverse=True)
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in articles:
        key = re.sub(r"\W+", " ", item["title"].lower()).strip()
        url_key = item.get("url") or key
        if key in seen or url_key in seen:
            continue
        seen.update({key, url_key})
        unique.append(item)
    return unique


def balance_by_region(articles: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Seimbangkan berita nasional & internasional (bergantian), lalu urutkan terbaru dulu."""
    unique = _dedupe_sorted(articles)
    buckets = {
        region: [a for a in unique if a.get("region", REGION_INTERNATIONAL) == region]
        for region in (REGION_INTERNATIONAL, REGION_NATIONAL)
    }
    picked: list[dict[str, Any]] = []
    while len(picked) < limit and any(buckets.values()):
        for region in (REGION_INTERNATIONAL, REGION_NATIONAL):
            if buckets[region] and len(picked) < limit:
                picked.append(buckets[region].pop(0))
    picked.sort(key=lambda item: item.get("ts", 0.0), reverse=True)
    return picked


def fetch_live_rss_articles(
    limit: int = MAX_NEWS_ITEMS,
    per_feed: int = 4,
    feeds: tuple[NewsFeed, ...] | None = None,
) -> list[dict[str, Any]]:
    """Ambil berita keamanan siber aktual dari feed nasional & internasional (tanpa kuota API)."""
    feed_list = feeds or LIVE_CYBER_RSS_FEEDS
    articles: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(16, len(feed_list))) as pool:
        futures = [pool.submit(_fetch_single_rss, feed, per_feed) for feed in feed_list]
        for fut in futures:
            try:
                articles.extend(fut.result())
            except Exception:
                continue
    return balance_by_region(articles, limit)


def _summarize_rss_with_gemini(
    articles: list[dict[str, Any]],
    api_key: str,
    models: list[str],
    limit: int,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any] | None:
    """Rangkum & terjemahkan berita RSS aktual ke Bahasa Indonesia via Gemini (tanpa tool search)."""
    if not api_key or not articles:
        return None
    listing = "\n".join(
        f"- [{a['date']}] ({a['source']}, {REGION_LABELS.get(a.get('region', ''), 'Internasional')}) "
        f"{a['title']} — {a['summary'][:260]}"
        for a in articles[:limit]
    )
    prompt = (
        f"Berikut {len(articles[:limit])} berita keamanan siber terbaru hari ini ({today_label()}):\n"
        f"{listing}\n\n"
        "Terjemahkan dan rangkum seluruh berita di atas ke Bahasa Indonesia yang jelas dan profesional. "
        "Balas HANYA dengan JSON array valid (tanpa teks lain) dengan format:\n"
        '[{"title":"judul Bahasa Indonesia","summary":"ringkasan 2 kalimat Bahasa Indonesia",'
        '"category":"Ransomware | Kebocoran Data | Kerentanan | Malware | Phishing | Regulasi | Infrastruktur | Lainnya",'
        '"severity":"Kritis | Tinggi | Sedang | Info","date":"YYYY-MM-DD","source":"nama media",'
        '"action":"1 kalimat rekomendasi defensif singkat"}]'
    )
    sources = [
        {"title": f"{a['source']} — {a['title']}"[:180], "url": a["url"]}
        for a in articles[:limit]
        if a.get("url")
    ]
    for model_name in models:
        try:
            client = GeminiSearchClient(api_key=api_key, model=model_name, transport=transport)
            result = client.generate(
                [{"role": "user", "parts": [{"text": prompt}]}],
                temperature=0.2,
                max_output_tokens=4096,
                inline_citations=False,
                use_google_search=False,
            )
            items = normalize_news_items(_extract_json_array(result.text), limit=limit)
            if len(items) == len(articles[:limit]):
                # Urutan dipertahankan oleh model: pasang kembali URL & cakupan wilayah asli.
                for item, article in zip(items, articles[:limit], strict=True):
                    if article.get("url"):
                        item["url"] = article["url"]
                    item["region"] = article.get("region", REGION_INTERNATIONAL)
            if items:
                return {
                    "available": True,
                    "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "model": f"{client.model} · Live RSS",
                    "items": items,
                    "sources": sources,
                    "queries": ["live cybersecurity RSS feeds"],
                }
        except GeminiSearchError as exc:
            logger.warning("Ringkasan RSS via Gemini (%s) gagal: %s", model_name, exc)
    return None


def _build_rss_only_digest(articles: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    items = normalize_news_items(
        [{**a, "summary": a.get("summary", "")[:420]} for a in articles], limit=limit
    )
    sources = [
        {"title": f"{a['source']} — {a['title']}"[:180], "url": a["url"]}
        for a in articles[:limit]
        if a.get("url")
    ]
    return {
        "available": True,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": "Live Feed (Nasional + Internasional)",
        "items": items,
        "sources": sources,
        "queries": ["live cybersecurity RSS feeds"],
    }


def _candidate_models(primary_model: str) -> list[str]:
    primary = resolve_news_model(primary_model)
    ordered = [primary]
    for candidate in FALLBACK_GEMINI_MODELS:
        if candidate not in ordered:
            ordered.append(candidate)
    return ordered


def fetch_news_digest(
    api_key: str,
    model: str = DEFAULT_NEWS_MODEL,
    limit: int = MAX_NEWS_ITEMS,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    models = _candidate_models(model)
    prompt = NEWS_DIGEST_PROMPT.format(limit=limit, today=today_label())
    last_error: GeminiSearchError | None = None

    for model_name in models:
        try:
            client = GeminiSearchClient(api_key=api_key, model=model_name, transport=transport)
            result = client.generate(
                [{"role": "user", "parts": [{"text": prompt}]}],
                temperature=0.2,
                max_output_tokens=8192,
                inline_citations=False,
                use_google_search=True,
            )
            return build_news_digest(result, client.model, limit=limit)
        except GeminiSearchError as exc:
            last_error = exc
            logger.warning("Gemini Google Search (%s) gagal: %s", model_name, exc)
            if exc.status_code not in (404, 429, 500, 503):
                break

    # Fallback otomatis ke RSS keamanan siber aktual (+ ringkasan Gemini tanpa google_search bila tersedia).
    if transport is None:
        articles = fetch_live_rss_articles(limit=limit)
        if articles:
            summarized = _summarize_rss_with_gemini(articles, api_key, models, limit)
            if summarized:
                return summarized
            return _build_rss_only_digest(articles, limit)

    if last_error is not None:
        raise last_error
    raise GeminiSearchError("Gagal mengambil berita keamanan siber terkini.")


class NewsCache:
    """Cache digest berita di memori per instance (hemat kuota Gemini)."""

    def __init__(self, ttl_seconds: int = NEWS_CACHE_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, dict[str, Any]]] = {}

    @staticmethod
    def key_for(api_key: str, model: str) -> str:
        return hashlib.sha256(f"{model}:{api_key}".encode()).hexdigest()[:16]

    def get(self, cache_key: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._entries.get(cache_key)
            if entry is None:
                return None
            stamp, payload = entry
            if time.time() - stamp > self.ttl_seconds:
                self._entries.pop(cache_key, None)
                return None
            return payload

    def set(self, cache_key: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._entries[cache_key] = (time.time(), payload)
            if len(self._entries) > 32:
                oldest = min(self._entries, key=lambda k: self._entries[k][0])
                self._entries.pop(oldest, None)


NEWS_CACHE = NewsCache()


def news_digest_to_markdown(item: dict[str, str], sources: list[dict[str, str]]) -> str:
    region = REGION_LABELS.get(item.get("region", ""), "")
    lines = [
        f"# {item['title']}",
        "",
        f"**Tanggal:** {item.get('date') or '-'} · **Kategori:** {item.get('category') or '-'} · "
        f"**Tingkat:** {item.get('severity') or '-'} · **Sumber:** {item.get('source') or '-'}"
        + (f" · **Cakupan:** {region}" if region else ""),
        "",
        item["summary"],
    ]
    if item.get("action"):
        lines += ["", "## Rekomendasi Defensif", item["action"]]
    if item.get("url"):
        lines += ["", f"Tautan artikel: {item['url']}"]
    if sources:
        lines += ["", "## Referensi Pencarian Google"]
        lines += [f"- [{src['title']}]({src['url']})" for src in sources[:6]]
    return "\n".join(lines)
