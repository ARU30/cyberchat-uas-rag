from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..models import SourceDoc
from .base import BaseSource, extract_title

logger = logging.getLogger(__name__)

TREE_URL = "https://api.github.com/repos/OWASP/Top10/git/trees/master"
RAW_BASE = "https://raw.githubusercontent.com/OWASP/Top10/master"
BLOB_BASE = "https://github.com/OWASP/Top10/blob/master"

# Fallback bila API GitHub tidak dapat diakses.
FALLBACK_2021 = [
    "A01_2021-Broken_Access_Control.md",
    "A02_2021-Cryptographic_Failures.md",
    "A03_2021-Injection.md",
    "A04_2021-Insecure_Design.md",
    "A05_2021-Security_Misconfiguration.md",
    "A06_2021-Vulnerable_and_Outdated_Components.md",
    "A07_2021-Identification_and_Authentication_Failures.md",
    "A08_2021-Software_and_Data_Integrity_Failures.md",
    "A09_2021-Security_Logging_and_Monitoring_Failures.md",
    "A10_2021-Server-Side_Request_Forgery_(SSRF).md",
]
PATH_RE = re.compile(r"^(\d{4})/docs/en/A(\d{2})_(\d{4})-(.+)\.md$")


def _get_with_retry(client, url: str, attempts: int = 3) -> str:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = client.get(url)
            response.raise_for_status()
            return response.text.strip()
        except Exception as exc:
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"Gagal mengunduh {url}: {last_error}")


class OwaspTop10(BaseSource):
    """OWASP Top 10: versi terbaru yang tersedia di repo resmi OWASP/Top10."""

    name = "owasp-top10"

    def __init__(self, github_token: str = "") -> None:
        self.github_token = github_token

    def _discover(self, client) -> list[str]:
        try:
            response = client.get(TREE_URL, params={"recursive": "1"})
            response.raise_for_status()
            tree = response.json().get("tree", [])
        except Exception as exc:
            logger.warning("Gagal membaca tree OWASP/Top10, memakai fallback 2021: %s", exc)
            return [f"2021/docs/en/{name}" for name in FALLBACK_2021]

        candidates: dict[int, dict[str, str]] = {}
        for item in tree:
            path = item.get("path", "")
            match = PATH_RE.match(path)
            if not match:
                continue
            year = int(match.group(1))
            code = match.group(2)
            if code == "00":
                continue
            candidates.setdefault(year, {})[code] = path

        if not candidates:
            return [f"2021/docs/en/{name}" for name in FALLBACK_2021]

        # Pilih tahun terbesar yang punya setidaknya 8 kategori.
        complete_years = [year for year, paths in candidates.items() if len(paths) >= 8]
        if not complete_years:
            return [f"2021/docs/en/{name}" for name in FALLBACK_2021]
        year = max(complete_years)
        paths = [candidates[year][code] for code in sorted(candidates[year]) if code != "11"]
        logger.info("OWASP Top 10: memakai edisi %s (%s dokumen)", year, len(paths))
        return paths

    def fetch(self) -> list[SourceDoc]:
        with self._client(self.github_token) as client:
            paths = self._discover(client)
            docs: list[SourceDoc] = []

            def download(path: str, client) -> SourceDoc | None:
                content = _get_with_retry(client, f"{RAW_BASE}/{path}")
                if len(content) < 800:
                    return None
                fallback = path.rsplit("/", 1)[-1][: -len(".md")].replace("_", " ")
                title = extract_title(content, fallback)
                stem = path.rsplit("/", 1)[-1][: -len(".md")]
                return SourceDoc(
                    doc_id=f"owasp-top10/{stem}",
                    source=self.name,
                    title=title,
                    url=f"{BLOB_BASE}/{path}",
                    content=content,
                )

            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(download, path, client) for path in paths]
                for future in as_completed(futures):
                    try:
                        doc = future.result()
                    except Exception as exc:
                        logger.warning("Gagal mengunduh halaman Top 10: %s", exc)
                        continue
                    if doc:
                        docs.append(doc)

        if len(docs) != len(paths):
            raise RuntimeError(
                f"Hanya {len(docs)} dari {len(paths)} halaman Top 10 yang berhasil diunduh"
            )

        docs.sort(key=lambda doc: doc.doc_id)
        return docs
