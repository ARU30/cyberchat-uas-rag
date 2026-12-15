from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx

from ..models import SourceDoc
from .base import BaseSource, extract_title, humanize

logger = logging.getLogger(__name__)

CONTENTS_URL = "https://api.github.com/repos/OWASP/CheatSheetSeries/contents/cheatsheets"
RAW_BASE = "https://raw.githubusercontent.com/OWASP/CheatSheetSeries/master/cheatsheets"
SITE_BASE = "https://cheatsheetseries.owasp.org/cheatsheets"
SKIP = {"index.md", "readme.md", "template.md", "_template.md"}


def _get_with_retry(client: httpx.Client, url: str, attempts: int = 3) -> httpx.Response:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = client.get(url)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"Gagal mengunduh {url}: {last_error}")


class OwaspCheatSheets(BaseSource):
    """OWASP Cheat Sheet Series: ~140+ panduan mitigasi, diambil langsung dari GitHub."""

    name = "owasp-cheatsheets"

    def __init__(self, github_token: str = "") -> None:
        self.github_token = github_token

    def fetch(self) -> list[SourceDoc]:
        with self._client(self.github_token) as client:
            response = client.get(CONTENTS_URL, params={"ref": "master"})
            response.raise_for_status()
            listing = response.json()

        if not isinstance(listing, list):
            raise RuntimeError(f"Respons GitHub tidak valid: {str(listing)[:200]}")

        files: list[dict] = []
        for item in listing:
            name = item.get("name", "")
            if item.get("type") != "file" or not name.endswith(".md"):
                continue
            if name.startswith("_") or name.lower() in SKIP:
                continue
            files.append(item)

        if not files:
            raise RuntimeError("Daftar cheat sheet kosong")

        docs: list[SourceDoc] = []
        failures = 0

        def download(item: dict, client: httpx.Client) -> SourceDoc | None:
            name = item["name"]
            stem = name[:-3]
            url = item.get("download_url") or f"{RAW_BASE}/{name}"
            response = _get_with_retry(client, url)
            content = response.text.strip()
            if len(content) < 100:
                return None
            title = extract_title(content, humanize(stem))
            return SourceDoc(
                doc_id=f"owasp-cs/{stem}",
                source=self.name,
                title=title,
                url=f"{SITE_BASE}/{stem}.html",
                content=content,
            )

        with self._client(self.github_token) as client:
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {pool.submit(download, item, client): item for item in files}
                for future in as_completed(futures):
                    item = futures[future]
                    try:
                        doc = future.result()
                    except Exception as exc:  # satu file gagal tidak menggagalkan semua
                        failures += 1
                        logger.warning("Gagal mengunduh %s: %s", item.get("name"), exc)
                        continue
                    if doc:
                        docs.append(doc)

        if len(docs) < 20:
            raise RuntimeError(
                f"Hanya {len(docs)} cheat sheet yang berhasil diunduh ({failures} gagal)"
            )
        if failures:
            # Jangan menghapus data lama hanya karena sebagian unduhan gagal.
            raise RuntimeError(
                f"{failures} cheat sheet gagal diunduh; sinkronisasi dibatalkan agar data lama aman"
            )

        docs.sort(key=lambda doc: doc.title.lower())
        logger.info("OWASP Cheat Sheets: %s dokumen (%s gagal)", len(docs), failures)
        return docs
