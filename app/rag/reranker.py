"""Re-ranker hibrida & Reinforcement Learning (Contextual Bandit) untuk optimasi RAG.

Menggabungkan sinyal:
1. rrf     : Reciprocal Rank Fusion dari Hybrid Search (BM25 + Dense Vector)
2. dense   : Skor kemiripan kosinus terkalibrasi dari Transformer Encoder
3. lexical : Cakupan token non-numerik hasil prapemrosesan NLP
4. heading : Kecocokan kueri dengan judul & hierarki heading dokumen
5. entity  : Kecocokan entitas teknis domain keamanan siber (OWASP, CVE, istilah teknis ID/EN)

Bobot fitur diperbarui secara adaptif melalui umpan balik pengguna / episode evaluasi
menggunakan pembaruan gradien kebijakan (REINFORCE / reward-weighted policy update).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from ..models import SearchHit
from .preprocessing import tokenize

logger = logging.getLogger(__name__)

_CVE_RE = re.compile(r"\bcve-\d{4}-\d{4,7}\b", re.I)
_OWASP_CODE_RE = re.compile(r"\ba(?:0?[1-9]|10)(?::20\d{2})?\b", re.I)

# Entitas / kosakata domain keamanan siber dwibahasa (ID + EN) untuk boosting & OOD guard
CYBER_DOMAIN_TERMS: frozenset[str] = frozenset(
    {
        "owasp",
        "sql",
        "sqli",
        "injection",
        "injeksi",
        "xss",
        "csrf",
        "ssrf",
        "idor",
        "cors",
        "csp",
        "jwt",
        "oauth",
        "oidc",
        "saml",
        "mfa",
        "2fa",
        "totp",
        "rbac",
        "abac",
        "tls",
        "ssl",
        "https",
        "hsts",
        "dns",
        "dnssec",
        "waf",
        "siem",
        "soc",
        "edr",
        "xdr",
        "iam",
        "pam",
        "kms",
        "cve",
        "cvss",
        "cwe",
        "mitre",
        "att&ck",
        "nist",
        "iso",
        "bssn",
        "cisa",
        "kev",
        "cert",
        "csirt",
        "pdp",
        "dpo",
        "dpia",
        "spbe",
        "drc",
        "qris",
        "fintech",
        "apk",
        "otp",
        "sideloading",
        "fido2",
        "passkey",
        "biometrik",
        "imds",
        "imdsv1",
        "imdsv2",
        "clickfix",
        "lumma",
        "infostealer",
        "deepfake",
        "bec",
        "dmarc",
        "dkim",
        "spf",
        "bola",
        "apt",
        "lotl",
        "iot",
        "scada",
        "defacement",
        "honeynet",
        "lockdown",
        "ransomware",
        "extortion",
        "malware",
        "phishing",
        "spyware",
        "trojan",
        "botnet",
        "ddos",
        "dos",
        "zero-day",
        "zeroday",
        "exploit",
        "eksploitasi",
        "eksploit",
        "payload",
        "webshell",
        "backdoor",
        "rootkit",
        "keylogger",
        "bruteforce",
        "credential",
        "kredensial",
        "password",
        "sandi",
        "bcrypt",
        "argon2",
        "scrypt",
        "pbkdf2",
        "hashing",
        "hash",
        "salt",
        "pepper",
        "enkripsi",
        "encryption",
        "cryptography",
        "kriptografi",
        "aes",
        "rsa",
        "ecdsa",
        "sha",
        "cookie",
        "httponly",
        "samesite",
        "session",
        "sesi",
        "token",
        "authentication",
        "autentikasi",
        "otentikasi",
        "authorization",
        "otorisasi",
        "access",
        "akses",
        "privilege",
        "escalation",
        "misconfiguration",
        "konfigurasi",
        "deserialization",
        "deserialisasi",
        "upload",
        "traversal",
        "lfi",
        "rfi",
        "rce",
        "xxe",
        "ldap",
        "nosql",
        "graphql",
        "rest",
        "api",
        "webhook",
        "docker",
        "kubernetes",
        "container",
        "cloud",
        "devsecops",
        "ci/cd",
        "sbom",
        "supply",
        "dependency",
        "patch",
        "patching",
        "logging",
        "monitoring",
        "audit",
        "forensik",
        "forensic",
        "incident",
        "insiden",
        "breach",
        "kebocoran",
        "peretasan",
        "hacker",
        "peretas",
        "kerentanan",
        "vulnerability",
        "vulnerabilities",
        "celah",
        "ancaman",
        "threat",
        "serangan",
        "attack",
        "mitigasi",
        "mitigation",
        "pertahanan",
        "keamanan",
        "siber",
        "cyber",
        "cybersecurity",
        "security",
        "firewall",
        "proxy",
        "vpn",
        "zero-trust",
        "parameterized",
        "prepared",
        "sanitasi",
        "sanitization",
        "encoding",
        "escaping",
        "validasi",
        "validation",
        "input",
        "output",
        "secrets",
        "rahasia",
        "sertifikat",
        "certificate",
        "backup",
        "recovery",
        "pemulihan",
        "klikjacking",
        "clickjacking",
        "header",
        "headers",
        "llm",
        "prompt",
        "agent",
        "ai",
    }
)

# Kata umum/geografis/waktu yang tidak cukup membuktikan keterkaitan domain keamanan siber
GENERIC_NON_DOMAIN_TERMS: frozenset[str] = frozenset(
    {
        "indonesia",
        "nasional",
        "internasional",
        "global",
        "dunia",
        "jakarta",
        "hari",
        "minggu",
        "bulan",
        "tahun",
        "sekarang",
        "terbaru",
        "terkini",
        "berita",
        "informasi",
        "laporan",
        "jurnal",
        "artikel",
        "penelitian",
        "analisis",
        "analisa",
        "contoh",
        "daftar",
        "rekomendasi",
        "strategi",
        "panduan",
        "tips",
        "langkah",
        "sistem",
        "data",
        "aplikasi",
        "layanan",
        "pengguna",
        "user",
        "server",
        "perusahaan",
        "organisasi",
        "pemerintah",
        "negara",
        "kota",
        "menu",
        "harga",
        "jadwal",
        "cuaca",
        "resep",
        "makanan",
        "masakan",
        "minuman",
        "presiden",
        "olahraga",
        "film",
        "musik",
        "artis",
        "saham",
        "emas",
    }
)

DEFAULT_WEIGHTS: dict[str, float] = {
    "rrf": 0.20,
    "dense": 0.25,
    "lexical": 0.25,
    "heading": 0.15,
    "entity": 0.15,
}


@dataclass(slots=True)
class RerankSignals:
    rrf: float
    dense: float
    lexical: float
    heading: float
    entity: float

    def as_dict(self) -> dict[str, float]:
        return {
            "rrf": round(self.rrf, 4),
            "dense": round(self.dense, 4),
            "lexical": round(self.lexical, 4),
            "heading": round(self.heading, 4),
            "entity": round(self.entity, 4),
        }


def _non_numeric_tokens(text: str) -> set[str]:
    return {tok for tok in tokenize(text, remove_stopwords=True) if not tok.isdigit()}


def _calibrate_dense(raw_cosine: float | None) -> float:
    """Kalibrasi cosine similarity multilingual-e5-small (~0.72 baseline -> 0.0, ~0.90 -> 1.0)."""
    if raw_cosine is None:
        return 0.0
    if raw_cosine <= 0.0:
        return 0.0
    if raw_cosine < 0.72:
        # Untuk embedder non-e5 atau vektor buatan (unit test) dengan rentang 0..1
        return max(0.0, min(1.0, raw_cosine))
    return max(0.0, min(1.0, (raw_cosine - 0.72) / 0.18))


def extract_rerank_features(
    query: str,
    hit: SearchHit,
    *,
    raw_rrf: float = 0.0,
    max_rrf: float = 0.033,
    dense_cosine: float | None = None,
) -> RerankSignals:
    """Ekstrak 5 fitur relevansi ternormalisasi [0, 1] untuk satu pasangan (query, chunk)."""
    q_tokens = _non_numeric_tokens(query)
    doc_text = f"{hit.title} {hit.heading or ''} {hit.text}"
    heading_text = f"{hit.title} {hit.heading or ''}"

    d_tokens = _non_numeric_tokens(doc_text)
    h_tokens = _non_numeric_tokens(heading_text)

    lexical = (len(q_tokens & d_tokens) / len(q_tokens)) if q_tokens else 0.0
    heading = (len(q_tokens & h_tokens) / len(q_tokens)) if q_tokens else 0.0

    # Normalisasi RRF (maksimum teoretis RRF dua daftar = 2 / 61 ≈ 0.0328)
    denom = max(max_rrf, 1e-6)
    rrf_norm = max(0.0, min(1.0, raw_rrf / denom)) if raw_rrf > 0 else 0.0

    dense_norm = _calibrate_dense(dense_cosine)

    # Sinyal entitas domain (kode OWASP, CVE, istilah teknis keamanan siber)
    q_codes = {c.lower().replace("a0", "a").split(":")[0] for c in _OWASP_CODE_RE.findall(query)}
    d_codes = {c.lower().replace("a0", "a").split(":")[0] for c in _OWASP_CODE_RE.findall(doc_text)}
    q_cves = {c.lower() for c in _CVE_RE.findall(query)}
    d_cves = {c.lower() for c in _CVE_RE.findall(doc_text)}

    q_domain = q_tokens & CYBER_DOMAIN_TERMS
    d_domain = d_tokens & CYBER_DOMAIN_TERMS

    entity = 0.0
    if q_codes and (q_codes & d_codes):
        entity = 1.0
    elif q_cves and (q_cves & d_cves):
        entity = 1.0
    elif q_domain:
        overlap_domain = len(q_domain & d_domain)
        if overlap_domain > 0:
            entity = min(1.0, 0.5 + 0.5 * (overlap_domain / len(q_domain)))
        else:
            # Kueri memakai istilah keamanan siber Bahasa Indonesia/Inggris meskipun chunk memakai sinonim
            entity = 0.35 if dense_norm >= 0.45 else 0.15

    return RerankSignals(
        rrf=rrf_norm,
        dense=dense_norm,
        lexical=lexical,
        heading=heading,
        entity=entity,
    )


def has_cyber_domain_signal(query: str) -> bool:
    """Cek apakah kueri mengandung minimal satu istilah/kode domain keamanan siber."""
    if _CVE_RE.search(query) or _OWASP_CODE_RE.search(query):
        return True
    tokens = _non_numeric_tokens(query)
    return bool(tokens & CYBER_DOMAIN_TERMS)


class RLAdaptiveReranker:
    """Re-ranker berbasis bobot fitur yang dioptimasi via Reinforcement Learning (REINFORCE).

    Setiap umpan balik (reward = +1 untuk relevan / membantu, -1 untuk tidak relevan)
    memperbarui bobot fitur terhadap baseline rata-rata fitur sehingga sinyal yang paling
    berkontribusi pada akurasi retrieval mendapat bobot lebih tinggi.
    """

    def __init__(
        self,
        state_path: str | Path | None = None,
        initial_weights: dict[str, float] | None = None,
        learning_rate: float = 0.12,
    ) -> None:
        self.state_path = Path(state_path) if state_path else None
        self.learning_rate = learning_rate
        self._lock = threading.Lock()
        self.weights: dict[str, float] = dict(initial_weights or DEFAULT_WEIGHTS)
        self.total_feedback: int = 0
        self.positive_feedback: int = 0
        self.episodes: list[dict] = []
        self._normalize_weights()
        if self.state_path and self.state_path.exists():
            self._load_state()

    def _normalize_weights(self) -> None:
        keys = list(DEFAULT_WEIGHTS.keys())
        for k in keys:
            self.weights[k] = max(0.05, min(0.55, float(self.weights.get(k, DEFAULT_WEIGHTS[k]))))
        total = sum(self.weights[k] for k in keys)
        for k in keys:
            self.weights[k] = round(self.weights[k] / total, 4)

    def _load_state(self) -> None:
        if not self.state_path:
            return
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(payload.get("weights"), dict):
                self.weights.update(payload["weights"])
                self._normalize_weights()
            self.total_feedback = int(payload.get("total_feedback", 0))
            self.positive_feedback = int(payload.get("positive_feedback", 0))
            if isinstance(payload.get("episodes"), list):
                self.episodes = payload["episodes"][-50:]
        except Exception:
            logger.warning("Gagal memuat state RL reranker dari %s; memakai bobot default", self.state_path)

    def _save_state(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "weights": self.weights,
                "total_feedback": self.total_feedback,
                "positive_feedback": self.positive_feedback,
                "positive_rate": round(self.positive_rate, 4),
                "episodes": self.episodes[-50:],
            }
            self.state_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            logger.warning("Gagal menyimpan state RL reranker ke %s", self.state_path)

    @property
    def positive_rate(self) -> float:
        return (self.positive_feedback / self.total_feedback) if self.total_feedback > 0 else 0.0

    def score_signals(self, signals: RerankSignals) -> float:
        w = self.weights
        return (
            w["rrf"] * signals.rrf
            + w["dense"] * signals.dense
            + w["lexical"] * signals.lexical
            + w["heading"] * signals.heading
            + w["entity"] * signals.entity
        )

    def rerank(
        self,
        query: str,
        hits: list[SearchHit],
        vector_scores: dict[str, float] | None = None,
    ) -> tuple[list[SearchHit], float, RerankSignals | None]:
        """Urutkan ulang kandidat chunk dan kembalikan (hits, top_confidence, top_signals)."""
        if not hits:
            return [], 0.0, None

        vector_scores = vector_scores or {}
        max_rrf = max((hit.score for hit in hits), default=0.033) or 0.033

        scored: list[tuple[float, int, SearchHit, RerankSignals]] = []
        with self._lock:
            for idx, hit in enumerate(hits):
                signals = extract_rerank_features(
                    query,
                    hit,
                    raw_rrf=hit.score,
                    max_rrf=max_rrf,
                    dense_cosine=vector_scores.get(hit.chunk_id),
                )
                combined = self.score_signals(signals)
                scored.append((combined, idx, hit, signals))

        scored.sort(key=lambda item: (-item[0], item[1]))
        reranked: list[SearchHit] = []
        for combined, _idx, hit, _signals in scored:
            hit.score = round(combined, 4)
            reranked.append(hit)

        top_score = scored[0][0]
        top_signals = scored[0][3]
        return reranked, round(top_score, 4), top_signals

    def is_in_domain(
        self,
        query: str,
        hits: list[SearchHit],
        vector_scores: dict[str, float] | None = None,
        *,
        vector_threshold: float = 0.785,
        combined_threshold: float = 0.28,
    ) -> tuple[bool, float, dict[str, float]]:
        """Tentukan apakah kueri masih berada dalam domain basis pengetahuan (OOD Guard).

        Menggunakan sinyal grounding murni (tanpa inflasi RRF pasca-reranking) dan
        menyaring kata umum/geografis agar pertanyaan seperti 'menu masakan hari ini?'
        atau 'siapa presiden indonesia sekarang?' ditolak secara akurat.
        """
        if not hits:
            return False, 0.0, {}

        # Jika ada lampiran dokumen pengguna pada sesi, selalu izinkan grounded pada lampiran
        if any(hit.source == "session-upload" for hit in hits):
            return True, 1.0, {"session_upload": 1.0}

        vector_scores = vector_scores or {}
        top_hit = hits[0]
        top_vec = vector_scores.get(top_hit.chunk_id)
        # Jangan gunakan top_hit.score sebagai raw_rrf karena rerank() sudah menimpanya.
        signals = extract_rerank_features(
            query,
            top_hit,
            raw_rrf=0.0,
            max_rrf=0.033,
            dense_cosine=top_vec,
        )

        # Hitung kecocokan token spesifik (bukan angka & bukan kata umum/geografis)
        q_specific = _non_numeric_tokens(query) - GENERIC_NON_DOMAIN_TERMS
        doc_tokens = _non_numeric_tokens(f"{top_hit.title} {top_hit.heading or ''} {top_hit.text}")
        heading_tokens = _non_numeric_tokens(f"{top_hit.title} {top_hit.heading or ''}")
        matched_specific = q_specific & doc_tokens
        matched_heading_specific = q_specific & heading_tokens
        specific_lexical = (len(matched_specific) / len(q_specific)) if q_specific else 0.0
        specific_heading = (len(matched_heading_specific) / len(q_specific)) if q_specific else 0.0

        # Skor grounding murni (0.0 - 1.0) tanpa inflasi RRF
        grounding_score = round(
            0.35 * signals.dense
            + 0.30 * specific_lexical
            + 0.15 * specific_heading
            + 0.20 * signals.entity,
            4,
        )
        sig_out = {
            **signals.as_dict(),
            "specific_lexical": round(specific_lexical, 4),
            "specific_heading": round(specific_heading, 4),
            "matched_specific": float(len(matched_specific)),
        }

        domain_hit = has_cyber_domain_signal(query)

        # Kasus 1: Kueri mengandung istilah/kode domain keamanan siber (OWASP, CVE, ransomware, dll.)
        if domain_hit and (
            len(matched_specific) >= 1
            or signals.lexical >= 0.08
            or signals.heading >= 0.10
            or (top_vec is not None and top_vec >= vector_threshold)
            or grounding_score >= combined_threshold
        ):
            return True, grounding_score, sig_out

        # Kasus 2: Tanpa kata kunci domain eksplisit, wajib cocok >= 2 istilah spesifik non-umum
        # dan memiliki kesamaan semantik tinggi agar pertanyaan umum/OOD tidak lolos.
        strong_grounding = (
            len(matched_specific) >= 2
            and specific_lexical >= 0.45
            and specific_heading >= 0.25
            and (top_vec is None or top_vec >= max(vector_threshold, 0.82))
        )
        if strong_grounding and grounding_score >= (combined_threshold + 0.15):
            return True, grounding_score, sig_out

        return False, grounding_score, sig_out

    def update_from_feedback(
        self,
        *,
        query: str,
        helpful: bool,
        signals: RerankSignals | dict[str, float] | None = None,
        comment: str = "",
    ) -> dict:
        """Perbarui bobot re-ranker menggunakan reward feedback (+1.0 / -1.0)."""
        reward = 1.0 if helpful else -1.0
        feat = (
            signals.as_dict()
            if isinstance(signals, RerankSignals)
            else dict(signals or {k: 0.5 for k in DEFAULT_WEIGHTS})
        )
        mean_feat = sum(feat.get(k, 0.0) for k in DEFAULT_WEIGHTS) / len(DEFAULT_WEIGHTS)

        with self._lock:
            for key in DEFAULT_WEIGHTS:
                advantage = feat.get(key, 0.0) - mean_feat
                # Policy gradient / REINFORCE step: perkuat fitur di atas rata-rata saat reward positif
                self.weights[key] = self.weights[key] + self.learning_rate * reward * advantage
            self._normalize_weights()
            self.total_feedback += 1
            if helpful:
                self.positive_feedback += 1
            self.episodes.append(
                {
                    "query": query[:160],
                    "reward": reward,
                    "features": feat,
                    "weights_after": dict(self.weights),
                    "comment": comment[:200],
                }
            )
            self._save_state()
            return {
                "reward": reward,
                "weights": dict(self.weights),
                "total_feedback": self.total_feedback,
                "positive_rate": round(self.positive_rate, 4),
            }

    def status(self) -> dict:
        with self._lock:
            return {
                "weights": dict(self.weights),
                "total_feedback": self.total_feedback,
                "positive_feedback": self.positive_feedback,
                "positive_rate": round(self.positive_rate, 4),
            }
