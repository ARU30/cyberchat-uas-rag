from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import get_settings
from .factory import build_embedder, build_store, close_resource
from .sync import SyncManager


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="cyberchat",
        description="Kelola basis pengetahuan chatbot CyberGuard.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    sync_parser = subparsers.add_parser(
        "sync", help="Sinkronkan feed berita keamanan siber nasional & internasional sekarang"
    )
    sync_parser.add_argument(
        "--source",
        action="append",
        dest="sources",
        help="Sumber tertentu (boleh diulang), contoh: --source cyber-news",
    )
    sync_parser.add_argument(
        "--force",
        action="store_true",
        help="Reindex semua dokumen, walaupun isinya belum berubah",
    )
    subparsers.add_parser("stats", help="Tampilkan statistik basis pengetahuan")

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")

    settings = get_settings()
    store = build_store(settings)

    try:
        if args.command == "stats":
            print(json.dumps(store.stats(), indent=2, ensure_ascii=False))
            return

        embedder = build_embedder(settings)
        try:
            manager = SyncManager(settings, store, embedder)
            result = manager.run(sources=args.sources, force=args.force)
        finally:
            close_resource(embedder)

        print(json.dumps(result, indent=2, ensure_ascii=False))
        if result.get("phase") == "error":
            sys.exit(1)
    except Exception as exc:
        print(f"Gagal: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        close_resource(store)


if __name__ == "__main__":
    main()
