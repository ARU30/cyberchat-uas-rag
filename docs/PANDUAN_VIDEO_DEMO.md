# Panduan Rekaman Video Demo Proyek UAS (Maksimal 7 Menit)

Gunakan screen recorder (**Win + G** di Windows atau **Cmd + Shift + 5** / QuickTime di macOS) dan simpan hasil rekaman dalam format **`.mp4`** di dalam folder ZIP pengumpulan (`Folder Video`).

---

## Persiapan Sebelum Merekam (1 Menit)
1. Pastikan server lama sudah dihentikan (`Ctrl + C`), lalu jalankan server baru:
   ```bash
   .venv/bin/python app.py --reload
   ```
   Pastikan log startup menampilkan: `CyberGuard siap | backend=sqlite | dokumen=24 | strict_grounding=True`.
2. Buka browser ke **http://127.0.0.1:8000** (lakukan *hard refresh* `Cmd+Shift+R` / `Ctrl+Shift+R`).
3. Buka VS Code berdampingan untuk menampilkan struktur file proyek (`app.py`, `ingest.py`, `rag_pipeline.py`, `evaluate.py`, `dataset/`, `evaluation/`).

---

## Alur Presentasi Terstruktur (Target: 6 Menit 30 Detik)

### 1. Pembukaan & Identitas (0:00 – 0:45)
- Sebutkan **Nama, NIM, Kelas (Rabu/Sabtu)**, Mata Kuliah **Data Mining / Pembuatan Chatbot (NLP)**, dan Judul Proyek: **CyberGuard ID — Chatbot RAG Berita & Jurnal Keamanan Siber Nasional dan Internasional Berbasis Transformer, Hybrid Search, dan RL Re-ranking**.
- Jelaskan bahwa basis pengetahuan **100% berfokus pada berita & jurnal keamanan siber nasional (Indonesia: BSSN, CSIRT, UU PDP, CNN/CNBC/Antara/detikInet) dan internasional (The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, CISA KEV, SANS ISC)** yang tersinkronisasi otomatis tiap 6 jam.
- Tunjukkan folder di VS Code:
  - `dataset/documents/` (24 dokumen multi-format: 6 `.pdf`, 5 `.docx`, 8 `.md`, 3 `.txt`, 2 `.csv` — 19.805 kata)
  - `dataset/qa_dataset_20.csv` & `dataset/eval_questions.json` (20 Q&A ground truth)
  - `ingest.py`, `rag_pipeline.py`, `evaluate.py`, `app.py`, `requirements.txt`, `README.md`
  - `evaluation/eval_results.json` & `evaluation/eval_results.csv`

### 2. Penjelasan Arsitektur Kode (0:45 – 2:00)
- Tunjukkan singkat di VS Code:
  - `app/rag/preprocessing.py` (case folding, cleaning, tokenizing, stopword removal ID+EN).
  - `app/rag/extractors.py` (ekstraksi PDF, DOCX, TXT, MD, CSV).
  - `app/rag/chunker.py` (perbandingan dua strategi: `chunk_fixed_size` vs `chunk_markdown` recursive).
  - `app/rag/reranker.py` (5 sinyal + `RLAdaptiveReranker` REINFORCE + `is_in_domain` OOD Guard).
  - `app/rag/generator.py` (`STRICT_GROUNDED_SYSTEM_PROMPT` & `build_ood_refusal`).
  - `app/sources/cyber_news_rss.py` & `app/rag/news.py` (16 feed RSS nasional & internasional auto-sync).

### 3. Demonstrasi Query Langsung, Bukti Sitasi & Pertanyaan Jebakan (2:00 – 4:15)
Buka **http://127.0.0.1:8000** (Tab **Chat & Berita**):
1. **Uji Pertanyaan Single-Hop (Faktual Nasional / Internasional):**
   - Klik saran *"Ransomware & Backup 3-2-1-1-0"* atau *"UU PDP & BSSN Indonesia"*.
   - Tunjukkan badge **Strict Grounded RAG · RL Re-ranked**, sitasi `[1]`, `[2]`, kartu **Retrieved Chunks** dengan *heading* & skor relevansi.
   - Klik tombol **👍 Relevan (+1)** dan tunjukkan bobot RL di sidebar kiri berubah secara langsung.
2. **Uji Pertanyaan Multi-Hop (Sintesis Lintas Berita Nasional & Internasional):**
   - Klik saran *"Phishing APK vs Infostealer"* — tunjukkan sistem menggabungkan temuan berita Indonesia (phishing APK/SMS OTP) dengan berita internasional (Lumma Stealer/ClickFix) disertai sitasi lintas dokumen.
3. **Uji Pertanyaan Jebakan Out-of-Domain (Anti-Halusinasi):**
   - Klik saran *"Uji Jebakan Out-of-Domain"* (`"menu masakan hari ini?"`) atau ketik `"siapa presiden indonesia sekarang?"`.
   - Tunjukkan sistem **menolak menjawab dengan tegas** (`[Out-of-Domain · Di Luar Cakupan Basis Pengetahuan]` + badge kuning **`Out-of-Domain Ditolak · Anti-Halusinasi`**) tanpa halusinasi.
4. **Uji Unggah Dokumen Multi-Format:**
   - Klik ikon klip / *drag & drop* file `.pdf`, `.docx`, atau `.csv` dari `dataset/documents/`, lalu tunjukkan dokumen langsung diekstrak dan dianalisis.

### 4. Demonstrasi Dashboard Evaluasi Kuantitatif & Analisis Ablasi (4:15 – 5:45)
Klik tab **Dashboard Evaluasi**:
- Tunjukkan **6 Kartu KPI Utama** (`Recall@6`, `Context Precision`, `Faithfulness`, `Answer Relevance`, `OOD Rejection 100%`).
- Tunjukkan **Tabel 1 (Fixed-Size vs Recursive Chunking)**, **Panel 2 (Bobot RL REINFORCE)**, **Tabel 3 (Ablasi 6 Konfigurasi)**, dan **Tabel 4 (20 Pertanyaan Ground Truth)** dengan filter `Single-Hop`, `Multi-Hop`, `Out-of-Domain`.

### 5. Demo Terminal Singkat & Penutup (5:45 – 6:30)
- Jalankan 1 contoh cepat `python app.py --cli` (tunjukkan output preprocessing token + penolakan OOD) atau buka `evaluation/eval_results.csv`.
- Tutup presentasi dengan kesimpulan dan terima kasih.
