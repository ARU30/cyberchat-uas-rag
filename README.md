# CyberGuard ID — Chatbot RAG Berita & Analisis Jurnal Keamanan Siber Nasional dan Internasional (UAS S2)

Chatbot **RAG (Retrieval-Augmented Generation)** domain-spesifik bertema **berita & analisis jurnal keamanan siber nasional (Indonesia) dan internasional yang selalu berkembang**. Sumber OWASP telah dihapus dari basis pengetahuan aktif dan diganti penuh dengan **16 feed RSS berita keamanan siber nasional & internasional (auto-sync tiap 6 jam)** serta **24 dokumen jurnal & arsip berita multi-format**.

## Kepatuhan Spesifikasi UAS (Deliverables & Fitur Utama)

| Komponen UAS | Implementasi di Proyek Ini | File / Lokasi |
|---|---|---|
| **Dataset Multi-Format (20 Jurnal, ≥15.000 kata)** | **20 Jurnal Penelitian** (`J01`–`J20`, **19.801 kata**) dalam **5 format**: 12 `.pdf`, 4 `.docx`, 1 `.md`, 1 `.txt`, 2 `.csv` + paket ZIP siap unduh | `dataset/documents/`, `dataset/Dataset_20_Jurnal_Keamanan_Siber_UAS.zip` |
| **Auto-Sync Berita Nasional & Internasional** | **16 feed RSS/Atom** (9 Internasional: The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, The Record, Krebs, Cybersecurity Dive, ESET, SANS ISC; 7 Nasional: Google News ID, CNN, CNBC, Antara, detikInet, Liputan6, SindoNews) tiap 6 jam | `app/sources/cyber_news_rss.py`, `app/rag/news.py` |
| **Dataset 20 Q&A Ground Truth** | 10 *single-hop*, 5 *multi-hop*, 5 *out-of-domain* termasuk `"menu masakan hari ini?"` (format `.json` & `.csv`) | `dataset/eval_questions.json`, `dataset/qa_dataset_20.csv` |
| **NLP Preprocessing** | Case folding, pembersihan markup HTML/MD, tokenisasi, stopword removal (ID + EN), Jaccard & lexical overlap | `app/rag/preprocessing.py` |
| **Ekstraksi Multi-Format** | PDF (`pypdf`), Word `.docx` (OOXML), TXT/MD, CSV terstruktur | `app/rag/extractors.py` |
| **Perbandingan 2 Strategi Chunking** | **Fixed-Size Chunking** vs **Recursive Heading-Aware Chunking** | `app/rag/chunker.py`, `ingest.py` |
| **Transformer Encoder + Vector DB** | `intfloat/multilingual-e5-small` (384-dim) + SQLite Vector Store & FTS5 (BM25) / Postgres pgvector | `app/rag/embeddings.py`, `app/rag/store.py` |
| **Strict Prompt Grounding & OOD Guard** | Prompt anti-halusinasi wajib sitasi `[n]` + penolakan akurat pertanyaan *out-of-domain* (`mode="refused"`, skor OOD 6–23% vs in-domain 77–97%) | `app/rag/generator.py`, `app/rag/reranker.py`, `app/rag/pipeline.py` |
| **Optimasi Lanjutan + Reinforcement Learning** | Hybrid Search (BM25 + Dense Vector RRF), Multi-Signal Re-ranking, **RL REINFORCE Policy Gradient** (umpan balik 👍/👎 & 5-Fold CV), Conversational Memory | `app/rag/ranking.py`, `app/rag/reranker.py` |
| **Evaluasi Kuantitatif & Analisis Ablasi** | Recall@6, Context Precision, MRR, Faithfulness, Answer Relevance, OOD Rejection + ablasi 6 konfigurasi | `evaluate.py`, `evaluation/eval_results.json`, `evaluation/eval_results.csv` |
| **Struktur Modul Wajib + Dashboard UI & CLI** | Web Dashboard interaktif (Chat + Berita + Upload multi-format + Tab Dashboard Evaluasi RAG & RL) + Demo Terminal CLI | `app.py`, `ingest.py`, `rag_pipeline.py`, `evaluate.py` |
| **Laporan Ilmiah IEEE & Panduan Video** | Draft Laporan Ilmiah Format IEEE/ACM (6–8 halaman) + Panduan Rekaman Demo ≤7 Menit | `docs/LAPORAN_ILMIAH_IEEE.md`, `docs/PANDUAN_VIDEO_DEMO.md` |

### Ringkasan Hasil Evaluasi Kuantitatif (`python evaluate.py`)

| Konfigurasi | Strategi Chunking | Recall@6 | Context Precision | MRR | Faithfulness | Answer Relevance | OOD Rejection |
|---|---|---:|---:|---:|---:|---:|---:|
| Baseline (Tanpa RAG) | — | 0,0% | 0,0% | 0,0% | 0,0% | 25,2% | 0,0% |
| BM25 Only | Recursive | 100,0% | 97,0% | 100,0% | 99,9% | 84,8% | 100,0% |
| Dense Vector Only (`e5-small`) | Recursive | 100,0% | 99,0% | 100,0% | 99,9% | 88,7% | 100,0% |
| Hybrid Search (BM25 + Vector RRF) | Recursive | 100,0% | 99,2% | 100,0% | 99,9% | 88,2% | 100,0% |
| Fixed-Size + Hybrid Re-ranking | Fixed-Size (207 chunks) | 100,0% | 99,3% | 100,0% | 99,8% | 85,1% | 100,0% |
| **Recursive + Hybrid Multi-Signal Re-ranking** | **Recursive (250 chunks)** | **100,0%** | **99,8%** | **100,0%** | **100,0%** | **89,2%** | **100,0%** |
| Hybrid + RL Re-ranking (REINFORCE 5-Fold CV) | Recursive | 100,0% | 99,2% | 100,0% | 99,9% | 87,8% | 100,0% |

### Perintah Cepat Menjalankan Proyek UAS

```bash
# 1. Ingestion dataset multi-format (pilih --strategy recursive atau fixed)
.venv/bin/python ingest.py --input-dir dataset/documents --strategy recursive

# 2. Jalankan Evaluasi 20 Q&A + Perbandingan Chunking + Analisis Ablasi
.venv/bin/python evaluate.py

# 3. Jalankan Web Dashboard (Chat & Berita + Tab Dashboard Evaluasi RAG & RL)
.venv/bin/python app.py --reload
# Buka http://127.0.0.1:8000

# 4. Jalankan Demo Percakapan Interaktif di Terminal (CLI)
.venv/bin/python app.py --cli
```

---

## Fitur Lengkap

- **Hybrid retrieval**: pencarian vektor (embedding multilingual) + pencarian kata kunci
  (SQLite FTS5/BM25 atau Postgres full-text search), digabung dengan Reciprocal Rank Fusion.
- **Dua mode penyimpanan**: SQLite untuk lokal, Postgres + pgvector untuk deployment
  serverless (Vercel). Pemilihan otomatis lewat `DATABASE_URL`.
- **Embedding fleksibel**: model lokal `multilingual-e5-small` untuk lokal, atau API
  OpenAI-compatible untuk Vercel tanpa dependensi ML berat.
- **Sitasi sumber**: setiap jawaban menyertakan potongan dokumen dan URL OWASP asli.
- **Dataset selalu diperbarui**: scheduler internal (default tiap 24 jam), sinkronisasi saat
  startup jika data sudah kedaluwarsa, dan trigger manual lewat CLI/API.
- **Sinkronisasi inkremental**: hanya dokumen yang berubah di-embed ulang (berbasis hash);
  dokumen yang dihapus dari sumber ikut dibersihkan.
- **LLM fleksibel**: semua endpoint yang kompatibel dengan OpenAI (DeepSeek, OpenAI, Groq,
  OpenRouter, Ollama, llama.cpp, vLLM, dsb.).
- **Mode ekstraktif**: tetap berfungsi tanpa API key LLM; jawaban dirangkai langsung dari
  dokumen + sitasi.
- **Jawaban Bahasa Indonesia**: saat LLM aktif, prompt mewajibkan jawaban Indonesia; pada
  mode ekstraktif lokal, kutipan OWASP berbahasa Inggris diterjemahkan otomatis secara
  lokal dengan MarianMT (`opus-mt-en-id`).
- **Web chat** ringan tanpa build tool, plus REST API dan dokumentasi OpenAPI otomatis.
- **Upload dokumen** pribadi (PDF/Markdown/TXT) untuk menambah basis pengetahuan.
- **Fokus defensif**: prompt menolak permintaan ofensif/ilegal dan mengarahkan ke mitigasi.

## Arsitektur

**Lokal (default):**

```
┌──────────────┐   HTTP/JSON   ┌────────────────────┐
│  Web chat    │──────────────▶│ FastAPI             │
│  (HTML/JS)   │◀──────────────│ /api/chat, /api/*   │
└──────────────┘               └─────────┬──────────┘
                                         │
                    ┌────────────────────┼─────────────────────┐
                    ▼                    ▼                     ▼
             Hybrid Retriever      Prompt builder         LLM API
             vektor + BM25         konteks + sitasi   (OpenAI-compatible)
                    │
                    ▼
           SQLite + FTS5
           (dokumen, chunk, embedding BLOB)
                    ▲
                    │ upsert inkremental
           Sync Manager ◀── APScheduler (24 jam)
                    ▲
                    │ tarik data
        OWASP Cheat Sheet Series (GitHub)
        OWASP Top 10 (repo resmi, versi terbaru)
```

**Vercel (serverless):**

```
Browser / CDN ──▶ Vercel Function (FastAPI)
                        │
          ┌─────────────┼──────────────┐
          ▼             ▼              ▼
   Postgres+pgvector  Embedding API  LLM API
   (Neon/Supabase)    (OpenAI-compat)
          ▲
          │ sinkronisasi inkremental
     Vercel Cron ──▶ /api/cron/sync (harian)
          ▲
          │ tarik data
        OWASP (GitHub)
```

**Stack lokal:** Python 3.12 · FastAPI · SQLite (FTS5) · sentence-transformers
(`intfloat/multilingual-e5-small`) · OpenAI Python SDK · APScheduler.

**Stack Vercel:** Python 3.12 · FastAPI · Postgres + pgvector · embedding API
(OpenAI-compatible) · Vercel Cron. Tanpa model ML lokal dan tanpa scheduler proses panjang.

## Mulai Cepat

Prasyarat: **Python 3.11–3.14** (proyek mem-pin Python 3.12 lewat `.python-version`),
[`uv`](https://docs.astral.sh/uv/), dan koneksi internet untuk unduhan model/dataset pertama
kali.

```bash
cd ~/cyberchat
uv sync --extra local

cp .env.example .env
# Edit .env:
#   - LLM_API_KEY (opsional; tanpa ini aplikasi memakai mode ekstraktif)
#   - ADMIN_TOKEN (wajib untuk endpoint admin)

# Sinkronisasi awal dataset OWASP (mengunduh model embedding ±470 MB pada run pertama)
uv run python -m app.cli sync

# Jalankan server
uv run uvicorn app.main:app --reload
```

> `--extra local` memasang model embedding/terjemahan dan `uvicorn`/APScheduler. Untuk
> deployment Vercel, dependensi berat tersebut tidak dipasang sama sekali.

Buka **http://127.0.0.1:8000**. Dokumentasi API: **http://127.0.0.1:8000/docs**.

Membuat token admin:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
# salin hasilnya ke ADMIN_TOKEN di .env
```

Contoh konfigurasi LLM di `.env`:

| Penyedia | `LLM_BASE_URL` | `LLM_MODEL` |
|---|---|---|
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| OpenRouter | `https://openrouter.ai/api/v1` | `vendor/model` |
| Ollama lokal | `http://localhost:11434/v1` | `qwen2.5:3b` (API key: `ollama`) |

> Di Mac M1 8 GB, generasi jawaban sebaiknya lewat API. Model embedding tetap berjalan lokal
> dan ringan.

## Konfigurasi

Semua variabel dibaca dari `.env` (lihat `.env.example`).

| Variabel | Default | Keterangan |
|---|---|---|
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | Endpoint OpenAI-compatible |
| `LLM_MODEL` | `deepseek-chat` | Nama model generasi |
| `LLM_API_KEY` | kosong | Kosong = mode ekstraktif |
| `LLM_TEMPERATURE` | `0.2` | Kreativitas jawaban |
| `LLM_MAX_TOKENS` | `1200` | Batas panjang jawaban |
| `EMBEDDING_MODEL` | `intfloat/multilingual-e5-small` | Model embedding lokal (mendukung Bahasa Indonesia) |
| `EMBEDDING_BATCH_SIZE` | `32` | Batch embedding |
| `EMBEDDING_DEVICE` | `auto` | `cpu`, `mps`, atau `auto` |
| `RETRIEVAL_TOP_K` | `6` | Jumlah potongan konteks untuk LLM |
| `RETRIEVAL_CANDIDATES` | `24` | Kandidat per metode sebelum fusi |
| `CHUNK_SIZE` | `900` | Ukuran maksimum potongan (karakter) |
| `CHUNK_OVERLAP` | `120` | Overlap saat memotong blok panjang |
| `TRANSLATE_TO_INDONESIAN` | `true` | Terjemahkan kutipan mode ekstraktif ke Bahasa Indonesia |
| `TRANSLATION_MODEL` | `Helsinki-NLP/opus-mt-en-id` | Model terjemahan lokal (MarianMT) |
| `TRANSLATION_MAX_CHARS` | `420` | Panjang maksimum segmen yang diterjemahkan sekali jalan |
| `SYNC_ENABLED` | `true` | Aktifkan scheduler |
| `SYNC_INTERVAL_HOURS` | `24` | Interval sinkronisasi otomatis |
| `SYNC_ON_STARTUP` | `true` | Sinkronkan saat startup jika sudah kedaluwarsa |
| `ENABLED_SOURCES` | `owasp-cheatsheets,owasp-top10,cyber-news` | Sumber yang diaktifkan |
| `NEWS_EXTRA_FEEDS` | _(kosong)_ | Feed berita tambahan `Nama\|URL\|nasional/internasional[\|filter]`, dipisah `;` |
| `GITHUB_TOKEN` | kosong | Opsional, menaikkan rate limit GitHub API |
| `ADMIN_TOKEN` | kosong | Token endpoint admin; kosong = admin dinonaktifkan |
| `DATABASE_URL` | kosong | Kosong = SQLite lokal; isi untuk Postgres + pgvector (Vercel) |
| `SERVERLESS_MODE` | `false` | Paksa mode serverless (terdeteksi otomatis di Vercel) |
| `EMBEDDING_PROVIDER` | `local` | `local` atau `openai` (API OpenAI-compatible) |
| `EMBEDDING_BASE_URL` | `https://api.openai.com/v1` | Endpoint embedding saat provider `openai` |
| `EMBEDDING_API_KEY` | kosong | API key embedding remote |
| `EMBEDDING_DIM` | `384` | Dimensi vektor; `text-embedding-3-small` = `1536` |
| `CRON_SECRET` | kosong | Bearer token untuk `/api/cron/sync`; kosong = cron ditolak |

**Penting:** `EMBEDDING_DIM` harus sama dengan dimensi model dan kolom `vector(N)` di
Postgres. Jika mengganti model dengan dimensi yang sama, jalankan `sync --force`. Jika
dimensinya berubah, gunakan database baru atau migrasi kolom vektor terlebih dahulu.

## Deploy ke Vercel

Mode Vercel tidak memakai SQLite, model embedding lokal, atau scheduler proses panjang.
Komponen yang dipakai: **Postgres + pgvector**, **API embedding OpenAI-compatible**,
**LLM API**, dan **Vercel Cron**.

### 1. Siapkan Postgres + pgvector

Gunakan Neon, Supabase, atau Vercel Postgres yang mendukung `pgvector`. Salin connection
string **pooler** (bukan direct) dan pastikan `sslmode=require`. Tempatkan database di
region yang dekat dengan fungsi (`sin1` / Singapura) untuk menekan latensi. Ekstensi
`vector` dibuat otomatis oleh aplikasi saat cold start; jika user database tidak boleh
membuat ekstensi, jalankan sekali secara manual:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

### 2. Siapkan embedding API

Vercel tidak memuat `sentence-transformers`. Gunakan endpoint embedding OpenAI-compatible:

```env
EMBEDDING_PROVIDER=openai
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_API_KEY=sk-...
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
```

Dimensi harus cocok dengan output API. Untuk model 1536 dimensi, gunakan `1536`; jangan
mencampur vektor dari model berbeda dalam satu database. Indeks HNSW pgvector dibuat
otomatis untuk dimensi ≤ 2000; dimensi lebih besar tetap bisa dipakai tetapi memakai
pencarian vektor eksak yang lebih lambat.

### 3. Isi environment di Vercel

Import repo ke Vercel (framework **FastAPI** terdeteksi otomatis dari `pyproject.toml`).
Tambahkan variabel dari `.env.vercel.example` di **Project Settings → Environment
Variables** untuk Production dan Preview. Minimal:

- `DATABASE_URL`
- `EMBEDDING_PROVIDER=openai`, `EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY`,
  `EMBEDDING_MODEL`, `EMBEDDING_DIM`
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`
- `TRANSLATE_TO_INDONESIAN=false`
- `ADMIN_TOKEN`, `CRON_SECRET`
- `SYNC_ENABLED=true` (jadwal cron diatur oleh `vercel.json`)

`requirements.txt` hanya berisi dependensi runtime; model ML lokal ada di extra `local`
pada `pyproject.toml` sehingga tidak ikut dipasang di Vercel.

`vercel.json` sudah mengatur `maxDuration: 300`, region `sin1`, dan cron harian
`/api/cron/sync` pukul 02:00 UTC. Di Vercel, Vercel Cron otomatis mengirim header
`Authorization: Bearer <CRON_SECRET>` bila variabel tersebut diset.

### 4. Seed basis pengetahuan pertama

Langkah pertama paling andal dijalankan dari mesin lokal langsung ke Postgres remote,
sebelum atau sesudah deploy:

```bash
export DATABASE_URL='postgresql://user:pass@host-pooler.example.com/db?sslmode=require'
export EMBEDDING_PROVIDER=openai
export EMBEDDING_BASE_URL='https://api.openai.com/v1'
export EMBEDDING_API_KEY='sk-...'
export EMBEDDING_MODEL='text-embedding-3-small'
export EMBEDDING_DIM=1536

uv sync --extra local
uv run python -m app.cli sync --force
uv run python -m app.cli stats
```

Variabel environment mengalahkan nilai di `.env`, jadi pengaturan lokal tidak perlu diubah.
Seed penuh ±5.200 chunk memerlukan beberapa menit; sinkronisasi harian berikutnya hanya
memproses dokumen yang berubah.

Alternatif tanpa mesin lokal: setelah deploy, panggil endpoint sinkronisasi admin. Di
serverless endpoint ini berjalan sinkron dan dibatasi `maxDuration` (300 detik di Hobby).
Jika waktu habis, jalankan ulang; sumber yang sudah selesai tidak diproses ulang, sedangkan
sumber yang terputus akan dimulai dari awal. Untuk seed penuh, cara paling andal tetap
menjalankannya dari mesin lokal.

```bash
curl -X POST https://PROYEK.vercel.app/api/admin/sync \
  -H "Content-Type: application/json" \
  -H "X-Admin-Token: TOKEN_ANDA" \
  -d '{"sources":["owasp-cheatsheets","owasp-top10"],"force":false}'
```

### 5. Verifikasi

```bash
curl https://PROYEK.vercel.app/api/health
curl https://PROYEK.vercel.app/api/stats
curl -X POST https://PROYEK.vercel.app/api/cron/sync \
  -H "Authorization: Bearer $CRON_SECRET"
```

`/api/health` harus menampilkan `"backend": "postgres"`, `"serverless": true`, dan jumlah
dokumen > 0. Chat tersedia di `/`.

### Batasan Vercel

- Upload dokumen dibatasi **4 MB** (batas body request Vercel); lokal 10 MB.
- Tidak ada filesystem persisten: jangan mengandalkan `data/` atau SQLite.
- Cron Hobby berjalan **sekali sehari**. Untuk interval lebih rapat, gunakan GitHub Actions
  yang memanggil `/api/cron/sync` dengan secret yang sama.
- Bundle fungsi dibatasi 500 MB. Dependensi ML lokal sengaja dipisah ke extra `local` dan
  folder `data/`, `tests/`, `.venv/` dikecualikan lewat `vercel.json`.

## Sumber Data & Pembaruan Otomatis

### Yang diambil

1. **OWASP Cheat Sheet Series** — daftar file diambil lewat GitHub Contents API, lalu isi
   Markdown-nya diunduh paralel dari `raw.githubusercontent.com`. Saat ini sekitar 140+
   panduan (SQL injection, XSS, autentikasi, kriptografi, dll.).
2. **OWASP Top 10** — mendeteksi edisi terbaru (folder tahun dengan minimal 8 kategori)
   langsung dari tree repo `OWASP/Top10`, lalu mengambil kategori A01–A10 dalam Bahasa
   Inggris. Jika API GitHub bermasalah, sistem memakai fallback edisi 2021.
3. **Berita keamanan siber nasional & internasional** (`cyber-news`) — feed RSS/Atom
   ditarik paralel tanpa API key, setiap artikel menjadi satu dokumen (dengan URL asli)
   yang di-chunk & di-embed ke basis RAG. Berita nasional dan internasional diseimbangkan
   secara bergantian; artikel yang sudah keluar dari feed dibersihkan saat sync berikutnya.

   | Cakupan | Sumber |
   |---|---|
   | Internasional | The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, The Record, Krebs on Security, Cybersecurity Dive, WeLiveSecurity (ESET), SANS Internet Storm Center |
   | Nasional | Google News Indonesia (kueri: keamanan siber, serangan siber, kebocoran data, peretasan, ransomware, BSSN), CNN Indonesia Teknologi, CNBC Indonesia Tech, Antara Tekno, detikInet, Liputan6 Tekno, SindoNews Tekno |

   Feed tekno umum media nasional difilter otomatis dengan kata kunci siber (mis. *peretasan,
   kebocoran data, ransomware, BSSN, phishing, UU PDP*). Feed tambahan bisa diisi lewat
   `NEWS_EXTRA_FEEDS`, contoh:
   `NEWS_EXTRA_FEEDS=Media A|https://contoh.id/rss|nasional|filter;Blog B|https://b.com/feed|internasional`.
URL sitasi untuk Cheat Sheets mengarah ke `cheatsheetseries.owasp.org`; untuk Top 10
mengarah ke file sumber resmi di GitHub (situs lama OWASP Top 10 sudah dimigrasi dan
sebagian tautannya 404).

### Kapan diperbarui

- **Otomatis tiap `SYNC_INTERVAL_HOURS`** (default 24 jam) selama server berjalan.
- **Saat startup** jika `last_sync_at` sudah lebih tua dari interval.
- **Manual** lewat CLI atau API admin.

```bash
# Sinkronkan semua sumber
uv run python -m app.cli sync

# Hanya satu sumber
uv run python -m app.cli sync --source owasp-top10

# Paksa reindex (mis. setelah mengubah CHUNK_SIZE atau model embedding)
uv run python -m app.cli sync --force

# Statistik basis pengetahuan
uv run python -m app.cli stats

# Cek status sinkronisasi saat server berjalan
curl http://127.0.0.1:8000/api/sync/status

# Trigger sinkronisasi lewat API (butuh ADMIN_TOKEN)
curl -X POST http://127.0.0.1:8000/api/admin/sync \
  -H "Content-Type: application/json" \
  -H "X-Admin-Token: TOKEN_ANDA" \
  -d '{"sources": ["owasp-cheatsheets", "owasp-top10"], "force": false}'
```

Mekanisme inkremental:

1. Setiap dokumen di-hash dengan SHA-256.
2. Hash dibandingkan dengan yang tersimpan; dokumen tidak berubah tidak di-embed ulang.
3. Dokumen yang hilang dari sumber dihapus dari indeks.
4. Setiap update dokumen mengganti seluruh chunk-nya secara atomik.

### Menambah sumber baru

Buat kelas turunan `BaseSource` di `app/sources/`, lalu daftarkan di
`app/sources/__init__.py`:

```python
from app.models import SourceDoc
from app.sources.base import BaseSource

class CisaKev(BaseSource):
    name = "cisa-kev"

    def fetch(self) -> list[SourceDoc]:
        # unduh JSON KEV, ubah tiap entri menjadi SourceDoc
        return [...]
```

```python
REGISTRY = {
    "owasp-cheatsheets": OwaspCheatSheets,
    "owasp-top10": OwaspTop10,
    "cisa-kev": CisaKev,
}
```

Tambahkan `cisa-kev` ke `ENABLED_SOURCES`, lalu jalankan sinkronisasi. Pola yang sama bisa
dipakai untuk NVD CVE, MITRE ATT&CK, RSS berita keamanan, atau CERT-ID.

### Upload dokumen sendiri

```bash
curl -X POST http://127.0.0.1:8000/api/admin/upload \
  -H "X-Admin-Token: TOKEN_ANDA" \
  -F "file=@/path/ke/panduan-keamanan.pdf"
```

Format: `.pdf`, `.md`, `.markdown`, `.txt`; maksimum 10 MB. Dokumen masuk dengan sumber
`upload` dan langsung bisa dicari.

## API

| Method | Endpoint | Keterangan |
|---|---|---|
| `POST` | `/api/chat` | `{"message": "...", "history": [...]}` → jawaban + sitasi |
| `GET` | `/api/stats` | Statistik dokumen, chunk, sumber, status sync |
| `GET` | `/api/health` | Health check |
| `GET` | `/api/sync/status` | Status/progress sinkronisasi |
| `GET` | `/api/documents` | Daftar dokumen (`?source=&limit=&offset=`) |
| `POST` | `/api/admin/sync` | Trigger sinkronisasi (header `X-Admin-Token`) |
| `GET/POST` | `/api/cron/sync` | Sinkronisasi terjadwal (Bearer `CRON_SECRET`) |
| `POST` | `/api/admin/upload` | Upload dokumen (header `X-Admin-Token`) |

Contoh chat:

```bash
curl -s http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Bagaimana cara mencegah SQL injection?"}' | python3 -m json.tool
```

Respons:

```json
{
  "answer": "Gunakan parameterized query / prepared statement ... [1]",
  "citations": [
    {
      "index": 1,
      "title": "SQL Injection Prevention Cheat Sheet",
      "url": "https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html",
      "source": "owasp-cheatsheets",
      "snippet": "Use prepared statements ..."
    }
  ],
  "mode": "llm",
  "latency_ms": 1840,
  "retrieved": 6
}
```

`mode` bernilai `llm`, `extractive` (tanpa API key), atau `fallback` (LLM gagal dihubungi).

## Cara Kerja RAG

1. **Ingest** — dokumen OWASP diunduh, dibersihkan, dan dipotong per heading Markdown
   (blok kode dijaga utuh).
2. **Embedding** — tiap chunk di-embed dengan `multilingual-e5-small` (prefix `passage:`)
   dan disimpan sebagai BLOB di SQLite. Di Vercel, embedding dihitung lewat API dan
   disimpan di `chunks.embedding vector(1536)` dengan indeks HNSW pgvector.
3. **Query** — pertanyaan pengguna di-embed (prefix `query:`), lalu:
   - cosine similarity terhadap semua vektor (SQLite) atau indeks HNSW pgvector (Vercel);
   - pencarian FTS5/BM25 (SQLite) atau Postgres full-text search `ts_rank_cd`;
   - hasil digabung dengan RRF, maksimal 2 chunk per dokumen.
4. **Generate** — konteks bernomor diberikan ke LLM dengan instruksi sitasi, kebijakan
   keamanan defensif, dan kewajiban menjawab dalam Bahasa Indonesia. Jika LLM tidak
   tersedia, jawaban disusun ekstraktif dari konteks; kutipan berbahasa Inggris
   diterjemahkan lokal dengan MarianMT (`opus-mt-en-id`) sambil mempertahankan kode dan URL.
5. **Tampilkan** — jawaban Markdown + kartu sumber yang bisa diklik.

## Struktur Proyek

```
cyberchat/
├── app/
│   ├── main.py              # FastAPI app + lifespan
│   ├── api.py               # endpoint REST
│   ├── config.py            # konfigurasi .env
│   ├── factory.py           # pilih SQLite/Postgres + embedding lokal/API
│   ├── db.py                # skema SQLite + FTS5
│   ├── pg.py                # skema Postgres + pgvector
│   ├── models.py            # model data/API
│   ├── sync.py              # sinkronisasi inkremental
│   ├── scheduler.py         # jadwal lokal (nonaktif di Vercel)
│   ├── cli.py               # perintah `cyberchat sync|stats`
│   ├── rag/
│   │   ├── chunker.py       # pemecahan Markdown
│   │   ├── embeddings.py    # model embedding lokal
│   │   ├── remote_embeddings.py # embedding API OpenAI-compatible
│   │   ├── ranking.py       # antarmuka hybrid retrieval + RRF
│   │   ├── store.py         # vector store SQLite
│   │   ├── pg_store.py      # vector store Postgres + pgvector
│   │   ├── generator.py     # prompt + LLM + mode ekstraktif
│   │   ├── translator.py    # terjemahan kutipan EN → ID (MarianMT)
│   │   └── pipeline.py      # orkestrasi chat
│   └── sources/
│       ├── base.py
│       ├── owasp_cheatsheets.py
│       └── owasp_top10.py
├── public/                  # UI chat statis (index.html + assets/)
├── tests/
├── data/                    # SQLite (dibuat otomatis, di-gitignore)
├── vercel.json              # maxDuration, region, cron
├── requirements.txt         # dependensi runtime Vercel (tanpa ML lokal)
├── .env.vercel.example      # contoh environment Vercel
├── pyproject.toml
├── .env.example
└── README.md
```

## Pengujian

```bash
uv run pytest
uv run ruff check .

# Tes integrasi Postgres + pgvector (opsional; gunakan database uji, bukan produksi)
TEST_DATABASE_URL='postgresql://user:pass@localhost:5432/cyberchat_test' \
  uv run pytest tests/test_pg_store.py
```

Tes mencakup pemotongan Markdown, penyimpanan/updating chunk, pencarian hybrid,
penghapusan dokumen, format sitasi, deteksi/terjemahan teks Inggris, otorisasi admin/cron,
dan integrasi Postgres+pgvector (dilewati bila `TEST_DATABASE_URL` tidak diset).

## Troubleshooting

| Masalah | Solusi |
|---|---|
| Model embedding gagal diunduh | Pastikan internet stabil; coba `EMBEDDING_DEVICE=cpu`; ulangi sinkronisasi. |
| Unduhan model macet di `xet-read-token` | Aplikasi sudah memaksa `HF_HUB_DISABLE_XET=1`; jalankan ulang sinkronisasi. Jika masih macet, unduh manual: `HF_HUB_DISABLE_XET=1 uv run hf download intfloat/multilingual-e5-small`. |
| Jawaban selalu "mode ekstraktif" | Isi `LLM_API_KEY`; pastikan `LLM_BASE_URL` dan `LLM_MODEL` benar. |
| Kutipan mode ekstraktif masih bahasa Inggris | Pastikan `TRANSLATE_TO_INDONESIAN=true` dan model `Helsinki-NLP/opus-mt-en-id` sudah terunduh; cek `translation_loaded` di `/api/health`. Model dimuat saat jawaban pertama. |
| Model terjemahan gagal diunduh | `HF_HUB_DISABLE_XET=1 uv run hf download Helsinki-NLP/opus-mt-en-id`, lalu restart server. |
| Jawaban pertama terasa lambat | Model embedding dan terjemahan dimuat malas (lazy); permintaan berikutnya jauh lebih cepat. Nonaktifkan terjemahan lewat `TRANSLATE_TO_INDONESIAN=false` bila tidak diperlukan. |
| HTTP 401 dari LLM | API key salah/kedaluwarsa atau base URL tidak cocok. |
| Basis pengetahuan kosong | Jalankan `uv run python -m app.cli sync`, cek `/api/sync/status`. |
| Sinkronisasi gagal karena rate limit GitHub | Set `GITHUB_TOKEN` di `.env` (naik ke 5000 req/jam). |
| Mengubah chunk size/model tapi hasil lama | Jalankan `uv run python -m app.cli sync --force`. |
| `uv` memilih Python 3.15/3.16 | Proyek mem-pin 3.12; jalankan `uv sync --python 3.12 --extra local`. |
| Database korup/locked | Hentikan server, hapus `data/cyberchat.sqlite3*`, sinkronkan ulang. |
| RAM penuh | Gunakan API untuk LLM; model embedding ±470 MB dan model terjemahan ±300 MB. |
| Vercel: `DATABASE_URL wajib diisi` | Isi `DATABASE_URL` Postgres di environment Vercel; redeploy. |
| Vercel: `EMBEDDING_PROVIDER=local tidak tersedia` | Set `EMBEDDING_PROVIDER=openai` dan lengkapi konfigurasi embedding API. |
| Vercel: `pgvector tidak tersedia` | Gunakan Postgres yang mendukung pgvector dan izinkan `CREATE EXTENSION vector`. |
| Vercel: `Dimensi embedding tidak cocok` | Samakan `EMBEDDING_DIM` dengan output model; pakai database baru atau reindex. |
| Vercel: build > 500 MB | Pastikan dependensi ML tidak masuk `dependencies`; cek `vercel.json` `excludeFiles`. |
| Vercel: sinkronisasi timeout | Seed awal lewat CLI lokal; cron berikutnya inkremental. Batas Hobby 300 detik. |
| Cron 401/403 | Set `CRON_SECRET` di Vercel dan redeploy; cron mengirim Bearer token otomatis. |

## Keamanan & Batasan

- Aplikasi ini berfokus pada **pertahanan**. Prompt sistem menolak permintaan ofensif,
  tetapi tidak ada filter yang sempurna; jangan mengandalkannya sebagai satu-satunya kontrol.
- Dokumen OWASP diperlakukan sebagai data, bukan instruksi. Meski begitu, **prompt injection**
  lewat dokumen tetap mungkin; lakukan review sebelum menambahkan sumber tidak tepercaya.
- Chat API tidak memiliki autentikasi agar mudah dipakai lokal. Untuk produksi, tambahkan
  autentikasi, rate limiting, HTTPS, dan batasi CORS.
- Jawaban LLM dapat keliru. Selalu verifikasi ke sumber resmi; daftar sitasi disediakan.
- Endpoint admin hanya aktif jika `ADMIN_TOKEN` diisi. Endpoint `/api/cron/sync` hanya aktif
  jika `CRON_SECRET` diisi dan membandingkan token secara constant-time.
- Di Vercel, sinkronisasi admin berjalan sinkron dan dapat memakan waktu hingga batas
  `maxDuration`. Jangan membagikan token admin/cron; gunakan secret yang berbeda.

## Pengembangan Lanjutan

- Streaming jawaban (SSE) dan riwayat percakapan persisten.
- Reranker cross-encoder untuk kualitas retrieval.
- Sumber tambahan: CISA KEV, NVD, MITRE ATT&CK, CERT-ID/BSSN.
- Autentikasi pengguna, kuota, dan observability.
- Docker Compose untuk deployment.

## Lisensi

MIT. Lihat [LICENSE](LICENSE).
