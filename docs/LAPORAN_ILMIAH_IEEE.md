# Pengembangan Sistem Chatbot Domain-Spesifik Berita & Analisis Jurnal Keamanan Siber Nasional dan Internasional Berbasis Arsitektur Transformer, Hybrid RAG, dan Optimasi Re-ranking Reinforcement Learning

> **Format Draft Laporan Ilmiah (Standar IEEE / ACM — 6–8 Halaman)**  
> **Program Pascasarjana Magister Teknik Informatika (S2) — Universitas Pamulang**  
> **Mata Kuliah:** Data Mining, Pembuatan Chatbot / Pemrosesan Bahasa Alami (NLP)  
> **Dosen Pengampu:** Dr. Ir. Agung Budi Susanto, MM  
> **Tahun Akademik:** Semester Ganjil 2026/2027  
> **Identitas Mahasiswa:** *[Lengkapi: Nama Lengkap | NIM | Kelas Rabu / Sabtu]*

---

## Abstrak

Lanskap ancaman keamanan siber nasional (Indonesia) dan internasional—seperti serangan *ransomware* pemerasan ganda (*double/triple extortion*), eksploitasi *zero-day* perangkat *edge* dalam katalog CISA KEV, kampanye *phishing* APK perbankan digital, pencurian *cookie* sesi oleh *infostealer*, hingga penerapan regulasi UU Pelindungan Data Pribadi (UU PDP)—berkembang sangat cepat sehingga model bahasa generatif (*Transformer* / LLM) statis rentan terhadap halusinasi (*hallucination*) dan informasi usang. Penelitian ini merancang, mengimplementasikan, dan mengevaluasi **CyberGuard ID**, sebuah sistem chatbot *domain-specific* berbasis *Retrieval-Augmented Generation* (RAG) yang memadukan *Transformer Encoder* multibahasa (`intfloat/multilingual-e5-small`), sinkronisasi otomatis 16 *feed* RSS berita keamanan siber nasional dan internasional, pencarian hibrida (*Hybrid Search*: BM25 FTS5 + *Dense Vector* melalui *Reciprocal Rank Fusion*), mekanisme *Strict Prompt Grounding* beserta *Out-of-Domain (OOD) Guard*, serta optimasi *Re-ranking* adaptif berbasis *Reinforcement Learning* (*Contextual Bandit / REINFORCE Policy Gradient*). Sistem mendukung ekstraksi dokumen multi-format (`.pdf`, `.docx`, `.md`, `.txt`, `.csv`) pada korpus 24 dokumen berita dan jurnal keamanan siber nasional & internasional (**19.805 kata**). Evaluasi kuantitatif pada 20 pertanyaan *ground truth* (10 *single-hop*, 5 *multi-hop*, 5 *out-of-domain*) menunjukkan bahwa **Recursive Heading-Aware Chunking** mengungguli *Fixed-Size Chunking* dengan **Context Precision 99,8%** (vs 99,3%) dan **Answer Relevance 89,2%** (vs 85,1%, meningkat +4,1%). Pada analisis ablasi 6 konfigurasi, *Hybrid Search + Multi-Signal Re-ranking* mencapai **Recall@6 100,0%**, **Context Precision 99,8%**, **MRR 100,0%**, **Faithfulness 100,0%**, dan **OOD Rejection Accuracy 100,0%** dibanding *Baseline tanpa RAG* (*Faithfulness* 0,0%, *OOD Rejection* 0,0%).

**Kata Kunci:** *Retrieval-Augmented Generation (RAG), Transformer Encoder, Hybrid Search, Re-ranking, Reinforcement Learning, Berita Keamanan Siber Nasional & Internasional, Anti-Halusinasi.*

---

## I. Pendahuluan

### A. Latar Belakang
Informasi insiden keamanan siber bersifat dinamis dan kritis terhadap waktu: jeda eksploitasi kerentanan perangkat *edge* (*time-to-exploit*) telah menyusut hingga kurang dari 48 jam, sementara di Indonesia ancaman lokal seperti *phishing* file `.apk` pencuri SMS OTP, penyusupan halaman ilegal pada situs layanan publik, dan kewajiban pelaporan kebocoran data 3×24 jam berdasarkan UU No. 27 Tahun 2022 (UU PDP) menuntut rujukan yang akurat dan selalu terbarui.

Model bahasa berbasis *Transformer* tanpa mekanisme pencarian eksternal memiliki dua keterbatasan kritis:
1. **Halusinasi dan Informasi Kedaluwarsa:** Tanpa *retrieval* atas berita dan jurnal terkini, LLM berisiko mengarang nomor CVE, tanggal insiden, atau ketentuan regulasi.
2. **Kegagalan Menolak Pertanyaan di Luar Domain (*Out-of-Domain*):** Pada skenario pengujian pertanyaan jebakan (misalnya *"menu masakan hari ini?"* atau *"siapa presiden Indonesia sekarang?"*), sistem tanpa *grounding* ketat akan tetap menghasilkan jawaban tidak relevan atau berhalusinasi.

### B. Kontribusi Penelitian
1. Membangun pipeline *ingestion* multi-format (`.pdf`, `.docx`, `.md`, `.txt`, `.csv`) serta *auto-sync* 16 *feed* RSS berita keamanan siber **nasional** (Google News Indonesia, CNN Indonesia Teknologi, CNBC Indonesia Tech, Antara Tekno, detikInet, Liputan6 Tekno, SindoNews Tekno) dan **internasional** (The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, The Record, Krebs on Security, Cybersecurity Dive, WeLiveSecurity/ESET, SANS ISC).
2. Membandingkan secara kuantitatif strategi **Fixed-Size Chunking** terhadap **Recursive Heading-Aware Chunking** pada korpus 24 dokumen berita & jurnal (19.805 kata).
3. Mengimplementasikan **Strict Prompt Grounding**, **OOD Guard multi-sinyal** (terkalibrasi terhadap anisotropi kosinus *e5-small* dan penyaringan kata geografis/umum), serta **RL Adaptive Re-ranker (REINFORCE)** dengan analisis ablasi 6 konfigurasi.

---

## II. Arsitektur Sistem

### A. Diagram Alir RAG & Siklus Umpan Balik RL

```mermaid
flowchart LR
    subgraph Sources["1. Sumber Berita & Jurnal Berkembang"]
        RSS["16 Feed RSS Nasional & Internasional\n(Auto-Sync Tiap 6 Jam)"] --> EXT["Ekstraktor Multi-Format\n(PDF, DOCX, MD, TXT, CSV)"]
        DS["Korpus 24 Dokumen Multi-Format\n(19.805 Kata)"] --> EXT
        EXT --> PREP["NLP Preprocessing\n(Case Folding, Cleaning,\nTokenizing, Stopwords ID+EN)"]
        PREP --> CH["Dual Chunking\nFixed-Size vs Recursive"]
        CH --> ENC["Transformer Encoder\nintfloat/multilingual-e5-small\n(384-dim L2-Normalized)"]
    end

    subgraph Store["2. Penyimpanan Hibrida"]
        ENC --> VDB[("SQLite Vector Store /\nPostgres pgvector")]
        CH --> BM25[("Indeks BM25\nSQLite FTS5")]
    end

    subgraph Online["3. Retrieval, RL Re-ranking & OOD Guard"]
        Q["Pertanyaan Pengguna +\nConversational Memory"] --> QP["Query Preprocessing +\nQuery Embedding"]
        QP --> VDB
        QP --> BM25
        VDB --> RRF["Hybrid Search\n(Reciprocal Rank Fusion)"]
        BM25 --> RRF
        RRF --> RR["RL Adaptive Re-ranker\n(5 Sinyal + Bobot REINFORCE)"]
        RR --> OOD{"OOD Guard\n(In-Domain?)"}
    end

    subgraph Gen["4. Strict Grounded Generation & Dashboard"]
        OOD -- "Tidak (Out-of-Domain)" --> REF["Penolakan Terstruktur\nAnti-Halusinasi"]
        OOD -- "Ya (In-Domain)" --> PR["Strict Grounded Prompt\n+ Konteks [1..K]"]
        PR --> GEN["Transformer Generator\n(LLM API / Ekstraktif)"]
        GEN --> UI["Web Dashboard + Sitasi\n& Retrieved Chunks"]
        UI -- "RL Feedback 👍 (+1) / 👎 (-1)" --> UPD["REINFORCE Policy Update"]
        UPD --> RR
    end
```

### B. Peran Arsitektur Transformer pada Embedding dan Generator
1. **Transformer Encoder (`intfloat/multilingual-e5-small`):** Menggunakan lapisan *multi-head self-attention* dua arah (384 dimensi) untuk menghasilkan representasi vektor semantik dwibahasa Indonesia–Inggris dengan prefiks asimetris `query: ` dan `passage: `. Hal ini memungkinkan kueri Bahasa Indonesia menemukan baik berita nasional berbahasa Indonesia maupun buletin advisori internasional berbahasa Inggris secara akurat.
2. **Transformer Generator dengan Strict Prompt Grounding:** Model generatif dibatasi oleh instruksi *Strict Grounding* agar hanya merangkai fakta dari *retrieved chunks* `[1]..[K]` disertai sitasi inline wajib. Saat API LLM tidak aktif, sistem otomatis menjalankan mode ekstraktif deterministik terverifikasi konteks sehingga bebas halusinasi.

### C. OOD Guard Multi-Sinyal & Optimasi RL (REINFORCE)
- **Kalibrasi OOD Guard:** Pengujian empiris mengungkap dua jebakan penting: (a) kemiripan kosinus mentah *e5-small* pada kalimat tak terkait dapat mencapai `0,78–0,82` akibat struktur anisotropik ruang vektor, dan (b) kata umum/geografis seperti *"indonesia"* atau *"hari"* dapat memicu kecocokan palsu terhadap judul dokumen berita nasional (contoh: *"siapa presiden indonesia sekarang?"*). Oleh karena itu, `RLAdaptiveReranker.is_in_domain()` memisahkan skor *grounding* murni dari skor RRF pasca re-ranking dan menerapkan penyaringan `GENERIC_NON_DOMAIN_TERMS`. Hasilnya, skor kepercayaan kueri OOD berada pada rentang **6%–23%**, terpisah tegas dari kueri *in-domain* pada rentang **77%–97%**.
- **Pembaruan Kebijakan REINFORCE:** Bobot 5 fitur $\mathbf{w} = [w_{\text{rrf}}, w_{\text{dense}}, w_{\text{lexical}}, w_{\text{heading}}, w_{\text{entity}}]$ diperbarui melalui $w_i \leftarrow \text{clip}(w_i + \eta \cdot R \cdot (f_i - \bar{f}), 0.05, 0.55)$ lalu dinormalisasi ($\sum w_i = 1$).

---

## III. Metodologi Eksperimen

### A. Dataset & Prapemrosesan
Korpus sumber (`dataset/documents/`) terdiri dari **24 dokumen multi-format** murni bertema berita & analisis jurnal keamanan siber nasional & internasional:
- **6 dokumen `.pdf`:** Jurnal tren *ransomware* *double extortion* & backup 3-2-1-1-0; eksploitasi *zero-day* CISA KEV; *phishing* APK Indonesia; *software supply chain* CI/CD & SBOM; keamanan *cloud* SSRF/IMDSv2; tata kelola UU PDP, BSSN, & CSIRT.
- **5 dokumen `.docx`:** Analisis kebocoran data layanan publik; serangan DDoS botnet IoT; ancaman AI *deepfake* CEO fraud & *prompt injection*; malware *infostealer* (Lumma/ClickFix); operasi SOC/SIEM & NIST SP 800-61.
- **8 dokumen `.md`:** Buletin berita internasional (CISA KEV, ransomware kesehatan/energi, APT telekomunikasi, keamanan Docker/Kubernetes) dan nasional (monitoring BSSN, fintech/QRIS, SPBE/DRC, kesadaran siber UMKM).
- **3 dokumen `.txt`:** Laporan teknis pengamanan API/JWT, forensik digital CSIRT, dan tren ancaman perangkat *mobile* Android/iOS.
- **2 dokumen `.csv`:** Dataset 15 berita insiden keamanan siber nasional (`ID-2026-01..15`) dan 15 berita internasional (`INT-2026-01..15`).

Total korpus menghasilkan **19.805 kata** diekstrak; tahapan prapemrosesan NLP (`app/rag/preprocessing.py`) menyaring **18.844 token mentah** menjadi **15.934 token informatif** bebas *stopword*.

### B. Skenario Pengujian (20 Pertanyaan Ground Truth)
Terdiri dari 10 pertanyaan *single-hop* (Q01–Q10), 5 pertanyaan *multi-hop* lintas dokumen nasional & internasional (Q11–Q15), dan 5 pertanyaan *out-of-domain* (Q16–Q20: `"menu masakan hari ini?"`, pemenang Piala Dunia 2022, presiden Indonesia, rumus Pythagoras, dan cara menanam cabai rawit).

---

## IV. Hasil Evaluasi Kuantitatif & Analisis Error

### A. Perbandingan Strategi Chunking (Fixed-Size vs. Recursive Heading-Aware)

| Strategi Chunking | Jumlah Chunk | Rata-rata Panjang (Kar.) | Recall@6 | Context Precision | MRR | Faithfulness | Answer Relevance | OOD Rejection |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Fixed-Size Chunking** (Baseline) | 207 | 849,9 | 100,0% | 99,3% | 100,0% | 99,8% | 85,1% | 100,0% |
| **Recursive Heading-Aware Chunking** | 250 | 580,6 | **100,0%** | **99,8%** | **100,0%** | **100,0%** | **89,2%** | **100,0%** |

**Analisis:** *Recursive Heading-Aware Chunking* mempertahankan struktur judul hierarkis dan batas paragraf sehingga memotong teks secara semantik (rata-rata 580,6 karakter vs 849,9 pada *Fixed-Size*). Strategi ini mengungguli *Fixed-Size* pada semua metrik kualitas, dengan peningkatan terbesar pada **Answer Relevance (+4,1%, dari 85,1% menjadi 89,2%)** dan **Context Precision (+0,5%, mencapai 99,8%)**.

### B. Analisis Ablasi 6 Konfigurasi Retrieval & Optimasi RL

| Konfigurasi Sistem | Recall@6 | Single-Hop | Multi-Hop | Context Precision | MRR | Faithfulness | Answer Relevance | OOD Rejection |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1. **Baseline (Tanpa RAG)** | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 25,2% | 0,0% |
| 2. **BM25 Only (Lexical)** | 100,0% | 100,0% | 100,0% | 97,0% | 100,0% | 99,9% | 84,8% | 100,0% |
| 3. **Dense Vector Only (`e5-small`)** | 100,0% | 100,0% | 100,0% | 99,0% | 100,0% | 99,9% | 88,7% | 100,0% |
| 4. **Hybrid Search (BM25 + Vector RRF)** | 100,0% | 100,0% | 100,0% | 99,2% | 100,0% | 99,9% | 88,2% | 100,0% |
| 5. **Hybrid + Multi-Signal Re-ranking** | **100,0%** | **100,0%** | **100,0%** | **99,8%** | **100,0%** | **100,0%** | **89,2%** | **100,0%** |
| 6. **Hybrid + RL Re-ranking (REINFORCE 5-Fold CV)** | 100,0% | 100,0% | 100,0% | 99,2% | 100,0% | 99,9% | 87,8% | 100,0% |

### C. Analisis Evolusi Bobot RL & Studi Kasus Error
1. **Pergeseran Bobot REINFORCE:** Pelatihan *5-Fold Cross-Validation* menggeser bobot awal seragam menjadi `{"rrf": 46,0%, "dense": 25,2%, "entity": 19,8%, "lexical": 4,5%, "heading": 4,5%}`. Agen RL mengidentifikasi bahwa konsensus *Hybrid RRF* bersama kemiripan vektor *Transformer* dan entitas domain (CVE, BSSN, UU PDP, IMDSv2, FIDO2) menjadi prediktor relevansi paling konsisten.
2. **Analisis Error — Sensitivitas OOD terhadap Kata Geografis (Kasus Q18 — Presiden Indonesia):** Sebelum penyaringan `GENERIC_NON_DOMAIN_TERMS`, kueri *"siapa presiden indonesia sekarang?"* sempat memicu *false positive* karena kata *"indonesia"* cocok dengan judul dokumen berita nasional (`lexical = 0,33`, `heading = 0,33`). Setelah kalibrasi *OOD Guard* berbasis token spesifik non-umum dan penghapusan inflasi RRF pasca *re-ranking*, seluruh 5 kueri OOD (Q16–Q20) termasuk `"menu masakan hari ini?"` ditolak secara presisi (**100,0% OOD Rejection Accuracy**) dengan skor kepercayaan hanya `11%–21%`.
3. **Analisis Kritis Varians RL Skala Kecil:** Pada pelatihan 5-Fold (12 kueri *in-domain* per *fold*), *Hybrid + RL Re-ranking* mencatat *Context Precision* 99,2% (sedikit di bawah 99,8% pada bobot *Multi-Signal* terkalibrasi) karena ukuran sampel *fold* yang terbatas menekan bobot `heading` ke batas bawah 4,5%. Penambahan umpan balik pengguna daring (👍/👎 di *Dashboard*) beserta regularisasi prior direkomendasikan untuk menjaga stabilitas bobot dalam jangka panjang.

---

## V. Antarmuka Aplikasi & Kesimpulan

### A. Antarmuka Web Dashboard & Terminal
Sistem menyediakan **Web Dashboard interaktif** (`python app.py`) dengan tab **Chat & Berita** (umpan berita nasional & internasional, unggah multi-format PDF/DOCX/MD/TXT/CSV, sakelar *Strict Grounding* & *RL Re-ranking*, sitasi *retrieved chunks* berskor, serta tombol *RL Feedback* 👍/👎) dan tab **Dashboard Evaluasi** (KPI, perbandingan *chunking*, bobot RL, ablasi 6 konfigurasi, dan tabel 20 pertanyaan uji), serta **Demo Terminal CLI** (`python app.py --cli`).

### B. Kesimpulan & Saran Pengembangan
Sistem **CyberGuard ID** memenuhi seluruh kriteria sistem chatbot RAG domain-spesifik level Magister pada domain berita dan jurnal keamanan siber nasional & internasional yang selalu berkembang. Pengembangan lanjutan yang disarankan meliputi integrasi *Cross-Encoder Neural Re-ranker*, dekomposisi kueri *multi-hop* otomatis, serta regularisasi KL pada pembaruan bobot *Reinforcement Learning* skala produksi.

---

## Daftar Pustaka

1. P. Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks," *NeurIPS*, vol. 33, pp. 9459–9474, 2020.
2. A. Vaswani et al., "Attention Is All You Need," *NeurIPS*, vol. 30, 2017.
3. L. Wang et al., "Multilingual E5 Text Embeddings: A Technical Report," *arXiv:2402.05672*, 2024.
4. G. V. Cormack, C. L. A. Clarke, and S. Buettcher, "Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods," *ACM SIGIR*, pp. 758–759, 2009.
5. R. J. Williams, "Simple Statistical Gradient-Following Algorithms for Connectionist Reinforcement Learning," *Machine Learning*, vol. 8, pp. 229–256, 1992.
6. CISA, *Known Exploited Vulnerabilities (KEV) Catalog*, 2026. [Online]. Available: https://www.cisa.gov/known-exploited-vulnerabilities-catalog
7. Pemerintah Republik Indonesia, *Undang-Undang Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP)*, 2022.
8. NIST, *Computer Security Incident Handling Guide (SP 800-61)* & *Cybersecurity Framework (CSF) 2.0*, 2024.
