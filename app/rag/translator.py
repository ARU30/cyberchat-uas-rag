from __future__ import annotations

import logging
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

logger = logging.getLogger(__name__)


def _model_is_cached(model_name: str) -> bool:
    """Cek snapshot lokal agar pemuatan tidak menunggu jaringan bila sudah ada."""
    cache_root = os.getenv("HF_HUB_CACHE", "").strip()
    if not cache_root:
        hf_home = os.getenv("HF_HOME", "").strip()
        cache_root = (
            str(Path(hf_home) / "hub")
            if hf_home
            else str(Path.home() / ".cache" / "huggingface" / "hub")
        )
    repo_dir = Path(cache_root) / f"models--{model_name.replace('/', '--')}"
    snapshots = repo_dir / "snapshots"
    if not snapshots.is_dir():
        return False
    for snapshot in snapshots.iterdir():
        if not (snapshot / "config.json").exists():
            continue
        if any(snapshot.glob("*.safetensors")) or any(snapshot.glob("*.bin")):
            return True
    return False


# Blok kode, inline code, tautan Markdown, dan URL tidak boleh ikut diterjemahkan.
_PRESERVE_RE = re.compile(
    r"```[\s\S]*?```"
    r"|~~~[\s\S]*?~~~"
    r"|```[\s\S]*$"
    r"|~~~[\s\S]*$"
    r"|!?\[[^\]\n]*\]\((?:[^()\n]|\([^()\n]*\))*\)"
    r"|`[^`\n]+`"
    r"|https?://[^\s<>)\]]+"
)
_PLACEHOLDER_RE = re.compile(r"ZPH\s*(\d+)\s*Z", re.IGNORECASE)
_WORD_RE = re.compile(r"[A-Za-z]+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

_EN_STOPWORDS = {
    "the",
    "and",
    "to",
    "of",
    "is",
    "are",
    "for",
    "with",
    "that",
    "this",
    "from",
    "by",
    "as",
    "be",
    "or",
    "an",
    "in",
    "on",
    "it",
    "you",
    "your",
}
_ID_STOPWORDS = {
    "dan",
    "yang",
    "untuk",
    "dengan",
    "adalah",
    "tidak",
    "dari",
    "ini",
    "itu",
    "pada",
    "atau",
    "juga",
    "akan",
    "bisa",
    "dalam",
    "ke",
    "di",
}


def looks_english(text: str) -> bool:
    """Heuristik ringan: jangan terjemahkan teks yang sudah berbahasa Indonesia."""
    words = _WORD_RE.findall(_PLACEHOLDER_RE.sub(" ", text).lower())
    if len(words) < 5:
        return False
    english = sum(1 for word in words if word in _EN_STOPWORDS)
    indonesian = sum(1 for word in words if word in _ID_STOPWORDS)
    if english == 0 and indonesian == 0:
        return True
    return english > indonesian


def mask_preserved(text: str) -> tuple[str, list[str]]:
    """Ganti kode/tautan dengan placeholder agar konteks kalimat tetap utuh."""
    preserved: list[str] = []
    pieces: list[str] = []
    position = 0
    for match in _PRESERVE_RE.finditer(text):
        pieces.append(text[position : match.start()])
        pieces.append(f"ZPH{len(preserved)}Z")
        preserved.append(match.group(0))
        position = match.end()
    pieces.append(text[position:])
    return "".join(pieces), preserved


def restore_preserved(text: str, preserved: list[str]) -> str:
    """Kembalikan kode/tautan asli ke hasil terjemahan."""

    def substitute(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if 0 <= index < len(preserved):
            return preserved[index]
        return match.group(0)

    return _PLACEHOLDER_RE.sub(substitute, text)


def split_preserved(text: str) -> list[tuple[bool, str]]:
    """Pecah teks menjadi (boleh_diterjemahkan, teks) sambil menjaga kode/URL."""
    parts: list[tuple[bool, str]] = []
    position = 0
    for match in _PRESERVE_RE.finditer(text):
        if match.start() > position:
            parts.append((True, text[position : match.start()]))
        parts.append((False, match.group(0)))
        position = match.end()
    if position < len(text):
        parts.append((True, text[position:]))
    return parts


def _split_long(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(text):
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > max_chars:
            pieces.append(current)
            current = sentence.strip()
        else:
            current = candidate
    if current:
        pieces.append(current)

    result: list[str] = []
    for piece in pieces:
        while len(piece) > max_chars:
            cut = piece.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            result.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            result.append(piece)
    return result


class Translator:
    """Terjemahan Inggris → Indonesia lokal dengan MarianMT, dimuat malas."""

    def __init__(
        self,
        model_name: str = "Helsinki-NLP/opus-mt-en-id",
        device: str = "cpu",
        max_chars: int = 420,
        batch_size: int = 8,
    ) -> None:
        self.model_name = model_name
        self.device = device if device and device != "auto" else "cpu"
        self.max_chars = max(120, max_chars)
        self.batch_size = max(1, batch_size)
        self._model = None
        self._tokenizer = None
        self._load_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._cache: OrderedDict[str, str] = OrderedDict()
        self._cache_limit = 4096

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self):
        if self._model is not None:
            return self._model, self._tokenizer
        with self._load_lock:
            if self._model is None:
                cached = _model_is_cached(self.model_name)
                previous_offline = os.environ.get("HF_HUB_OFFLINE")
                if cached:
                    # Semua file ada di cache: jangan biarkan transformers mengecek Hub.
                    os.environ["HF_HUB_OFFLINE"] = "1"
                try:
                    from transformers import MarianMTModel, MarianTokenizer

                    logger.info("Memuat model terjemahan %s", self.model_name)

                    def load(local_only: bool):
                        kwargs = {"local_files_only": True} if local_only else {}
                        tokenizer = MarianTokenizer.from_pretrained(self.model_name, **kwargs)
                        model = MarianMTModel.from_pretrained(self.model_name, **kwargs)
                        return tokenizer, model

                    try:
                        tokenizer, model = load(cached)
                    except Exception:
                        if not cached:
                            raise
                        logger.warning(
                            "Snapshot cache %s tidak lengkap; mencoba unduh ulang",
                            self.model_name,
                        )
                        os.environ.pop("HF_HUB_OFFLINE", None)
                        tokenizer, model = load(False)
                finally:
                    if cached:
                        if previous_offline is None:
                            os.environ.pop("HF_HUB_OFFLINE", None)
                        else:
                            os.environ["HF_HUB_OFFLINE"] = previous_offline

                model.to(self.device)
                model.eval()
                self._tokenizer = tokenizer
                self._model = model
                logger.info("Model terjemahan siap (%s)", self.device)
        return self._model, self._tokenizer

    def _cached(self, key: str) -> str | None:
        with self._cache_lock:
            value = self._cache.get(key)
            if value is not None:
                self._cache.move_to_end(key)
            return value

    def _store(self, key: str, value: str) -> None:
        with self._cache_lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_limit:
                self._cache.popitem(last=False)

    def _translate_batch(self, texts: list[str]) -> list[str]:
        model, tokenizer = self._ensure_model()
        import torch

        outputs: list[str] = []
        with self._run_lock, torch.inference_mode():
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                encoded = tokenizer(
                    batch,
                    return_tensors="pt",
                    padding=True,
                    truncation=True,
                    max_length=512,
                )
                encoded = {key: value.to(self.device) for key, value in encoded.items()}
                generated = model.generate(
                    **encoded,
                    max_length=512,
                    num_beams=1,
                    do_sample=False,
                )
                outputs.extend(tokenizer.batch_decode(generated, skip_special_tokens=True))
        return [output.strip() for output in outputs]

    def translate_texts(self, texts: list[str]) -> list[str]:
        """Terjemahkan daftar teks; kode, tautan, dan URL dipertahankan."""
        if not texts:
            return []

        prepared = [mask_preserved(text) for text in texts]
        pending: list[str] = []
        for masked, _ in prepared:
            for chunk in _split_long(masked.strip(), self.max_chars):
                key = chunk.strip()
                if key and looks_english(key) and self._cached(key) is None:
                    pending.append(key)

        unique = list(dict.fromkeys(pending))
        if unique:
            try:
                results = self._translate_batch(unique)
            except Exception:
                logger.exception("Terjemahan lokal gagal; memakai teks asli")
                return texts
            for key, value in zip(unique, results, strict=True):
                if not value:
                    continue
                expected = {int(match.group(1)) for match in _PLACEHOLDER_RE.finditer(key)}
                found = {int(match.group(1)) for match in _PLACEHOLDER_RE.finditer(value)}
                if expected <= found:
                    self._store(key, value)
                else:
                    logger.warning("Placeholder hilang pada terjemahan; memakai teks asli")
                    self._store(key, key)

        result: list[str] = []
        for masked, preserved in prepared:
            core = masked.strip()
            if not core:
                result.append(masked.strip())
                continue
            leading = masked[: len(masked) - len(masked.lstrip())]
            trailing = masked[len(masked.rstrip()) :]
            chunks = _split_long(core, self.max_chars)
            rendered = [self._cached(chunk) or chunk for chunk in chunks]
            translated = leading + " ".join(rendered) + trailing
            result.append(restore_preserved(translated, preserved).strip())
        return result


_default_translator: Translator | None = None
_default_lock = threading.Lock()


def get_translator(model_name: str, device: str = "cpu", max_chars: int = 420) -> Translator:
    global _default_translator
    with _default_lock:
        if _default_translator is None:
            _default_translator = Translator(
                model_name=model_name,
                device=device,
                max_chars=max_chars,
            )
        return _default_translator
