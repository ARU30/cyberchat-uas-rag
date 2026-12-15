"""Entrypoint utama aplikasi UAS CyberGuard RAG (Web Dashboard & Terminal Demo).

Penggunaan:
    1. Menjalankan Web Dashboard (FastAPI + Frontend):
       python app.py
       # atau: uvicorn app:app --reload

    2. Menjalankan Demo Percakapan Interaktif di Terminal (CLI):
       python app.py --cli
"""

from __future__ import annotations

import argparse
import sys

from app.main import app  # noqa: F401 — diekspor untuk `uvicorn app:app`


def run_terminal_demo() -> None:
    """Demo percakapan interaktif di terminal dengan sitasi sumber & OOD guard."""
    from app.models import ChatMessage
    from rag_pipeline import UASRagPipeline

    print("=" * 72)
    print("  CyberGuard ID — Demo Terminal Chatbot RAG Keamanan Siber (UAS S2)")
    print("  Mode: Strict Grounded RAG + Hybrid Search + RL Re-ranking")
    print("  Ketik 'keluar' atau 'exit' untuk berhenti.")
    print("=" * 72)

    rag = UASRagPipeline(use_translator=False)
    history: list[ChatMessage] = []

    while True:
        try:
            user_input = input("\nAnda > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nSampai jumpa!")
            break
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "keluar"}:
            print("Sesi selesai.")
            break

        prep = rag.inspect_preprocessing(user_input)
        print(f"[Preprocessing] tokens={prep['filtered_tokens'][:10]}")

        res = rag.ask(user_input, history=history, strict_grounding=True, use_reranker=True)
        print(
            f"\nCyberGuard [{res.mode} | grounded={res.grounded} | "
            f"conf={res.confidence} | {res.latency_ms} ms]:\n{res.answer}"
        )
        if res.citations:
            print("\n--- Sumber Referensi (Retrieved Chunks) ---")
            for cit in res.citations:
                score_txt = f" (skor: {cit.score:.3f})" if cit.score is not None else ""
                heading_txt = f" — {cit.heading}" if cit.heading else ""
                print(f"  [{cit.index}] {cit.title}{heading_txt}{score_txt}")
        history.append(ChatMessage(role="user", content=user_input))
        history.append(ChatMessage(role="assistant", content=res.answer[:1500]))
        history = history[-12:]


def main() -> None:
    parser = argparse.ArgumentParser(description="CyberGuard UAS — Web Dashboard & CLI Chatbot")
    parser.add_argument("--cli", action="store_true", help="Jalankan demo percakapan interaktif di terminal")
    parser.add_argument("--host", default="127.0.0.1", help="Host server web (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port server web (default: 8000)")
    parser.add_argument("--reload", action="store_true", help="Aktifkan auto-reload uvicorn")
    args = parser.parse_args()

    if args.cli:
        run_terminal_demo()
        return

    try:
        import uvicorn
    except ImportError:
        print("Uvicorn belum terpasang. Jalankan: uv sync --extra local", file=sys.stderr)
        sys.exit(1)

    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
