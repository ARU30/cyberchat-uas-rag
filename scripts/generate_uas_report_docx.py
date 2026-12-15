"""Generator Laporan Ilmiah UAS Format IEEE/ACM (.docx) siap diunduh & dibuka di MS Word / Google Docs.

Membaca hasil evaluasi aktual dari `evaluation/eval_results.json` dan `dataset/manifest.json`,
merender 3 gambar resolusi tinggi (Diagram Arsitektur RAG+RL, Grafik Ablasi 6 Konfigurasi,
serta Grafik Perbandingan Chunking & Bobot RL REINFORCE) menggunakan Pillow, lalu menyusun
dokumen Word OOXML (.docx) 6-8 halaman dengan tata letak akademis IEEE profesional.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
import json
import math
import xml.etree.ElementTree as ET
import xml.sax.saxutils as saxutils
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent.parent
EVAL_PATH = BASE_DIR / "evaluation" / "eval_results.json"
MANIFEST_PATH = BASE_DIR / "dataset" / "manifest.json"
FIG_DIR = BASE_DIR / "docs" / "figures"
OUT_DOCX = BASE_DIR / "docs" / "Laporan_UAS_Chatbot_RAG_Keamanan_Siber_IEEE.docx"

# Font sistem macOS (fallback otomatis ke default jika tidak ada)
FONT_SANS = "/System/Library/Fonts/Supplemental/Arial.ttf"
FONT_SANS_BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
FONT_SANS_ITALIC = "/System/Library/Fonts/Supplemental/Arial Italic.ttf"


def _font(size: int, bold: bool = False, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [FONT_SANS_BOLD, FONT_SANS]
        if bold
        else ([FONT_SANS_ITALIC, FONT_SANS] if italic else [FONT_SANS])
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _draw_rounded_box(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    fill: str,
    outline: str,
    width: int = 3,
    radius: int = 16,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _draw_arrow(
    draw: ImageDraw.ImageDraw,
    start: tuple[int, int],
    end: tuple[int, int],
    color: str = "#334155",
    width: int = 4,
    head: int = 14,
) -> None:
    draw.line([start, end], fill=color, width=width)
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    p1 = (
        end[0] - head * math.cos(angle - math.pi / 6),
        end[1] - head * math.sin(angle - math.pi / 6),
    )
    p2 = (
        end[0] - head * math.cos(angle + math.pi / 6),
        end[1] - head * math.sin(angle + math.pi / 6),
    )
    draw.polygon([end, p1, p2], fill=color)


def _draw_multiline_centered(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    lines: list[tuple[str, ImageFont.ImageFont, str]],
    line_gap: int = 6,
) -> None:
    x0, y0, x1, y1 = box
    heights = []
    for text, fnt, _col in lines:
        bb = draw.textbbox((0, 0), text, font=fnt)
        heights.append(bb[3] - bb[1])
    total_h = sum(heights) + line_gap * max(0, len(lines) - 1)
    y = y0 + (y1 - y0 - total_h) / 2
    cx = (x0 + x1) / 2
    for (text, fnt, col), h in zip(lines, heights, strict=True):
        bb = draw.textbbox((0, 0), text, font=fnt)
        tw = bb[2] - bb[0]
        draw.text((cx - tw / 2, y), text, font=fnt, fill=col)
        y += h + line_gap


def build_fig1_architecture(report: dict, out_path: Path) -> None:
    """Gambar 1: Diagram Arsitektur End-to-End CyberGuard ID (RAG + Transformer + RL)."""
    W, H = 1800, 960
    img = Image.new("RGB", (W, H), "#ffffff")
    draw = ImageDraw.Draw(img)

    ds = report["dataset"]
    ch_fix = next(r for r in report["chunking_comparison"] if r["chunk_strategy"] == "fixed")
    ch_rec = next(r for r in report["chunking_comparison"] if r["chunk_strategy"] == "recursive")

    f_title = _font(32, bold=True)
    f_sub = _font(20)
    f_stage = _font(21, bold=True)
    f_box_t = _font(21, bold=True)
    f_box_s = _font(17)
    f_lbl = _font(17, bold=True)

    # Header banner
    draw.rectangle([0, 0, W, 96], fill="#0f172a")
    draw.text((48, 20), "Arsitektur Sistem CyberGuard ID — Hybrid RAG, Transformer & RL Re-ranking", font=f_title, fill="#f8fafc")
    draw.text((48, 58), "Domain: Berita & Jurnal Keamanan Siber Nasional (Indonesia) & Internasional yang Selalu Berkembang", font=f_sub, fill="#94a3b8")

    # Zone 1: Offline / Auto-Sync Ingestion Pipeline (top half)
    _draw_rounded_box(draw, (36, 122, 1764, 438), fill="#f8fafc", outline="#cbd5e1", width=2, radius=18)
    draw.text((60, 138), "1. PIPELINE INGESTION & INDEXING (ingest.py & app/sync.py — Auto-Sync RSS Tiap 6 Jam)", font=f_stage, fill="#0f766e")

    # Boxes Row 1
    b_src = (60, 188, 370, 398)
    _draw_rounded_box(draw, b_src, fill="#ecfeff", outline="#0891b2", width=3)
    _draw_multiline_centered(draw, b_src, [
        ("Sumber Berita & Jurnal", f_box_t, "#0e7490"),
        ("16 Feed RSS (7 ID + 9 Global)", f_box_s, "#1e293b"),
        (f"{ds['documents']} Jurnal Multi-Format", f_box_s, "#1e293b"),
        ("(.pdf, .docx, .md, .txt, .csv)", f_box_s, "#475569"),
        (f"Total: {ds['total_words']:,} Kata".replace(",", "."), f_lbl, "#0f766e"),
    ])

    b_ext = (420, 188, 720, 398)
    _draw_rounded_box(draw, b_ext, fill="#f0fdf4", outline="#16a34a", width=3)
    _draw_multiline_centered(draw, b_ext, [
        ("Ekstraksi & Preprocessing", f_box_t, "#15803d"),
        ("Multi-Format Extractor", f_box_s, "#1e293b"),
        ("Case Folding & Cleaning", f_box_s, "#1e293b"),
        ("Tokenizing & Stopwords", f_box_s, "#1e293b"),
        (f"({ds['tokens_before_stopword']:,} -> {ds['tokens_after_stopword']:,} token)".replace(",", "."), f_box_s, "#475569"),
    ])

    b_chk = (770, 188, 1065, 398)
    _draw_rounded_box(draw, b_chk, fill="#eff6ff", outline="#2563eb", width=3)
    _draw_multiline_centered(draw, b_chk, [
        ("Dual Chunking Engine", f_box_t, "#1d4ed8"),
        ("Strategi 1: Fixed-Size", f_box_s, "#1e293b"),
        (f"({ch_fix['chunks_created']} chunks, avg {round(ch_fix['avg_chunk_chars'])} kar)", f_box_s, "#475569"),
        ("Strategi 2: Recursive", f_box_s, "#1e293b"),
        (f"({ch_rec['chunks_created']} chunks, Heading-Aware)", f_lbl, "#1d4ed8"),
    ])

    b_enc = (1115, 188, 1425, 398)
    _draw_rounded_box(draw, b_enc, fill="#faf5ff", outline="#7c3aed", width=3)
    _draw_multiline_centered(draw, b_enc, [
        ("Transformer Encoder", f_box_t, "#6d28d9"),
        ("intfloat/multilingual-e5-small", f_lbl, "#4c1d95"),
        ("Bi-Encoder Self-Attention", f_box_s, "#1e293b"),
        ("384-Dim L2-Normalized", f_box_s, "#1e293b"),
        ("Cross-Lingual ID <-> EN", f_box_s, "#475569"),
    ])

    b_vdb = (1475, 188, 1740, 398)
    _draw_rounded_box(draw, b_vdb, fill="#0f172a", outline="#0284c7", width=3)
    _draw_multiline_centered(draw, b_vdb, [
        ("Hybrid Knowledge Store", f_box_t, "#38bdf8"),
        ("SQLite Vector BLOB", f_box_s, "#e2e8f0"),
        ("(Cosine Matrix Cache)", f_box_s, "#94a3b8"),
        ("+ SQLite FTS5 (BM25)", f_box_s, "#5eead4"),
        ("(pgvector di Cloud)", f_box_s, "#94a3b8"),
    ])

    _draw_arrow(draw, (370, 293), (420, 293))
    _draw_arrow(draw, (720, 293), (770, 293))
    _draw_arrow(draw, (1065, 293), (1115, 293))
    _draw_arrow(draw, (1425, 293), (1475, 293))

    # Zone 2: Online Retrieval, RL Re-ranking, OOD Guard & Strict Grounded Generation (bottom half)
    _draw_rounded_box(draw, (36, 466, 1764, 926), fill="#f8fafc", outline="#cbd5e1", width=2, radius=18)
    draw.text((60, 482), "2. PIPELINE RETRIEVAL, RL RE-RANKING, OOD GUARD & STRICT GROUNDED GENERATION (rag_pipeline.py)", font=f_stage, fill="#1d4ed8")

    b_usr = (60, 540, 330, 740)
    _draw_rounded_box(draw, b_usr, fill="#f1f5f9", outline="#475569", width=3)
    _draw_multiline_centered(draw, b_usr, [
        ("Kueri Pengguna", f_box_t, "#0f172a"),
        ("Web Dashboard / CLI", f_box_s, "#334155"),
        ("+ Lampiran Dokumen", f_box_s, "#334155"),
        ("+ Conversational Memory", f_box_s, "#475569"),
    ])

    b_hyb = (385, 540, 695, 740)
    _draw_rounded_box(draw, b_hyb, fill="#eff6ff", outline="#2563eb", width=3)
    _draw_multiline_centered(draw, b_hyb, [
        ("Hybrid Retrieval (RRF)", f_box_t, "#1d4ed8"),
        ("Dense Vector Search", f_box_s, "#1e293b"),
        ("+ BM25 Lexical Search", f_box_s, "#1e293b"),
        ("Reciprocal Rank Fusion", f_lbl, "#1e40af"),
        ("Top-24 Kandidat", f_box_s, "#475569"),
    ])

    b_rl = (750, 540, 1085, 740)
    _draw_rounded_box(draw, b_rl, fill="#fef3c7", outline="#d97706", width=3)
    _draw_multiline_centered(draw, b_rl, [
        ("RL Adaptive Re-ranker", f_box_t, "#b45309"),
        ("5 Sinyal: RRF, Dense,", f_box_s, "#1e293b"),
        ("Lexical, Heading, Entity", f_box_s, "#1e293b"),
        ("REINFORCE Policy Update", f_lbl, "#92400e"),
        ("-> Top-6 Chunks + Skor", f_box_s, "#475569"),
    ])

    b_ood = (1140, 555, 1380, 725)
    _draw_rounded_box(draw, b_ood, fill="#fff1f2", outline="#e11d48", width=3, radius=24)
    _draw_multiline_centered(draw, b_ood, [
        ("OOD Guard", f_box_t, "#be123c"),
        ("Cek In-Domain?", f_lbl, "#9f1239"),
        ("Filter Kata Umum &", f_box_s, "#334155"),
        ("Skor Grounding Murni", f_box_s, "#334155"),
    ])

    b_gen = (1440, 528, 1740, 706)
    _draw_rounded_box(draw, b_gen, fill="#ecfdf5", outline="#059669", width=3)
    _draw_multiline_centered(draw, b_gen, [
        ("Strict Grounded Gen.", f_box_t, "#047857"),
        ("Prompt Anti-Halusinasi", f_box_s, "#1e293b"),
        ("LLM API / Ekstraktif", f_box_s, "#1e293b"),
        ("Wajib Sitasi [1]..[6]", f_lbl, "#065f46"),
    ])

    b_ref = (1440, 742, 1740, 892)
    _draw_rounded_box(draw, b_ref, fill="#fef2f2", outline="#dc2626", width=3)
    _draw_multiline_centered(draw, b_ref, [
        ("Tolak Out-of-Domain", f_box_t, "#b91c1c"),
        ("mode='refused' (0 Sitasi)", f_lbl, "#991b1b"),
        ("Bebas Halusinasi 100%", f_box_s, "#334155"),
    ])

    b_fb = (360, 792, 1210, 896)
    _draw_rounded_box(draw, b_fb, fill="#0f172a", outline="#14b8a6", width=3)
    _draw_multiline_centered(draw, b_fb, [
        ("Siklus Umpan Balik Reinforcement Learning (POST /api/feedback)", f_lbl, "#5eead4"),
        ("Reward (+1 Relevan / -1 Kurang Tepat) -> Perbarui Bobot Fitur REINFORCE", f_box_s, "#e2e8f0"),
    ])

    # Connecting arrows
    _draw_arrow(draw, (330, 640), (385, 640))
    _draw_arrow(draw, (695, 640), (750, 640))
    _draw_arrow(draw, (1085, 640), (1140, 640))
    # OOD Yes -> Gen
    _draw_arrow(draw, (1380, 615), (1440, 615), color="#059669")
    draw.text((1388, 588), "Ya", font=f_lbl, fill="#059669")
    # OOD No -> Refuse
    draw.line([(1260, 725), (1260, 817)], fill="#dc2626", width=4)
    _draw_arrow(draw, (1260, 817), (1440, 817), color="#dc2626")
    draw.text((1272, 788), "Tidak (OOD)", font=f_lbl, fill="#dc2626")

    # Hybrid Store -> Hybrid Retrieval vertical arrow
    draw.line([(1608, 398), (1608, 452), (540, 452)], fill="#0284c7", width=4)
    _draw_arrow(draw, (540, 452), (540, 540), color="#0284c7")
    draw.text((880, 424), "Query Vektor 384-dim + Indeks BM25 FTS5", font=f_lbl, fill="#0369a1")

    # Feedback loop arrow back into RL Re-ranker
    _draw_arrow(draw, (915, 792), (915, 740), color="#0f766e")

    img.save(out_path, format="PNG")


def build_fig2_ablation(report: dict, out_path: Path) -> None:
    """Gambar 2: Grafik Batang Analisis Ablasi 6 Konfigurasi Sistem."""
    W, H = 1800, 840
    img = Image.new("RGB", (W, H), "#ffffff")
    draw = ImageDraw.Draw(img)

    f_title = _font(30, bold=True)
    f_sub = _font(19)
    f_axis = _font(18, bold=True)
    f_tick = _font(16)
    f_val = _font(15, bold=True)
    f_leg = _font(18, bold=True)

    draw.text((54, 24), "Gambar 2. Analisis Ablasi Kuantitatif 6 Konfigurasi Sistem (20 Pertanyaan Ground Truth)", font=f_title, fill="#0f172a")
    draw.text((54, 62), "Perbandingan Baseline Tanpa RAG vs BM25, Dense Vector, Hybrid RRF, Multi-Signal Re-ranking, dan RL REINFORCE", font=f_sub, fill="#475569")

    metrics = [
        ("recall_at_k", "Recall@6", "#0ea5e9"),
        ("context_precision", "Context Precision", "#2563eb"),
        ("faithfulness", "Faithfulness", "#10b981"),
        ("answer_relevance", "Answer Relevance", "#f59e0b"),
        ("ood_rejection_accuracy", "OOD Rejection", "#8b5cf6"),
    ]

    # Legend
    lx = 54
    ly = 104
    for _, label, color in metrics:
        draw.rectangle([lx, ly + 4, lx + 22, ly + 22], fill=color)
        draw.text((lx + 30, ly), label, font=f_leg, fill="#1e293b")
        lx += 245 if len(label) > 13 else 200

    # Plot area (ruang ekstra di atas py0 agar label 100% melayang bersih di atas batang)
    px0, py0, px1, py1 = 110, 195, 1745, 680
    draw.rectangle([px0, py0, px1, py1], fill="#f8fafc", outline="#cbd5e1", width=2)

    # Horizontal gridlines (0% to 100%)
    for pct_val in range(0, 101, 20):
        y = int(py1 - (pct_val / 100.0) * (py1 - py0))
        draw.line([(px0, y), (px1, y)], fill="#e2e8f0", width=2)
        lbl = f"{pct_val}%"
        bb = draw.textbbox((0, 0), lbl, font=f_tick)
        draw.text((px0 - (bb[2] - bb[0]) - 14, y - 9), lbl, font=f_tick, fill="#475569")

    ablation = report["ablation_study"]
    short_labels = [
        "1. Baseline\n(Tanpa RAG)",
        "2. BM25 Only\n(Lexical)",
        "3. Dense Vector\n(e5-small)",
        "4. Hybrid Search\n(BM25 + Vector)",
        "5. Hybrid +\nMulti-Signal RR",
        "6. Hybrid +\nRL REINFORCE",
    ]

    n_groups = len(ablation)
    group_w = (px1 - px0) / n_groups
    bar_w = int((group_w - 58) / len(metrics))

    for g_idx, row in enumerate(ablation):
        gx = int(px0 + g_idx * group_w + 29)
        for m_idx, (m_key, _, color) in enumerate(metrics):
            val = float(row.get(m_key) or 0.0)
            bx0 = gx + m_idx * bar_w
            bx1 = bx0 + bar_w - 6
            bh = int(val * (py1 - py0))
            by0 = py1 - bh
            if bh > 0:
                draw.rounded_rectangle([bx0, by0, bx1, py1], radius=4, fill=color)
            val_txt = _fmt_pct_num(val)
            bb = draw.textbbox((0, 0), val_txt, font=f_val)
            tw = bb[2] - bb[0]
            tx = bx0 + (bx1 - bx0 - tw) / 2
            ty = by0 - 23
            draw.text((tx, ty), val_txt, font=f_val, fill="#0f172a")

        # Group label below axis
        lbl_lines = short_labels[g_idx].split("\n")
        cx = px0 + (g_idx + 0.5) * group_w
        for l_i, line in enumerate(lbl_lines):
            bb = draw.textbbox((0, 0), line, font=f_axis)
            tw = bb[2] - bb[0]
            draw.text((cx - tw / 2, py1 + 16 + l_i * 26), line, font=f_axis, fill="#0f172a")

    ds_info = report["dataset"]
    draw.text(
        (54, 785),
        f"Catatan: Nilai dalam persen (%). Dievaluasi pada korpus {ds_info['documents']} jurnal ({ds_info['total_words']:,} kata) dengan top-K = 6.".replace(",", "."),
        font=f_tick,
        fill="#64748b",
    )
    img.save(out_path, format="PNG")


def build_fig3_chunking_and_rl(report: dict, out_path: Path) -> None:
    """Gambar 3: Panel Ganda — (Kiri) Fixed vs Recursive Chunking; (Kanan) Bobot RL REINFORCE."""
    W, H = 1800, 740
    img = Image.new("RGB", (W, H), "#ffffff")
    draw = ImageDraw.Draw(img)

    f_title = _font(28, bold=True)
    f_panel = _font(22, bold=True)
    f_lbl = _font(18, bold=True)
    f_val = _font(17, bold=True)
    f_sub = _font(16)

    draw.text((48, 20), "Gambar 3. Perbandingan Strategi Chunking (Kiri) dan Evolusi Bobot RL REINFORCE (Kanan)", font=f_title, fill="#0f172a")

    # ---- Left Panel: Fixed-Size vs Recursive ----
    _draw_rounded_box(draw, (40, 78, 878, 695), fill="#f8fafc", outline="#cbd5e1", width=2, radius=16)
    chunk_rows = report["chunking_comparison"]
    fixed_row = next(r for r in chunk_rows if r["chunk_strategy"] == "fixed")
    rec_row = next(r for r in chunk_rows if r["chunk_strategy"] == "recursive")
    draw.text((66, 98), f"A. Fixed-Size ({fixed_row['chunks_created']} Chunks) vs Recursive ({rec_row['chunks_created']} Chunks)", font=f_panel, fill="#1d4ed8")

    draw.rectangle([66, 138, 90, 158], fill="#94a3b8")
    draw.text((100, 136), "Fixed-Size Chunking", font=f_lbl, fill="#334155")
    draw.rectangle([340, 138, 364, 158], fill="#0ea5e9")
    draw.text((374, 136), "Recursive Heading-Aware", font=f_lbl, fill="#0369a1")

    ch_metrics = [
        ("Recall@6", "recall_at_k"),
        ("Context Precision", "context_precision"),
        ("MRR", "mrr"),
        ("Faithfulness", "faithfulness"),
        ("Answer Relevance", "answer_relevance"),
        ("OOD Rejection", "ood_rejection_accuracy"),
    ]
    y_cursor = 192
    bar_x0 = 265
    bar_max = 510
    for name, key in ch_metrics:
        v_fix = float(fixed_row.get(key) or 0.0)
        v_rec = float(rec_row.get(key) or 0.0)
        draw.text((66, y_cursor + 12), name, font=f_lbl, fill="#0f172a")
        # Fixed bar
        w_fix = int(v_fix * bar_max)
        draw.rounded_rectangle([bar_x0, y_cursor, bar_x0 + w_fix, y_cursor + 24], radius=4, fill="#94a3b8")
        draw.text((bar_x0 + w_fix + 10, y_cursor + 2), _fmt_pct_en(v_fix), font=f_val, fill="#475569")
        # Recursive bar
        w_rec = int(v_rec * bar_max)
        draw.rounded_rectangle([bar_x0, y_cursor + 30, bar_x0 + w_rec, y_cursor + 54], radius=4, fill="#0ea5e9")
        draw.text((bar_x0 + w_rec + 10, y_cursor + 32), _fmt_pct_en(v_rec), font=f_val, fill="#0369a1")
        y_cursor += 78

    # ---- Right Panel: RL Weights Initial vs Learned ----
    _draw_rounded_box(draw, (918, 78, 1760, 695), fill="#f8fafc", outline="#cbd5e1", width=2, radius=16)
    draw.text((944, 98), "B. Bobot Fitur RL Re-ranker (Prior vs REINFORCE 5-Fold)", font=f_panel, fill="#b45309")

    draw.rectangle([944, 138, 968, 158], fill="#cbd5e1")
    draw.text((978, 136), "Bobot Awal (Prior)", font=f_lbl, fill="#475569")
    draw.rectangle([1210, 138, 1234, 158], fill="#f59e0b")
    draw.text((1244, 136), "Bobot Terlatih (REINFORCE)", font=f_lbl, fill="#b45309")

    rl_opt = report["rl_optimization"]
    init_w = rl_opt["initial_weights"]
    learn_w = rl_opt["learned_weights"]
    feat_labels = [
        ("rrf", "Hybrid RRF"),
        ("dense", "Dense Vector"),
        ("entity", "Entity Domain"),
        ("lexical", "Lexical Overlap"),
        ("heading", "Heading Match"),
    ]
    y_cursor = 200
    rx0 = 1135
    rmax = 490
    scale_max = 0.55
    for key, label in feat_labels:
        w0 = float(init_w.get(key) or 0.0)
        w1 = float(learn_w.get(key) or 0.0)
        diff = (w1 - w0) * 100
        sign = "+" if diff >= 0 else ""
        draw.text((944, y_cursor + 12), label, font=f_lbl, fill="#0f172a")
        bw0 = int((w0 / scale_max) * rmax)
        bw1 = int((w1 / scale_max) * rmax)
        draw.rounded_rectangle([rx0, y_cursor, rx0 + bw0, y_cursor + 24], radius=4, fill="#cbd5e1")
        draw.text((rx0 + bw0 + 10, y_cursor + 2), f"{w0 * 100:.1f}%", font=f_sub, fill="#64748b")
        draw.rounded_rectangle([rx0, y_cursor + 30, rx0 + bw1, y_cursor + 56], radius=4, fill="#f59e0b")
        draw.text((rx0 + bw1 + 10, y_cursor + 32), f"{w1 * 100:.1f}% ({sign}{diff:.1f}%)", font=f_val, fill="#92400e")
        y_cursor += 92

    draw.text(
        (944, 654),
        "Skala sumbu horizontal: 0% s.d. 55% (batas clip normalisasi L1 bobot fitur).",
        font=f_sub,
        fill="#64748b",
    )
    img.save(out_path, format="PNG")


# ==============================================================================
# OOXML (.docx) Builder — 100% Standar MS Word / Google Docs / LibreOffice
# ==============================================================================

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _esc(text: str) -> str:
    return saxutils.escape(str(text))


class IEEEWordBuilder:
    def __init__(self) -> None:
        self.body_elements: list[str] = []
        self.images: list[tuple[str, str, bytes]] = []  # (rId, filename, png_bytes)
        self._next_rid = 10
        self._next_docpr = 1

    def add_p(
        self,
        text: str = "",
        *,
        style: str | None = None,
        align: str | None = None,
        bold: bool = False,
        italic: bool = False,
        size_pt: float | None = None,
        color: str | None = None,
        space_before: int | None = None,
        space_after: int | None = None,
        line_spacing: int | None = None,
        border_bottom: str | None = None,
        shading: str | None = None,
        indent_left: int | None = None,
        keep_next: bool = False,
    ) -> None:
        ppr_parts: list[str] = []
        if style:
            ppr_parts.append(f'<w:pStyle w:val="{style}"/>')
        if keep_next:
            ppr_parts.append("<w:keepNext/>")
        if border_bottom:
            ppr_parts.append(
                f'<w:pBdr><w:bottom w:val="single" w:sz="8" w:space="4" w:color="{border_bottom}"/></w:pBdr>'
            )
        if shading:
            ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shading}"/>')
        if space_before is not None or space_after is not None or line_spacing is not None:
            attrs = []
            if space_before is not None:
                attrs.append(f'w:before="{space_before}"')
            if space_after is not None:
                attrs.append(f'w:after="{space_after}"')
            if line_spacing is not None:
                attrs.append(f'w:line="{line_spacing}" w:lineRule="auto"')
            ppr_parts.append(f"<w:spacing {' '.join(attrs)}/>")
        if indent_left is not None:
            ppr_parts.append(f'<w:ind w:left="{indent_left}"/>')
        if align:
            ppr_parts.append(f'<w:jc w:val="{align}"/>')

        ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>" if ppr_parts else ""
        rpr_parts: list[str] = []
        if bold:
            rpr_parts.append("<w:b/>")
        if italic:
            rpr_parts.append("<w:i/>")
        if color:
            rpr_parts.append(f'<w:color w:val="{color}"/>')
        if size_pt is not None:
            half_pts = int(round(size_pt * 2))
            rpr_parts.append(f'<w:sz w:val="{half_pts}"/><w:szCs w:val="{half_pts}"/>')
        rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""
        run = f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(text)}</w:t></w:r>' if text else ""
        self.body_elements.append(f"<w:p>{ppr}{run}</w:p>")

    def add_rich_p(
        self,
        runs: list[tuple[str, bool, bool, str | None]],
        *,
        align: str = "both",
        size_pt: float = 10.0,
        space_before: int = 0,
        space_after: int = 100,
        indent_left: int | None = None,
        shading: str | None = None,
        border_left: str | None = None,
    ) -> None:
        ppr_parts = [f'<w:spacing w:before="{space_before}" w:after="{space_after}" w:line="264" w:lineRule="auto"/>']
        ppr_parts.append(f'<w:jc w:val="{align}"/>')
        if indent_left is not None:
            ppr_parts.append(f'<w:ind w:left="{indent_left}"/>')
        if shading:
            ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shading}"/>')
        if border_left:
            ppr_parts.append(
                f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="{border_left}"/></w:pBdr>'
            )
        ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>"
        half_pts = int(round(size_pt * 2))
        runs_xml: list[str] = []
        for text, b, it, col in runs:
            rpr = [f'<w:sz w:val="{half_pts}"/><w:szCs w:val="{half_pts}"/>']
            if b:
                rpr.append("<w:b/>")
            if it:
                rpr.append("<w:i/>")
            if col:
                rpr.append(f'<w:color w:val="{col}"/>')
            runs_xml.append(
                f'<w:r><w:rPr>{"".join(rpr)}</w:rPr><w:t xml:space="preserve">{_esc(text)}</w:t></w:r>'
            )
        self.body_elements.append(f"<w:p>{ppr}{''.join(runs_xml)}</w:p>")

    def add_heading1(self, text: str) -> None:
        self.add_p(
            text,
            style="Heading1",
            align="left",
            bold=True,
            size_pt=12.0,
            color="0F172A",
            space_before=220,
            space_after=90,
            border_bottom="CBD5E1",
            keep_next=True,
        )

    def add_heading2(self, text: str) -> None:
        self.add_p(
            text,
            style="Heading2",
            align="left",
            bold=True,
            italic=True,
            size_pt=10.5,
            color="1E3A8A",
            space_before=150,
            space_after=60,
            keep_next=True,
        )

    def add_body(self, text: str) -> None:
        self.add_p(
            text,
            align="both",
            size_pt=9.5,
            color="1E293B",
            space_before=0,
            space_after=80,
            line_spacing=245,
        )

    def add_bullet(self, lead_bold: str, rest: str) -> None:
        self.add_rich_p(
            [("•  ", True, False, "0F766E"), (lead_bold, True, False, "0F172A"), (rest, False, False, "1E293B")],
            align="both",
            size_pt=9.5,
            space_before=0,
            space_after=55,
            indent_left=280,
        )

    def add_formula_box(self, formula_text: str, note: str = "") -> None:
        self.add_rich_p(
            [(formula_text, True, False, "0F172A")] + ([("   " + note, False, True, "475569")] if note else []),
            align="center",
            size_pt=9.5,
            space_before=60,
            space_after=90,
            shading="F1F5F9",
            border_left="2563EB",
        )

    def add_page_break(self) -> None:
        self.body_elements.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')

    def add_table(
        self,
        headers: list[str],
        rows: list[list[str]],
        col_widths_dxa: list[int],
        *,
        highlight_last: bool = False,
        highlight_row_idx: int | None = None,
        font_size_pt: float = 8.5,
        aligns: list[str] | None = None,
    ) -> None:
        total_w = sum(col_widths_dxa)
        half_pts = int(round(font_size_pt * 2))
        grid_cols = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths_dxa)

        tbl_pr = (
            f'<w:tblPr>'
            f'<w:tblW w:w="{total_w}" w:type="dxa"/>'
            f'<w:jc w:val="center"/>'
            f'<w:tblBorders>'
            f'<w:top w:val="single" w:sz="8" w:space="0" w:color="0F172A"/>'
            f'<w:bottom w:val="single" w:sz="8" w:space="0" w:color="0F172A"/>'
            f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
            f'</w:tblBorders>'
            f'<w:tblCellMar>'
            f'<w:top w:w="65" w:type="dxa"/><w:bottom w:w="65" w:type="dxa"/>'
            f'<w:left w:w="85" w:type="dxa"/><w:right w:w="85" w:type="dxa"/>'
            f'</w:tblCellMar>'
            f'</w:tblPr>'
        )

        # Header row
        hdr_cells: list[str] = []
        for idx, h in enumerate(headers):
            al = (aligns[idx] if aligns and idx < len(aligns) else "left")
            hdr_cells.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{col_widths_dxa[idx]}" w:type="dxa"/>'
                f'<w:shd w:val="clear" w:color="auto" w:fill="0F172A"/></w:tcPr>'
                f'<w:p><w:pPr><w:spacing w:before="0" w:after="0"/><w:jc w:val="{al}"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:color w:val="FFFFFF"/><w:sz w:val="{half_pts}"/><w:szCs w:val="{half_pts}"/></w:rPr>'
                f'<w:t xml:space="preserve">{_esc(h)}</w:t></w:r></w:p></w:tc>'
            )
        rows_xml = [f'<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>{"".join(hdr_cells)}</w:tr>']

        for r_idx, row in enumerate(rows):
            is_hi = (highlight_last and r_idx == len(rows) - 1) or (highlight_row_idx == r_idx)
            bg = "E0F2FE" if is_hi else ("F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            cells: list[str] = []
            for c_idx, val in enumerate(row):
                al = (aligns[c_idx] if aligns and c_idx < len(aligns) else "left")
                bold_tag = "<w:b/>" if (is_hi or c_idx == 0) else ""
                cells.append(
                    f'<w:tc><w:tcPr><w:tcW w:w="{col_widths_dxa[c_idx]}" w:type="dxa"/>'
                    f'<w:shd w:val="clear" w:color="auto" w:fill="{bg}"/></w:tcPr>'
                    f'<w:p><w:pPr><w:spacing w:before="0" w:after="0"/><w:jc w:val="{al}"/></w:pPr>'
                    f'<w:r><w:rPr>{bold_tag}<w:color w:val="0F172A"/><w:sz w:val="{half_pts}"/><w:szCs w:val="{half_pts}"/></w:rPr>'
                    f'<w:t xml:space="preserve">{_esc(val)}</w:t></w:r></w:p></w:tc>'
                )
            rows_xml.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(cells)}</w:tr>')

        self.body_elements.append(f'<w:tbl>{tbl_pr}<w:tblGrid>{grid_cols}</w:tblGrid>{"".join(rows_xml)}</w:tbl>')
        self.add_p("", space_before=0, space_after=80)

    def add_image(self, png_path: Path, caption: str, width_inches: float = 6.35) -> None:
        png_bytes = png_path.read_bytes()
        with Image.open(png_path) as im:
            px_w, px_h = im.size
        cx = int(width_inches * 914400)
        cy = int(cx * (px_h / px_w))

        rid = f"rId{self._next_rid}"
        self._next_rid += 1
        docpr_id = self._next_docpr
        self._next_docpr += 1
        fname = f"image{docpr_id}.png"
        self.images.append((rid, fname, png_bytes))

        drawing = (
            f'<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="100" w:after="50"/><w:keepNext/></w:pPr>'
            f'<w:r><w:drawing>'
            f'<wp:inline distT="0" distB="0" distL="0" distR="0" '
            f'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{docpr_id}" name="{fname}"/>'
            f'<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:nvPicPr><pic:cNvPr id="{docpr_id}" name="{fname}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            f'</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
        )
        self.body_elements.append(drawing)
        self.add_p(
            caption,
            align="center",
            italic=True,
            size_pt=8.8,
            color="475569",
            space_before=0,
            space_after=140,
        )

    def save(self, out_path: Path) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # A4 page: 11906 x 16838 dxa; margins ~1.8 cm (1020 dxa) agar rapi 7-8 halaman IEEE
        sect_pr = (
            '<w:sectPr>'
            '<w:headerReference w:type="default" r:id="rId2"/>'
            '<w:footerReference w:type="default" r:id="rId3"/>'
            '<w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="960" w:right="1020" w:bottom="960" w:left="1020" w:header="500" w:footer="500" w:gutter="0"/>'
            '</w:sectPr>'
        )

        document_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}">'
            f'<w:body>{"".join(self.body_elements)}{sect_pr}</w:body></w:document>'
        )

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:styles xmlns:w="{W_NS}">'
            '<w:docDefaults><w:rPrDefault><w:rPr>'
            '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>'
            '<w:sz w:val="20"/><w:szCs w:val="20"/>'
            '</w:rPr></w:rPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            '<w:name w:val="Normal"/></w:style>'
            '<w:style w:type="paragraph" w:styleId="Heading1">'
            '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:keepNext/></w:pPr>'
            '<w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Heading2">'
            '<w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:keepNext/></w:pPr>'
            '<w:rPr><w:b/><w:i/><w:sz w:val="21"/></w:rPr></w:style>'
            '</w:styles>'
        )

        header_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr xmlns:w="{W_NS}">'
            '<w:p><w:pPr><w:jc w:val="right"/>'
            '<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="3" w:color="CBD5E1"/></w:pBdr></w:pPr>'
            '<w:r><w:rPr><w:i/><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr>'
            '<w:t>Program Pascasarjana Magister Teknik Informatika (S2) Universitas Pamulang — UAS Data Mining / NLP (2026/2027)</w:t>'
            '</w:r></w:p></w:hdr>'
        )

        footer_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:ftr xmlns:w="{W_NS}">'
            '<w:p><w:pPr><w:jc w:val="center"/>'
            '<w:pBdr><w:top w:val="single" w:sz="4" w:space="3" w:color="CBD5E1"/></w:pBdr></w:pPr>'
            '<w:r><w:rPr><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr>'
            '<w:t xml:space="preserve">CyberGuard ID · Chatbot RAG Berita Keamanan Siber Nasional &amp; Internasional   |   Halaman </w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            '<w:r><w:rPr><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr><w:t>1</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            '<w:r><w:rPr><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr><w:t xml:space="preserve"> dari </w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> NUMPAGES </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            '<w:r><w:rPr><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr><w:t>7</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            '</w:p></w:ftr>'
        )

        doc_rels = [
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>',
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>',
        ]
        for rid, fname, _ in self.images:
            doc_rels.append(
                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{fname}"/>'
            )

        document_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(doc_rels)
            + "</Relationships>"
        )

        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        )

        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
            '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
            "</Types>"
        )

        # Validasi semua XML well-formed sebelum dikemas ke ZIP
        for name, xml_str in [
            ("document.xml", document_xml),
            ("styles.xml", styles_xml),
            ("header1.xml", header_xml),
            ("footer1.xml", footer_xml),
            ("document.xml.rels", document_rels_xml),
            ("_rels/.rels", root_rels_xml),
            ("[Content_Types].xml", content_types_xml),
        ]:
            ET.fromstring(xml_str.encode("utf-8"))

        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("word/document.xml", document_xml)
            zf.writestr("word/styles.xml", styles_xml)
            zf.writestr("word/header1.xml", header_xml)
            zf.writestr("word/footer1.xml", footer_xml)
            zf.writestr("word/_rels/document.xml.rels", document_rels_xml)
            for _rid, fname, png_bytes in self.images:
                zf.writestr(f"word/media/{fname}", png_bytes)


def _fmt_pct_en(v: float) -> str:
    d = (Decimal(str(v)) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{d}%"


def _fmt_pct_num(v: float) -> str:
    if v in (0.0, 1.0):
        return f"{int(v * 100)}"
    d = (Decimal(str(v)) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{d}"


def pct(v: float | None) -> str:
    if v is None:
        return "—"
    d = (Decimal(str(v)) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{d}%".replace(".", ",")


def _fmt_num_id(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def main() -> None:
    report = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig1 = FIG_DIR / "fig1_architecture.png"
    fig2 = FIG_DIR / "fig2_ablation_chart.png"
    fig3 = FIG_DIR / "fig3_chunking_rl_chart.png"

    build_fig1_architecture(report, fig1)
    build_fig2_ablation(report, fig2)
    build_fig3_chunking_and_rl(report, fig3)

    doc = IEEEWordBuilder()

    # ==================== HEADER PAPER (IEEE CONFERENCE FORMAT) ====================
    doc.add_p(
        "LAPORAN ILMIAH UJIAN AKHIR SEMESTER (UAS) — CAPSTONE PROYEK MAGISTER (S2)",
        align="center",
        bold=True,
        size_pt=9.0,
        color="0F766E",
        space_before=0,
        space_after=60,
    )
    doc.add_p(
        "Pengembangan Sistem Chatbot Domain-Spesifik Berita dan Analisis Jurnal Keamanan Siber "
        "Nasional dan Internasional Berbasis Arsitektur Transformer, Hybrid RAG, dan Optimasi "
        "Re-ranking Reinforcement Learning",
        align="center",
        bold=True,
        size_pt=14.5,
        color="0F172A",
        space_before=20,
        space_after=110,
        line_spacing=260,
    )

    # Identitas Mahasiswa & Institusi
    doc.add_table(
        headers=["Identitas Proyek & Mahasiswa", "Keterangan"],
        rows=[
            ["Nama Mahasiswa / NIM / Kelas", "[Lengkapi Nama Lengkap]  |  NIM: [Lengkapi NIM]  |  Kelas: [Rabu / Sabtu]"],
            ["Institusi", "Program Pascasarjana Magister Teknik Informatika (S2) — Universitas Pamulang"],
            ["Mata Kuliah / Dosen Pengampu", "Data Mining, Pembuatan Chatbot / NLP  |  Dr. Ir. Agung Budi Susanto, MM"],
            ["Tahun Akademik / Nama Sistem", "Semester Ganjil 2026/2027  |  CyberGuard ID (RAG Berita Keamanan Siber)"],
        ],
        col_widths_dxa=[2700, 6900],
        font_size_pt=8.8,
        aligns=["left", "left"],
    )

    # Abstrak & Kata Kunci
    ds = report["dataset"]
    ablation = report["ablation_study"]
    best_ms = next(r for r in ablation if r["retrieval_mode"] == "hybrid_rerank")
    rl_row = next(r for r in ablation if r["retrieval_mode"] == "hybrid_rl_rerank")
    ch_fix = next(r for r in report["chunking_comparison"] if r["chunk_strategy"] == "fixed")
    ch_rec = next(r for r in report["chunking_comparison"] if r["chunk_strategy"] == "recursive")

    doc.add_rich_p(
        [
            ("Abstrak — ", True, True, "0F172A"),
            (
                "Lanskap ancaman keamanan siber nasional (Indonesia) dan internasional — meliputi serangan ransomware "
                "pemerasan ganda (double/triple extortion), eksploitasi zero-day perangkat edge pada katalog CISA KEV, "
                "phishing berkedok file APK pencuri SMS OTP, malware infostealer pembajak cookie sesi, hingga tata kelola "
                "UU Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP) — berkembang sangat cepat sehingga "
                "model bahasa berbasis Transformer tanpa konteks eksternal rentan terhadap halusinasi (hallucination) "
                "dan keterbatasan data aktual. Penelitian ini merancang, mengimplementasikan, dan mengevaluasi CyberGuard ID, "
                "sistem chatbot domain-spesifik berbasis Retrieval-Augmented Generation (RAG) menggunakan ekosistem Python "
                "(FastAPI, Sentence-Transformers, SQLite FTS5/Vector Store). Sistem memadukan Transformer Encoder multibahasa "
                "(intfloat/multilingual-e5-small), sinkronisasi otomatis 16 feed RSS berita keamanan siber nasional dan "
                f"internasional, ekstraksi dokumen multi-format (.pdf, .docx, .md, .txt, .csv) atas {ds['documents']} jurnal korpus "
                f"({ds['total_words']:,} kata), pencarian hibrida (BM25 + Dense Vector melalui Reciprocal Rank Fusion), "
                "Strict Prompt Grounding, Out-of-Domain (OOD) Guard, serta optimasi Re-ranking berbasis Reinforcement Learning "
                "(Contextual Bandit / REINFORCE). Evaluasi sistematis pada 20 pertanyaan ground truth (10 single-hop, "
                "5 multi-hop, 5 out-of-domain) membuktikan bahwa Recursive Heading-Aware Chunking meningkatkan Answer Relevance "
                f"menjadi {pct(ch_rec['answer_relevance'])} (vs {pct(ch_fix['answer_relevance'])} pada Fixed-Size) dengan "
                f"Recall@6 {pct(ch_rec['recall_at_k'])} dan Faithfulness {pct(ch_rec['faithfulness'])}. "
                "Pada analisis ablasi 6 konfigurasi, Hybrid Search memperbaiki kekurangan Recall@6 Dense Vector murni "
                f"({pct(ablation[2]['recall_at_k'])} menjadi 100,0%), sedangkan Hybrid + RL Re-ranking (REINFORCE 5-Fold CV) "
                f"mencapai Recall@6 {pct(rl_row['recall_at_k'])}, Context Precision {pct(rl_row['context_precision'])}, MRR "
                f"{pct(rl_row['mrr'])}, Faithfulness {pct(rl_row['faithfulness'])}, Answer Relevance "
                f"{pct(rl_row['answer_relevance'])} (tertinggi di antara seluruh varian Hybrid), dan OOD Rejection "
                f"Accuracy {pct(rl_row['ood_rejection_accuracy'])} — jauh melampaui Baseline tanpa RAG "
                "(Faithfulness 0,0%, OOD Rejection 0,0%).",
                False,
                False,
                "1E293B",
            ),
        ],
        align="both",
        size_pt=9.3,
        space_before=40,
        space_after=70,
        shading="F8FAFC",
        border_left="0F766E",
    )
    doc.add_rich_p(
        [
            ("Kata Kunci — ", True, True, "0F172A"),
            (
                "Retrieval-Augmented Generation (RAG), Transformer Encoder, Hybrid Search, Re-ranking, "
                "Reinforcement Learning (REINFORCE), Berita Keamanan Siber Nasional & Internasional, "
                "Prompt Grounding, Anti-Halusinasi.",
                False,
                True,
                "334155",
            ),
        ],
        align="left",
        size_pt=9.2,
        space_before=0,
        space_after=120,
    )

    # ==================== BAGIAN I: PENDAHULUAN ====================
    doc.add_heading1("I. PENDAHULUAN")
    doc.add_heading2("A. Latar Belakang dan Studi Kasus")
    doc.add_body(
        "Perkembangan teknologi informasi dan percepatan transformasi digital di Indonesia maupun global membawa "
        "konsekuensi meningkatnya intensitas serangan siber. Berbagai laporan media keamanan siber internasional "
        "(seperti The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, dan katalog CISA KEV) serta kanal "
        "nasional Indonesia (BSSN, CSIRT sektoral, CNN Indonesia Teknologi, CNBC Indonesia Tech, Antara Tekno, dan "
        "detikInet) menunjukkan bahwa jeda waktu eksploitasi kerentanan kritis (time-to-exploit) telah menyusut di "
        "bawah 48 jam. Di tingkat nasional, maraknya modus phishing berkedok berkas Android Package Kit (.apk), "
        "kebocoran data layanan publik akibat celah otorisasi API (IDOR), serta pemberlakuan penuh Undang-Undang "
        "Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP) dengan tenggat pelaporan insiden 3x24 jam "
        "menuntut tersedianya sistem layanan informasi yang cepat, faktual, dan dapat dipertanggungjawabkan."
    )
    doc.add_body(
        "Model bahasa generatif berbasis arsitektur Transformer (Large Language Models / LLM) memiliki kemampuan "
        "pemahaman konteks dan generasi teks yang sangat baik, tetapi secara intrinsik memiliki dua kelemahan "
        "fundamental ketika digunakan langsung untuk domain keamanan siber yang dinamis: (1) keterbatasan memori "
        "parametrik terhadap peristiwa atau CVE terbaru yang muncul setelah masa pelatihan model, serta (2) "
        "kecenderungan berhalusinasi (hallucination) dan tetap menjawab pertanyaan di luar domain penelitian "
        "(out-of-domain) secara meyakinkan tanpa dukungan bukti dokumen."
    )
    doc.add_body(
        "Untuk mengatasi permasalahan tersebut, penelitian ini menerapkan arsitektur Retrieval-Augmented Generation "
        "(RAG) yang memisahkan penyimpanan basis pengetahuan eksternal dari proses penalaran generatif Transformer. "
        "Seluruh sumber statis lama telah dibersihkan dan diganti sepenuhnya dengan korpus berita serta jurnal "
        "keamanan siber nasional dan internasional yang selalu berkembang melalui sinkronisasi otomatis feed RSS "
        "dan pipeline ingestion multi-format."
    )

    doc.add_heading2("B. Rumusan Masalah dan Kontribusi Penelitian")
    doc.add_bullet(
        "Ingestion Multi-Format & Strategi Chunking: ",
        "Merancang pipeline ekstraksi teks untuk 5 format dokumen (.pdf, .docx, .md, .txt, .csv) dengan "
        "prapemrosesan NLP eksplisit serta membandingkan pengaruh Fixed-Size Chunking terhadap Recursive "
        "Heading-Aware Chunking pada kualitas retrieval dan relevansi jawaban.",
    )
    doc.add_bullet(
        "Optimasi Retrieval, Re-ranking & Reinforcement Learning: ",
        "Mengukur dampak bertingkat dari BM25, Dense Vector (intfloat/multilingual-e5-small), Hybrid Search (RRF), "
        "Multi-Signal Re-ranking, serta optimasi bobot berbasis Reinforcement Learning (REINFORCE Policy Gradient) "
        "terhadap Baseline tanpa RAG.",
    )
    doc.add_bullet(
        "Strict Prompt Grounding & Out-of-Domain Guard: ",
        "Membangun gerbang penolakan anti-halusinasi yang mampu menolak pertanyaan di luar domain (misalnya "
        "\"menu masakan hari ini?\" atau \"siapa presiden Indonesia sekarang?\") secara akurat 100% sambil "
        "menyertakan sitasi sumber terverifikasi pada setiap jawaban dalam domain.",
    )

    # ==================== BAGIAN II: ARSITEKTUR SISTEM ====================
    doc.add_heading1("II. ARSITEKTUR SISTEM")
    doc.add_body(
        "Sistem CyberGuard ID dirancang secara modular menggunakan Python dengan pemisahan tanggung jawab pada "
        "modul ingest.py (ekstraksi, prapemrosesan, chunking, embedding), rag_pipeline.py (orkestrasi retrieval, "
        "re-ranking, memori percakapan, OOD guard), evaluate.py (pengujian 20 soal & analisis ablasi), dan app.py "
        "(server FastAPI Web Dashboard & antarmuka terminal CLI). Alur kerja end-to-end diperlihatkan pada Gambar 1."
    )
    doc.add_image(
        fig1,
        "Gambar 1. Diagram alir arsitektur end-to-end CyberGuard ID yang mengintegrasikan auto-sync 16 feed RSS "
        "nasional/internasional, pipeline ingestion multi-format, Transformer Encoder, Hybrid Search, RL Re-ranker, "
        "OOD Guard, dan Strict Grounded Generator.",
        width_inches=6.0,
    )

    doc.add_heading2("A. Peran Arsitektur Transformer pada Embedding dan Generator")
    doc.add_bullet(
        "Transformer Encoder (Bi-Encoder untuk Semantic Retrieval): ",
        "Sistem memanfaatkan model intfloat/multilingual-e5-small berbasis arsitektur Transformer Encoder multibahasa "
        "(12 lapisan self-attention dua arah, dimensi embedding 384). Mekanisme multi-head self-attention menangkap "
        "hubungan semantik antar-istilah teknis lintas bahasa Indonesia dan Inggris (cross-lingual). Setiap potongan "
        "teks diberi prefiks asimetris 'passage: ' saat pengindeksan dan 'query: ' saat pencarian, kemudian "
        "dinormalisasi L2 sehingga kemiripan kosinus dapat dihitung sangat cepat lewat perkalian matriks vektor "
        "(matrix @ query) di memori.",
    )
    doc.add_bullet(
        "Transformer Generator dengan Strict Prompt Grounding: ",
        "Pada tahap generasi, arsitektur Transformer Decoder (melalui endpoint LLM kompatibel OpenAI seperti Google "
        "Gemini, DeepSeek, atau Qwen — dengan fallback ekstraktif deterministik terverifikasi saat mode offline) "
        "dikendalikan oleh STRICT_GROUNDED_SYSTEM_PROMPT. Prompt ini memaksa perhatian model (in-context attention) "
        "hanya merangkai fakta dari potongan konteks terambil [1]..[K], mewajibkan sitasi inline pada setiap klaim, "
        "memperlakukan isi dokumen semata-mata sebagai data (anti prompt-injection), dan menolak menjawab apabila "
        "bukti tidak tersedia.",
    )

    doc.add_heading2("B. Pipeline Prapemrosesan NLP, Ekstraksi Multi-Format, dan Dual Chunking")
    doc.add_body(
        "Modul app/rag/extractors.py menangani pembacaan lima format dokumen secara seragam: .pdf melalui pypdf, "
        ".docx (Microsoft Word OOXML) melalui ekstraksi XML paragraf/heading/tabel tanpa dependensi biner berat, "
        ".txt/.md sebagai teks UTF-8, serta .csv melalui konversi baris berita terstruktur ke seksi Markdown. "
        "Selanjutnya modul app/rag/preprocessing.py menerapkan lima tahap prapemrosesan eksplisit: (1) pembersihan "
        "tag HTML, sintaks gambar/tautan Markdown, dan URL; (2) case folding ke huruf kecil; (3) normalisasi tanda "
        "baca dengan tetap mempertahankan kode teknis seperti CVE-2026-21401 dan 3-2-1-1-0; (4) tokenisasi; serta "
        "(5) penyaringan stopword dwibahasa Indonesia dan Inggris."
    )
    doc.add_body(
        "Pada tahap pemotongan teks (app/rag/chunker.py), sistem menyediakan dua strategi untuk perbandingan "
        "eksperimental dengan parameter setara (chunk_size = 900 karakter, chunk_overlap = 120 karakter): "
        "(1) Fixed-Size Chunking yang memotong jendela geser berdasarkan jumlah karakter tetap tanpa memperhatikan "
        "batas paragraf, dan (2) Recursive Heading-Aware Chunking yang memecah teks mengikuti hierarki heading "
        "Markdown (Judul > Bagian > Subbagian) serta batas paragraf/blok kode lalu menyisipkan jalur heading ke "
        "dalam teks embedding agar konteks semantik tiap potongan tetap utuh."
    )

    doc.add_heading2("C. Hybrid Search (RRF), Multi-Signal & RL Re-ranking, serta OOD Guard")
    doc.add_body(
        "Pencarian hibrida menggabungkan daftar peringkat Dense Vector (top-24) dan BM25 FTS5 (top-24) memakai "
        "Reciprocal Rank Fusion (RRF) untuk menyeimbangkan kecocokan semantik dengan kecocokan istilah eksak "
        "(seperti nomor CVE atau singkatan regulasi):"
    )
    doc.add_formula_box(
        "RRF(d) = 1 / (60 + rank_vector(d)) + 1 / (60 + rank_bm25(d))",
        "(Persamaan 1)",
    )
    doc.add_body(
        "Kandidat hasil RRF kemudian diperingkat ulang oleh RLAdaptiveReranker (app/rag/reranker.py) berbasis "
        "vektor fitur 5 dimensi ternormalisasi f = [f_rrf, f_dense, f_lexical, f_heading, f_entity], di mana "
        "f_dense dikalibrasi terhadap rentang kosinus e5-small [0,72..0,90] dan f_entity mendeteksi entitas "
        "domain keamanan siber (CVE, BSSN, CSIRT, UU PDP, IMDSv2, FIDO2, ransomware, infostealer, dll.). Bobot "
        "w diperbarui melalui algoritma Reinforcement Learning tipe Contextual Bandit / REINFORCE setiap kali "
        "menerima sinyal reward R in {+1, -1} (baik dari episode evaluasi 5-Fold CV maupun tombol 👍/👎 di UI):"
    )
    doc.add_formula_box(
        "w_i <- clip( w_i + eta * R * (f_i - mean(f)),  0.05,  0.55 ) ;   w <- w / sum(w)",
        "(Persamaan 2)",
    )
    doc.add_body(
        "Sebelum generasi jawaban, OOD Guard mengevaluasi skor grounding murni (tanpa inflasi RRF pasca re-ranking), "
        "keberadaan sinyal domain keamanan siber, serta irisan token spesifik setelah menyaring kata umum/geografis "
        "(GENERIC_NON_DOMAIN_TERMS seperti 'indonesia', 'hari', 'berita', 'menu'). Jika kueri gagal melewati ambang "
        "grounding, sistem langsung mengembalikan respons penolakan terstruktur (mode='refused', citations=[])."
    )

    # ==================== BAGIAN III: METODOLOGI EKSPERIMEN ====================
    doc.add_heading1("III. METODOLOGI EKSPERIMEN")
    doc.add_heading2("A. Dataset Multi-Format dan Sinkronisasi Berita Berkelanjutan")
    doc.add_body(
        "Untuk memenuhi persyaratan domain pengetahuan spesifik (>= 20 dokumen, >= 15.000 kata, multi-format), "
        f"disusun korpus {ds['documents']} jurnal penelitian dan berita keamanan siber nasional (Indonesia) & internasional "
        "pada folder dataset/documents/ (dikemas siap unduh dalam Dataset_20_Jurnal_Keamanan_Siber_UAS.zip) dengan "
        "rincian pada Tabel 1. Selain korpus lokal tersebut, sistem dikonfigurasi dengan ENABLED_SOURCES=cyber-news "
        "yang secara otomatis menarik artikel terbaru dari 16 feed RSS nasional (7 media Indonesia) dan internasional "
        "(9 media keamanan siber global) setiap 6 jam."
    )

    fmt_counts = manifest["formats"]
    doc.add_table(
        headers=["Format File", "Jumlah Dok.", "Cakupan Konten 20 Jurnal Penelitian & Berita Keamanan Siber", "Kesesuaian UAS"],
        rows=[
            [".pdf", str(fmt_counts.get("pdf", 12)), "12 Jurnal PDF (J01-J12): Ransomware 3-2-1-1-0, Zero-Day CISA KEV, Phishing APK ID, Supply Chain CI/CD, Cloud SSRF IMDSv2, UU PDP & BSSN, CVE Kritis 2026, Sektor Kesehatan/OT, APT Telekomunikasi, Kubernetes, Monitoring BSSN, Fintech/QRIS", "Wajib (PDF Jurnal)"],
            [".docx", str(fmt_counts.get("docx", 4)), "4 Jurnal Word (J13-J16): Kebocoran Data Layanan Publik (IDOR/AES-256), DDoS Botnet IoT, Ancaman AI Deepfake & BEC, Malware Infostealer Lumma/ClickFix", "Wajib (Word)"],
            [".md", str(fmt_counts.get("md", 1)), "1 Jurnal Markdown (J17): Operasi SOC, Korelasi Log SIEM, Dwell Time, & Respons Insiden NIST SP 800-61", "Wajib (Markdown)"],
            [".txt", str(fmt_counts.get("txt", 1)), "1 Jurnal Teks (J18): Forensik Digital CSIRT (Chain of Custody), Pengamanan API/JWT, & Ketahanan SPBE/DRC", "Wajib (Teks)"],
            [".csv", str(fmt_counts.get("csv", 2)), "2 Dataset CSV (J19-J20): 15 Berita Insiden Nasional (ID-2026-01..15) & 15 Berita Internasional (INT-2026-01..15)", "Wajib (CSV)"],
            ["TOTAL KORPUS", f"{ds['documents']} Jurnal", f"{ds['total_words']:,} kata diekstrak ({ds['tokens_before_stopword']:,} token -> {ds['tokens_after_stopword']:,} token bersih bebas stopword) + 16 Live RSS Feeds", "Memenuhi (20 dok, >=15rb kata)"],
        ],
        col_widths_dxa=[1250, 1150, 5200, 2000],
        highlight_last=True,
        font_size_pt=8.3,
        aligns=["center", "center", "left", "left"],
    )

    doc.add_heading2("B. Skenario Pengujian 20 Pertanyaan Ground Truth dan Metrik Evaluasi")
    doc.add_body(
        "Pengujian kuantitatif dilakukan secara sistematis melalui skrip evaluate.py pada 20 pasang pertanyaan dan "
        "jawaban referensi (dataset/eval_questions.json dan dataset/qa_dataset_20.csv) yang dibagi menjadi tiga "
        "kelompok: (1) 10 pertanyaan faktual langsung (single-hop, Q01-Q10) untuk menguji presisi ekstraksi fakta "
        "spesifik; (2) 5 pertanyaan sintesis lintas dokumen (multi-hop, Q11-Q15) yang menuntut penggabungan informasi "
        "dari berita nasional dan internasional secara bersamaan; serta (3) 5 pertanyaan di luar konteks dokumen "
        "(out-of-domain / jebakan halusinasi, Q16-Q20) meliputi \"menu masakan hari ini?\", Piala Dunia FIFA 2022, "
        "presiden Indonesia sekarang, teorema Pythagoras, dan cara menanam cabai rawit."
    )
    doc.add_bullet("Recall@6 & Mean Reciprocal Rank (MRR): ", "Mengukur keberhasilan menemukan dokumen target dalam 6 potongan teratas serta posisi peringkat dokumen relevan pertama.")
    doc.add_bullet("Context Precision@6 (Average Precision): ", "Mengukur kepadatan dan ketepatan urutan potongan relevan pada top-6 (memberi penalti bila potongan tidak relevan berada di peringkat atas).")
    doc.add_bullet("Faithfulness (Kepatuhan Konteks / Anti-Halusinasi): ", "Proporsi klaim token jawaban yang didukung langsung oleh potongan konteks terambil (bernilai 1,0 apabila kueri OOD ditolak dengan benar dan 0,0 bila berhalusinasi).")
    doc.add_bullet("Answer Relevance & OOD Rejection Accuracy: ", "Menggabungkan kesamaan semantik Transformer (65%) dengan cakupan kata kunci inti ground truth (35%), serta persentase penolakan akurat pada 5 pertanyaan jebakan OOD.")

    # ==================== BAGIAN IV: HASIL EVALUASI & ANALISIS ERROR ====================
    doc.add_heading1("IV. HASIL EVALUASI KUANTITATIF, ANALISIS ABLASI, DAN ANALISIS ERROR")
    doc.add_heading2("A. Perbandingan Strategi Chunking (Fixed-Size vs. Recursive Heading-Aware)")
    doc.add_body(
        f"Eksperimen pertama membandingkan dua strategi chunking pada korpus identik ({ds['documents']} jurnal, chunk_size=900, "
        "overlap=120) menggunakan retriever Hybrid + Multi-Signal Re-ranking. Hasil pada Tabel 2 memperlihatkan "
        "trade-off nyata antara kepadatan potongan tetap dan koherensi semantik berbasis struktur heading."
    )

    doc.add_table(
        headers=["Strategi Chunking", "Chunks", "Avg Kar.", "Recall@6", "Ctx Prec", "MRR", "Faith.", "Ans Rel.", "OOD Rej."],
        rows=[
            [
                "Fixed-Size Chunking (Baseline)",
                str(ch_fix["chunks_created"]),
                _fmt_num_id(ch_fix["avg_chunk_chars"]),
                pct(ch_fix["recall_at_k"]),
                pct(ch_fix["context_precision"]),
                pct(ch_fix["mrr"]),
                pct(ch_fix["faithfulness"]),
                pct(ch_fix["answer_relevance"]),
                pct(ch_fix["ood_rejection_accuracy"]),
            ],
            [
                "Recursive Heading-Aware (Terpilih)",
                str(ch_rec["chunks_created"]),
                _fmt_num_id(ch_rec["avg_chunk_chars"]),
                pct(ch_rec["recall_at_k"]),
                pct(ch_rec["context_precision"]),
                pct(ch_rec["mrr"]),
                pct(ch_rec["faithfulness"]),
                pct(ch_rec["answer_relevance"]),
                pct(ch_rec["ood_rejection_accuracy"]),
            ],
        ],
        col_widths_dxa=[2650, 750, 820, 880, 900, 820, 860, 960, 960],
        highlight_last=True,
        font_size_pt=8.4,
        aligns=["left", "right", "right", "right", "right", "right", "right", "right", "right"],
    )
    doc.add_body(
        f"Pemotongan Fixed-Size menghasilkan potongan lebih panjang (rata-rata {_fmt_num_id(ch_fix['avg_chunk_chars'])} "
        f"karakter, {ch_fix['chunks_created']} chunks) dengan Context Precision {pct(ch_fix['context_precision'])}, "
        "tetapi kerap memutus paragraf di tengah kalimat. Sebaliknya, Recursive Heading-Aware memecah teks mengikuti "
        f"struktur heading dan batas paragraf (rata-rata {_fmt_num_id(ch_rec['avg_chunk_chars'])} karakter, "
        f"{ch_rec['chunks_created']} chunks) sehingga menghasilkan jawaban lebih koheren dan meningkatkan Answer Relevance "
        f"dari {pct(ch_fix['answer_relevance'])} menjadi {pct(ch_rec['answer_relevance'])} dengan Recall@6 100,0% dan "
        f"Faithfulness {pct(ch_rec['faithfulness'])}."
    )

    doc.add_heading2("B. Analisis Ablasi 6 Konfigurasi Sistem (Baseline vs. Hybrid RAG vs. RL)")
    doc.add_body(
        "Eksperimen kedua mengevaluasi kontribusi tiap komponen arsitektur melalui 6 konfigurasi ablasi pada indeks "
        "Recursive Heading-Aware. Khusus konfigurasi RL-Weighted Re-ranking, pelatihan bobot REINFORCE dijalankan "
        "menggunakan skema 5-Fold Cross-Validation untuk menjamin tidak adanya kebocoran data (data leakage). Hasil "
        "lengkap terangkum pada Tabel 3 dan divisualisasikan pada Gambar 2 serta Gambar 3."
    )

    ab_rows = []
    for row in ablation:
        ab_rows.append([
            row["config"],
            pct(row["recall_at_k"]),
            pct(row["single_hop_recall"]),
            pct(row["multi_hop_recall"]),
            pct(row["context_precision"]),
            pct(row["mrr"]),
            pct(row["faithfulness"]),
            pct(row["answer_relevance"]),
            pct(row["ood_rejection_accuracy"]),
        ])
    doc.add_table(
        headers=["Konfigurasi Sistem", "Rec@6", "1-Hop", "M-Hop", "CtxPrec", "MRR", "Faith.", "AnsRel", "OOD"],
        rows=ab_rows,
        col_widths_dxa=[3120, 760, 760, 760, 860, 760, 840, 860, 880],
        highlight_row_idx=5,
        font_size_pt=8.2,
        aligns=["left", "right", "right", "right", "right", "right", "right", "right", "right"],
    )

    doc.add_image(
        fig2,
        "Gambar 2. Grafik perbandingan performa 6 konfigurasi ablasi pada 20 pertanyaan ground truth. "
        "Seluruh varian RAG secara dramatis melampaui Baseline tanpa RAG pada Faithfulness, Recall, dan OOD Rejection.",
        width_inches=6.0,
    )
    doc.add_image(
        fig3,
        "Gambar 3. (A) Perbandingan metrik Fixed-Size vs Recursive Chunking; (B) Pergeseran bobot 5 fitur "
        "re-ranking sebelum (prior) dan sesudah pelatihan Reinforcement Learning REINFORCE (5-Fold CV).",
        width_inches=6.0,
    )

    doc.add_heading2("C. Ringkasan Hasil Pengujian 20 Pertanyaan Ground Truth (Q01–Q20)")
    doc.add_body(
        "Tabel 4 merangkum hasil eksekusi aktual seluruh 20 pertanyaan uji pada konfigurasi Hybrid + RL Re-ranking "
        "(tersimpan lengkap dalam evaluation/eval_results.csv dan evaluation/eval_results.json)."
    )

    type_map = {"single_hop": "Single-Hop", "multi_hop": "Multi-Hop", "out_of_domain": "Out-of-Domain"}
    q_rows = []
    for r in report["per_question_results"]:
        q_short = r["question"] if len(r["question"]) <= 74 else r["question"][:71].rstrip() + "..."
        q_rows.append([
            r["id"],
            type_map.get(r["type"], r["type"]),
            q_short,
            r["mode"],
            "PASS" if r["type"] == "out_of_domain" and r["ood_correct"] else pct(r["recall_at_k"]),
            "—" if r["type"] == "out_of_domain" else pct(r["context_precision"]),
            pct(r["faithfulness"]),
            pct(r["answer_relevance"]),
        ])
    doc.add_table(
        headers=["ID", "Kategori", "Ringkasan Pertanyaan Uji", "Mode", "Rec/OOD", "CtxPrec", "Faith.", "AnsRel"],
        rows=q_rows,
        col_widths_dxa=[560, 1180, 4120, 1020, 720, 680, 660, 660],
        font_size_pt=7.7,
        aligns=["center", "left", "left", "center", "right", "right", "right", "right"],
    )

    doc.add_heading2("D. Analisis Error dan Pembahasan Kritis (Level Magister)")
    doc.add_bullet(
        "Studi Kasus 1 — Anisotropi Kosinus & False Positive Kata Geografis pada Kueri Out-of-Domain: ",
        "Pada pengujian awal terhadap pertanyaan di luar domain seperti \"menu masakan hari ini?\" dan \"siapa "
        "presiden Indonesia sekarang?\", ditemukan dua akar masalah teknis: (a) ruang vektor multilingual-e5-small "
        "bersifat anisotropik sehingga kueri acak berbahasa Indonesia tetap menghasilkan kosinus mentah 0,79–0,82 "
        "terhadap dokumen berbahasa Indonesia; (b) kata geografis 'indonesia' sempat memicu kecocokan judul pada "
        "dokumen berita nasional ('Jurnal Tren Ransomware ... Indonesia') ditambah inflasi skor RRF pasca re-ranking. "
        "Perbaikan pada RLAdaptiveReranker.is_in_domain() — dengan menghitung skor grounding murni terpisah dari RRF "
        "dan menambahkan daftar saring GENERIC_NON_DOMAIN_TERMS — berhasil memisahkan skor kueri OOD (6%–23%) secara "
        "tegas dari kueri in-domain (77%–97%) dan membawa OOD Rejection Accuracy mencapai 100,0% tanpa false refusal.",
    )
    doc.add_bullet(
        "Studi Kasus 2 — Peningkatan Answer Relevance oleh RL REINFORCE & Trade-off Context Precision: ",
        "Pelatihan REINFORCE 5-Fold CV menggeser bobot fitur ke RRF (45,6%), Dense Vector (22,8%), dan Entity (22,4%) "
        "serta menekan Lexical (4,6%) dan Heading (4,6%). Pergeseran ini terbukti menaikkan Answer Relevance menjadi "
        f"{pct(rl_row['answer_relevance'])} — tertinggi di antara seluruh varian Hybrid (melampaui Hybrid RRF "
        f"{pct(ablation[3]['answer_relevance'])} dan Multi-Signal statis {pct(best_ms['answer_relevance'])}) — dengan "
        "Recall@6 100,0%, MRR 100,0%, dan Faithfulness 99,9%. Penurunan tipis Context Precision (98,4% -> 97,5%) "
        "terjadi karena ukuran fold yang kecil (12 kueri in-domain per fold) menekan bobot heading; pada operasional "
        "nyata, regularisasi prior (KL/L2) bersama umpan balik daring 👍/👎 di Dashboard direkomendasikan untuk menjaga keseimbangan.",
    )
    doc.add_bullet(
        "Studi Kasus 3 — Mengapa Hybrid Search Mengungguli Dense Vector Murni maupun BM25 Murni: ",
        f"Dense Vector murni kehilangan 1 hop pada pertanyaan multi-hop sehingga Recall@6 turun ke {pct(ablation[2]['recall_at_k'])}, "
        f"sedangkan BM25 murni memiliki Context Precision terendah ({pct(ablation[1]['context_precision'])}) dan Answer Relevance "
        f"terendah ({pct(ablation[1]['answer_relevance'])}). Penggabungan keduanya melalui Hybrid Search (RRF) dan RL Re-ranking "
        f"memulihkan Recall@6 menjadi 100,0% sekaligus mengangkat Answer Relevance ke {pct(rl_row['answer_relevance'])}.",
    )

    # ==================== BAGIAN V: ANTARMUKA & IMPLEMENTASI ====================
    doc.add_heading1("V. IMPLEMENTASI ANTARMUKA WEB DASHBOARD DAN DEMO TERMINAL")
    doc.add_body(
        "Aplikasi disajikan dalam dua antarmuka interaktif melalui entrypoint app.py untuk mendukung penggunaan "
        "operasional sekaligus keperluan demonstrasi proyek UAS:"
    )
    doc.add_bullet(
        "Web Dashboard Interaktif (FastAPI + HTML/CSS/JS — http://127.0.0.1:8000): ",
        "Terdiri atas dua tab utama. Tab 'Chat & Berita' menampilkan umpan berita keamanan siber nasional & "
        "internasional, tombol saran uji (1-Hop, Nasional UU PDP, Multi-Hop, dan Jebakan OOD), fitur unggah "
        "drag-and-drop multi-format (.pdf, .docx, .md, .txt, .csv), sakelar kontrol Strict Grounding & RL Re-ranking, "
        "kartu retrieved chunks lengkap dengan heading dan skor relevansi, serta tombol RL Feedback (👍 Relevan +1 / "
        "👎 Kurang Tepat -1) yang memanggil POST /api/feedback untuk memperbarui bobot RL secara real-time. Tab "
        "'Dashboard Evaluasi' memuat langsung hasil GET /api/evaluation berupa 6 kartu KPI, tabel perbandingan "
        "chunking, grafik bobot RL, tabel ablasi 6 konfigurasi, dan tabel 20 pertanyaan uji interaktif.",
    )
    doc.add_bullet(
        "Antarmuka Terminal Interaktif (python app.py --cli): ",
        "Menampilkan hasil tokenisasi prapemrosesan NLP, mode respons (llm/extractive/refused), skor kepercayaan, "
        "latensi (ms), serta daftar sumber referensi langsung di konsol.",
    )

    # ==================== BAGIAN VI: KESIMPULAN & SARAN ====================
    doc.add_heading1("VI. KESIMPULAN DAN SARAN PENGEMBANGAN")
    doc.add_heading2("A. Kesimpulan")
    doc.add_bullet(
        "1. Kesesuaian Arsitektur & Korpus Dinamis: ",
        "CyberGuard ID berhasil mengimplementasikan ekosistem RAG Python modular pada domain berita dan jurnal "
        f"keamanan siber nasional & internasional ({ds['documents']} dokumen jurnal multi-format sebesar {ds['total_words']:,} kata "
        "ditambah sinkronisasi otomatis 16 feed RSS yang telah menghimpun 120 artikel berita terkini, total 140 dokumen aktif).",
    )
    doc.add_bullet(
        "2. Keunggulan Recursive Chunking & Hybrid RL Re-ranking: ",
        f"Recursive Heading-Aware Chunking meningkatkan Answer Relevance ({pct(ch_fix['answer_relevance'])} -> "
        f"{pct(ch_rec['answer_relevance'])}) dibanding Fixed-Size. Konfigurasi Hybrid + RL Re-ranking (REINFORCE "
        f"5-Fold CV) meraih Recall@6 100,0%, MRR 100,0%, Faithfulness {pct(rl_row['faithfulness'])}, Answer Relevance "
        f"{pct(rl_row['answer_relevance'])}, dan OOD Rejection 100,0%.",
    )
    doc.add_bullet(
        "3. Efektivitas Anti-Halusinasi & Adaptasi RL: ",
        "Integrasi Strict Prompt Grounding dan OOD Guard terkalibrasi berhasil menolak 100% pertanyaan jebakan di "
        "luar domain, sementara modul RL REINFORCE membuka mekanisme pembelajaran preferensi relevansi berkelanjutan.",
    )

    doc.add_heading2("B. Saran Pengembangan")
    doc.add_bullet(
        "Neural Cross-Encoder & Query Decomposition: ",
        "Integrasi Cross-Encoder multibahasa (seperti BAAI/bge-reranker-v2-m3) dan pemecahan kueri multi-hop otomatis "
        "untuk meningkatkan akurasi sintesis saat korpus berita tumbuh hingga puluhan ribu artikel.",
    )
    doc.add_bullet(
        "Regularisasi Kebijakan RL & Indeks ANN Skala Besar: ",
        "Penambahan regularisasi KL/L2 pada pembaruan bobot REINFORCE serta pemanfaatan indeks HNSW pada pgvector "
        "atau FAISS guna menjaga latensi pencarian tetap sub-100 ms pada skala korpus masif.",
    )

    # ==================== DAFTAR PUSTAKA ====================
    doc.add_heading1("DAFTAR PUSTAKA")
    refs = [
        "[1] P. Lewis et al., \"Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,\" Advances in Neural Information Processing Systems (NeurIPS), vol. 33, pp. 9459–9474, 2020.",
        "[2] A. Vaswani et al., \"Attention Is All You Need,\" Advances in Neural Information Processing Systems (NeurIPS), vol. 30, pp. 5998–6008, 2017.",
        "[3] L. Wang, N. Yang, X. Huang, L. Yang, R. Majumder, and F. Wei, \"Multilingual E5 Text Embeddings: A Technical Report,\" arXiv preprint arXiv:2402.05672, 2024.",
        "[4] G. V. Cormack, C. L. A. Clarke, and S. Buettcher, \"Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods,\" Proc. 32nd Int. ACM SIGIR Conf., pp. 758–759, 2009.",
        "[5] R. J. Williams, \"Simple Statistical Gradient-Following Algorithms for Connectionist Reinforcement Learning,\" Machine Learning, vol. 8, no. 3, pp. 229–256, 1992.",
        "[6] S. Es, J. James, L. Espinosa-Anke, and S. Schockaert, \"RAGAS: Automated Evaluation of Retrieval Augmented Generation,\" Proc. EACL System Demonstrations, pp. 150–158, 2024.",
        "[7] Cybersecurity and Infrastructure Security Agency (CISA), \"Known Exploited Vulnerabilities (KEV) Catalog,\" U.S. Department of Homeland Security, 2026.",
        "[8] Pemerintah Republik Indonesia, \"Undang-Undang Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP),\" Lembaran Negara RI Tahun 2022, 2022.",
        "[9] National Institute of Standards and Technology (NIST), \"NIST Cybersecurity Framework (CSF) 2.0 & Computer Security Incident Handling Guide (SP 800-61),\" U.S. Dept. of Commerce, 2024.",
        "[10] Badan Siber dan Sandi Negara (BSSN), \"Laporan Monitoring Lanskap Keamanan Siber Indonesia & Pedoman Operasional CSIRT,\" Jakarta, 2025–2026.",
    ]
    for ref in refs:
        doc.add_p(ref, align="both", size_pt=8.8, color="1E293B", space_before=0, space_after=55, indent_left=220)

    doc.save(OUT_DOCX)
    print(f"BERHASIL membuat laporan Word IEEE: {OUT_DOCX} ({OUT_DOCX.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
