"""Generator dataset multi-format (PDF, DOCX, MD, TXT, CSV) & 20 Q&A ground truth
khusus domain Berita & Analisis Jurnal Keamanan Siber Nasional & Internasional (tanpa OWASP).

Menghasilkan:
- 24 dokumen sumber (6 PDF, 5 DOCX, 8 MD, 3 TXT, 2 CSV) dengan total > 17.000 kata
- 20 pasang pertanyaan & jawaban referensi (10 single-hop, 5 multi-hop, 5 out-of-domain)
- dataset/manifest.json, dataset/eval_questions.json, dataset/qa_dataset_20.csv
"""

from __future__ import annotations

import csv
import json
import textwrap
import xml.sax.saxutils as saxutils
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATASET_DIR = BASE_DIR / "dataset"
DOCS_DIR = DATASET_DIR / "documents"


def _pdf_escape(text: str) -> str:
    cleaned = text.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_simple_pdf(path: Path, title: str, body: str) -> None:
    """Tulis file PDF valid multi-halaman yang 100% dapat diekstrak oleh pypdf."""
    raw_lines: list[str] = [title, "=" * min(len(title), 74), ""]
    for para in body.splitlines():
        para = para.strip()
        if not para:
            raw_lines.append("")
            continue
        raw_lines.extend(textwrap.wrap(para, width=84) or [""])

    lines_per_page = 46
    pages_lines = [
        raw_lines[i : i + lines_per_page] for i in range(0, max(1, len(raw_lines)), lines_per_page)
    ]

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    page_obj_ids: list[int] = []
    for page_lines in pages_lines:
        stream_cmds = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
        for idx, line in enumerate(page_lines):
            escaped = _pdf_escape(line)
            stream_cmds.append(f"({escaped}) Tj" if idx == 0 else f"T* ({escaped}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        content_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = len(objects) + 1
        page_obj_ids.append(page_id)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("ascii")

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj_num, obj_body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(obj_body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    path.write_bytes(bytes(buf))


def write_simple_docx(path: Path, title: str, markdown_body: str) -> None:
    """Tulis file Word .docx OOXML valid yang dapat dibuka MS Word & diekstrak extract_docx_bytes."""
    paragraphs_xml: list[str] = []

    def add_p(text: str, style: str | None = None) -> None:
        esc = saxutils.escape(text)
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        paragraphs_xml.append(f"<w:p>{ppr}<w:r><w:t>{esc}</w:t></w:r></w:p>")

    add_p(title, style="Heading1")
    for raw_line in markdown_body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("### "):
            add_p(line[4:].strip(), style="Heading3")
        elif line.startswith("## "):
            add_p(line[3:].strip(), style="Heading2")
        elif line.startswith("# "):
            add_p(line[2:].strip(), style="Heading1")
        else:
            add_p(line)

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(paragraphs_xml)
        + "<w:sectPr/></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def _expand_article(
    *,
    region: str,
    topic: str,
    focus_summary: str,
    facts: list[str],
    timeline: list[str],
    mitigations: list[str],
    indicators: list[str],
    regulation_note: str,
) -> str:
    """Bangun naskah jurnal/laporan berita keamanan siber terstruktur (~720-850 kata)."""
    facts_block = "\n".join(f"- {item}" for item in facts)
    timeline_block = "\n".join(f"- {item}" for item in timeline)
    mitigation_block = "\n".join(f"- {item}" for item in mitigations)
    indicator_block = "\n".join(f"- {item}" for item in indicators)

    return f"""# {topic}

**Cakupan Wilayah:** Berita & Riset Keamanan Siber {region} | **Periode Kajian:** 2025-2026

## Abstrak
{focus_summary}

Kajian ini menghimpun perkembangan berita insiden keamanan siber {region.lower()}, pola taktik dan teknik penyerang (TTPs), indikator kompromi utama, serta panduan pertahanan praktis bagi tim operasi keamanan (SOC), tim tanggap insiden (CSIRT), pengelola infrastruktur teknologi informasi, dan masyarakat luas. Di tengah eskalasi ancaman digital yang berubah setiap pekan, pendekatan berbasis bukti laporan insiden menjadi landasan utama pengambilan keputusan mitigasi yang tepat sasaran.

## 1. Perkembangan Berita & Temuan Insiden Terkini
{facts_block}

Analisis lintas laporan media keamanan siber internasional (seperti The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, The Record, CISA, dan SANS ISC) serta pemantauan kanal berita teknologi dan keamanan siber nasional Indonesia (termasuk laporan BSSN, CSIRT sektoral, CNN Indonesia Teknologi, CNBC Indonesia Tech, Antara Tekno, dan detikInet) memperlihatkan bahwa pelaku ancaman semakin cepat mengadaptasi teknik eksploitasi lintas wilayah. Insiden yang mula-mula muncul di Amerika Utara atau Eropa lazimnya mulai terdeteksi menargetkan organisasi di Asia Tenggara dan Indonesia dalam hitungan hari hingga beberapa pekan setelah kode eksploitasi publik beredar.

## 2. Kronologi Tren & Dinamika Ancaman 2025-2026
{timeline_block}

Perubahan paling menonjol dalam siklus ancaman 2025-2026 adalah pemendekan jeda antara publikasi kerentanan hingga eksploitasi massal serta meningkatnya kolaborasi ekosistem kejahatan siber berbasis langganan (cybercrime-as-a-service). Penyerang tidak lagi membangun seluruh infrastruktur secara mandiri, melainkan menyewa akses awal dari initial access brokers (IAB), membeli log kredensial dari operator infostealer, lalu mengeksekusi serangan berdampak tinggi secara terotomatisasi.

## 3. Indikator Deteksi & Pemantauan SOC/SIEM
Tim operasi keamanan (SOC) dan administrator sistem disarankan membangun aturan deteksi dini berbasis indikator perilaku berikut:
{indicator_block}

Penerapan korelasi log terpusat pada platform SIEM yang dipadukan dengan telemetri endpoint detection and response (EDR/XDR) memungkinkan tim mendeteksi anomali pada tahap awal sebelum penyerang mencapai fase eksfiltrasi data atau perusakan layanan. Pengujian simulasi insiden (tabletop exercise) secara berkala membantu memastikan alur eskalasi antara tim teknis, manajemen risiko, divisi hukum, dan komunikasi publik berjalan tanpa hambatan.

## 4. Strategi Pertahanan & Langkah Mitigasi Defensif
Berdasarkan evaluasi insiden aktual sepanjang 2025-2026, langkah mitigasi prioritas yang direkomendasikan meliputi:
{mitigation_block}

## 5. Kepatuhan Regulasi, Tata Kelola, dan Kesimpulan
{regulation_note}

Sebagai kesimpulan, kesiapsiagaan menghadapi ancaman pada topik {topic} menuntut pemantauan berita kerentanan secara berkelanjutan, penerapan arsitektur pertahanan berlapis (defense-in-depth), disiplin pembaruan keamanan berbasis risiko, serta kolaborasi berbagi informasi ancaman antar-organisasi melalui CSIRT dan otoritas keamanan siber terkait.
"""


# 22 Dokumen Naratif/Jurnal/Laporan (6 PDF, 5 DOCX, 8 MD, 3 TXT) + 2 CSV = 24 Dokumen
NARRATIVE_SPECS: list[dict] = [
    # ---- 6 FILE PDF (Jurnal Penelitian & Laporan Tahunan) ----
    {
        "file": "jurnal_tren_ransomware_double_extortion_nasional_2025_2026.pdf",
        "format": "pdf",
        "region": "Nasional & Internasional",
        "topic": "Jurnal Analisis Tren Ransomware Pemerasan Ganda dan Strategi Backup 3-2-1-1-0 (2025-2026)",
        "focus_summary": (
            "Jurnal ini menganalisis eskalasi serangan ransomware modern yang bergeser dari enkripsi berkas "
            "konvensional menuju pemerasan ganda (double extortion) dan pemerasan tiga lapis (triple extortion) "
            "di Indonesia dan tingkat global, termasuk peran BSSN, strategi cadangan data immutable 3-2-1-1-0, "
            "serta kewajiban pelaporan insiden 3x24 jam sesuai UU Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP)."
        ),
        "facts": [
            "Kelompok ransomware-as-a-service (RaaS) seperti LockBit, RansomHub, Akira, dan Cl0p mendominasi pemberitaan insiden global sepanjang 2025-2026 dengan modus eksfiltrasi data sensitif sebelum mengenkripsi server.",
            "Pada teknik double extortion, korban diancam dua kali: sistem operasional dilumpuhkan melalui enkripsi dan data curian diancam akan dipublikasikan di situs kebocoran (leak site) jika tebusan tidak dibayar.",
            "Pada teknik triple extortion, pelaku turut menghubungi pelanggan, mitra bisnis, atau melakukan serangan DDoS terhadap situs korban guna memperbesar tekanan psikologis dan finansial.",
            "Di Indonesia, layanan publik, rumah sakit, sektor pendidikan, dan perusahaan swasta menghadapi risiko tinggi akibat port RDP terbuka ke internet publik serta akun VPN tanpa autentikasi multifaktor (MFA).",
            "Strategi cadangan data 3-2-1-1-0 terbukti menjadi penyelamat utama pemulihan: minimal 3 salinan data, pada 2 media penyimpanan berbeda, 1 salinan offsite, 1 salinan bersifat immutable/offline (air-gapped) yang kebal enkripsi, dan 0 galat pada uji pemulihan berkala.",
        ],
        "timeline": [
            "Kuartal I 2025: Gelombang serangan RaaS menargetkan server virtualisasi ESXi dan perangkat penyimpanan jaringan NAS yang belum ditambal.",
            "Kuartal III 2025: Peningkatan kasus eksfiltrasi data tanpa enkripsi (extortion-only) untuk mempercepat siklus pemerasan dan menghindari deteksi perilaku enkripsi massal.",
            "Semester I 2026: Penguatan pedoman respons insiden sektor publik Indonesia yang mewajibkan isolasi backup offline serta pelaporan kebocoran data maksimal 3x24 jam (72 jam) sesuai UU PDP.",
            "Semester II 2026: Pergeseran organisasi ke segmentasi Zero Trust dan pemantauan eksfiltrasi trafik keluar ke layanan cloud storage tidak resmi.",
        ],
        "indicators": [
            "Penghapusan Volume Shadow Copies (vssadmin delete shadows) atau penonaktifan layanan backup dan antivirus endpoint secara mendadak.",
            "Lonjakan trafik unggah (outbound upload) berukuran gigabita menuju layanan sinkronisasi cloud eksternal menggunakan alat seperti rclone di luar jam operasional.",
            "Aktivitas pemindaian jaringan internal (SMB/RDP lateral movement) dari satu host workstation menuju domain controller dan server basis data.",
            "Pembuatan akun administrator baru atau perubahan kebijakan Group Policy (GPO) secara tidak sah pada lingkungan Active Directory.",
        ],
        "mitigations": [
            "Terapkan strategi backup 3-2-1-1-0 dengan minimal satu salinan immutable atau air-gapped offline serta lakukan uji restorasi rutin setiap bulan.",
            "Tutup akses langsung RDP (port 3389) dan manajemen server dari internet publik; wajibkan akses melalui VPN dengan phishing-resistant MFA (FIDO2/WebAuthn).",
            "Terapkan segmentasi jaringan berbasis Zero Trust Architecture (ZTA) dan prinsip least privilege untuk membatasi pergerakan lateral penyerang.",
            "Jangan membayar uang tebusan karena tidak menjamin pemulihan data penuh maupun penghapusan salinan curian; laporkan insiden segera ke BSSN/CSIRT.",
        ],
        "regulation_note": (
            "Sesuai Undang-Undang Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP) Pasal 46, "
            "pengendali data pribadi wajib menyampaikan pemberitahuan tertulis paling lambat 3x24 jam (72 jam) "
            "sejak mengetahui terjadinya kegagalan pelindungan data kepada subjek data dan lembaga otoritas PDP."
        ),
    },
    {
        "file": "jurnal_eksploitasi_zero_day_perangkat_edge_internasional.pdf",
        "format": "pdf",
        "region": "Internasional",
        "topic": "Jurnal Eksploitasi Zero-Day Perangkat Edge, Katalog CISA KEV, dan Patching Berbasis Risiko",
        "focus_summary": (
            "Artikel ini mengkaji tren eksploitasi kerentanan zero-day pada perangkat jaringan tepi (edge devices) "
            "seperti VPN gateway, firewall, dan sistem Managed File Transfer (MFT) berdasarkan katalog CISA Known "
            "Exploited Vulnerabilities (KEV), di mana waktu menuju eksploitasi (time-to-exploit) menyusut di bawah 48 jam."
        ),
        "facts": [
            "Laporan intelijen ancaman global 2025-2026 mencatat bahwa lebih dari sepertiga akses awal intrusi korporasi berasal dari eksploitasi kerentanan perangkat edge seperti gateway VPN, firewall perimeter, load balancer, dan aplikasi MFT.",
            "Katalog CISA Known Exploited Vulnerabilities (KEV) menjadi rujukan utama internasional untuk memprioritaskan penambalan CVE yang telah terbukti dieksploitasi secara aktif di lapangan.",
            "Rata-rata time-to-exploit (jeda antara pengumuman CVE hingga serangan massal terotomatisasi) menyusut drastis hingga kurang dari 48 jam, bahkan beberapa kerentanan sudah dieksploitasi sebagai zero-day sebelum patch resmi dirilis.",
            "Perangkat edge sering menjadi titik buta keamanan (blind spot) karena sebagian besar tidak dapat dipasangi agen EDR konvensional sehingga webshell dan backdoor dapat bertahan lama tanpa terdeteksi.",
            "Kerentanan authentication bypass dan command injection pada antarmuka manajemen web yang terekspos ke internet menduduki porsi terbesar insiden kritis berperingkat CVSS 9.0 ke atas.",
        ],
        "timeline": [
            "Awal 2025: Gelombang eksploitasi zero-day pada perangkat SSL VPN dan appliance firewall mendorong CISA menerbitkan arahan darurat pemutusan antarmuka manajemen publik.",
            "Pertengahan 2025: Kelompok pemeras memanfaatkan kerentanan transfer file korporasi (MFT) untuk mengunduh jutaan arsip pelanggan secara massal dalam satu akhir pekan.",
            "2026: Adopsi Risk-Based Vulnerability Management (RBVM) yang memadukan skor CVSS, skor probabilitas eksploitasi EPSS, dan status CISA KEV sebagai standar prioritas patch 24-72 jam.",
        ],
        "indicators": [
            "Kemunculan file skrip baru atau modifikasi file konfigurasi pada partisi web appliance VPN/firewall di luar jadwal pemeliharaan.",
            "Permintaan HTTP POST anomali pada endpoint manajemen/login diikuti eksekusi proses shell dari layanan daemon web.",
            "Koneksi keluar (reverse shell / beacon) dari perangkat firewall atau gateway VPN menuju alamat IP asing yang tidak dikenal.",
            "Kegagalan verifikasi integritas firmware atau ketidakcocokan hash berkas sistem pada perangkat jaringan tepi.",
        ],
        "mitigations": [
            "Pantau katalog CISA KEV dan advisori vendor setiap hari; tetapkan SLA penambalan darurat maksimal 24-48 jam untuk kerentanan perangkat edge terekspos internet.",
            "Pisahkan sepenuhnya antarmuka administrasi (management plane) ke jaringan manajemen internal terisolasi dan jangan pernah mengeksposnya ke internet publik.",
            "Terapkan virtual patching sementara melalui WAF/IPS saat patch resmi vendor belum tersedia, disertai audit log retrospektif untuk mengecek indikasi kompromi sebelumnya.",
            "Lakukan rotasi seluruh kredensial, kunci API, dan sertifikat yang tersimpan di perangkat edge apabila terindikasi pernah terekspos celah zero-day.",
        ],
        "regulation_note": (
            "Organisasi infrastruktur informasi vital (IIV) di Indonesia maupun standar internasional NIST CSF 2.0 "
            "menempatkan manajemen kerentanan perangkat tepi dan pencatatan inventaris aset terekspos internet "
            "(Attack Surface Management) sebagai kewajiban tata kelola keamanan berkelanjutan."
        ),
    },
    {
        "file": "jurnal_serangan_phishing_apk_rekayasa_sosial_indonesia.pdf",
        "format": "pdf",
        "region": "Nasional (Indonesia)",
        "topic": "Jurnal Analisis Phishing Berkedok File APK, Rekayasa Sosial, dan Keamanan Perbankan Digital Indonesia",
        "focus_summary": (
            "Penelitian ini mengulas modus penipuan siber paling marak di Indonesia sepanjang 2025-2026, "
            "yakni penyebaran file Android Package Kit (APK) berbahaya berkedok undangan pernikahan, tagihan kurir, "
            "surat tilang elektronik (e-Tilang), dan dokumen pajak untuk menyadap SMS OTP serta membobol rekening mobile banking."
        ),
        "facts": [
            "Kampanye phishing APK di Indonesia memanfaatkan aplikasi pesan instan populer dengan menyamarkan berkas berbahaya sebagai foto resi pengiriman paket, undangan digital, formulir pembaruan tarif bank, atau dokumen pajak.",
            "Setelah korban mengizinkan pemasangan aplikasi dari sumber tidak dikenal (sideloading), malware APK meminta izin akses sensitif seperti READ_SMS, RECEIVE_SMS, dan Accessibility Service.",
            "Dengan izin pembacaan SMS tersebut, kode One-Time Password (OTP) perbankan dan dompet digital secara otomatis diteruskan diam-diam ke server Telegram atau bot command-and-control milik pelaku.",
            "Evolusi terbaru pada 2025-2026 mengombinasikan phishing APK dengan teknik screen overlay palsu dan eksploitasi layanan aksesibilitas Android untuk mengambil alih kendali layar jarak jauh (ATS / Automated Transfer System).",
            "CSIRT sektor keuangan dan otoritas perbankan Indonesia mendorong migrasi otorisasi transaksi dari SMS OTP menuju autentikasi dalam aplikasi (in-app approval) berbasis biometrik dan FIDO2/Passkey.",
        ],
        "timeline": [
            "2024-2025: Dominasi modus APK resi kurir dan undangan digital yang menyasar nasabah ritel di seluruh provinsi Indonesia.",
            "Akhir 2025: Muncul varian APK berkedok surat pemberitahuan pajak (e-Faktur/Coretax) dan tagihan BPJS/PLN yang menyasar pelaku usaha dan pegawai kantoran.",
            "2026: Peningkatan perlindungan Google Play Protect terhadap sideloading aplikasi berizin sensitif serta kampanye literasi digital nasional bersama BSSN, Komdigi, dan perbankan.",
        ],
        "indicators": [
            "File kiriman di pesan instan berekstensi `.apk` walaupun judul atau ikonnya menyerupai dokumen PDF atau gambar.",
            "Permintaan izin akses SMS, notifikasi, dan Accessibility Service oleh aplikasi yang tidak memiliki fungsi terkait pesan atau aksesibilitas.",
            "Munculnya notifikasi transaksi perbankan tidak dikenal atau ponsel terasa panas/melambat disertai penggunaan data latar belakang tinggi.",
            "Penerimaan tautan situs login tiruan (typosquatting) yang mendesak korban segera memasukkan PIN, kata sandi, atau kode OTP.",
        ],
        "mitigations": [
            "Jangan pernah mengunduh atau memasang file `.apk` yang dikirim melalui pesan instan; pastikan instalasi aplikasi hanya dari Google Play Store atau Apple App Store resmi.",
            "Nonaktifkan izin 'Install Unknown Apps' pada pengaturan Android dan aktifkan fitur keamanan Google Play Protect.",
            "Untuk penyedia layanan keuangan, gantilah SMS OTP dengan autentikasi kriptografis dalam aplikasi (biometrik, push token terikat perangkat, atau FIDO2/Passkey) dan deteksi anomali transaksi real-time.",
            "Jika terlanjur memasang APK mencurigakan, segera putuskan koneksi internet (aktifkan Mode Pesawat), hubungi call center bank untuk pemblokiran sementara, ganti seluruh kata sandi dari perangkat lain, dan lakukan factory reset.",
        ],
        "regulation_note": (
            "Penguatan edukasi nasabah dan kewajiban pengamanan transaksi elektronik mengacu pada Peraturan OJK "
            "tentang Ketahanan dan Keamanan Siber Bank Umum serta koordinasi pelaporan penipuan digital nasional."
        ),
    },
    {
        "file": "jurnal_ancaman_supply_chain_software_ci_cd_global.pdf",
        "format": "pdf",
        "region": "Internasional",
        "topic": "Jurnal Serangan Rantai Pasok Perangkat Lunak (Software Supply Chain) dan Keamanan Pipeline CI/CD",
        "focus_summary": (
            "Kajian ini menyoroti maraknya kompromi rantai pasok perangkat lunak internasional melalui penyusupan "
            "paket open-source (NPM, PyPI, RubyGems), pembajakan akun maintainer, pencurian token CI/CD GitHub Actions, "
            "serta penerapan Software Bill of Materials (SBOM) format CycloneDX dan SPDX."
        ),
        "facts": [
            "Penyerang global semakin gencar menargetkan ekosistem pengembang melalui serangan typosquatting, dependency confusion, dan pengambilalihan akun maintainer paket open-source populer via phishing.",
            "Versi paket berbahaya yang dirilis diam-diam biasanya menyisipkan skrip post-install untuk memanen environment variables, kunci cloud AWS/GCP, token npm/PyPI, dan secret pipeline CI/CD.",
            "Serangan kompromi pipeline build sangat berbahaya karena artefak hasil kompilasi yang telah ditandatangani secara resmi dapat terdistribusi otomatis ke ribuan organisasi pengguna hilir.",
            "Adopsi Software Bill of Materials (SBOM) dalam standar CycloneDX maupun SPDX memungkinkan organisasi memetakan seluruh komponen dan dependensi transitif secara instan ketika CVE baru diumumkan.",
            "Kerangka kerja SLSA (Supply-chain Levels for Software Artifacts) dan penandatanganan artefak dengan Sigstore/Cosign menjadi praktik unggulan industri global pada 2025-2026.",
        ],
        "timeline": [
            "2025: Sejumlah insiden pembajakan action CI/CD populer mengekspos rahasia repositori publik di log build dan memicu audit massal token akses.",
            "Awal 2026: Kampanye paket PyPI dan NPM palsu yang menyamar sebagai pustaka kecerdasan buatan (AI SDK) menyebarkan infostealer kepada pengembang.",
            "Pertengahan 2026: Regulasi pengadaan perangkat lunak pemerintah di AS dan Uni Eropa (EU Cyber Resilience Act) memperketat kewajiban penyertaan SBOM dan pelaporan kerentanan rantai pasok.",
        ],
        "indicators": [
            "Perubahan mendadak pada berkas lockfile atau penambahan skrip instalasi (preinstall/postinstall) yang mengakses domain eksternal mencurigakan.",
            "Permintaan jaringan keluar dari runner CI/CD menuju alamat IP atau webhook pihak ketiga yang tidak termasuk daftar putih build.",
            "Rilis versi patch paket pihak ketiga oleh akun maintainer baru tanpa riwayat kontribusi sebelumnya.",
            "Penggunaan token personal access (PAT) berumur panjang dengan hak akses penuh di dalam variabel build.",
        ],
        "mitigations": [
            "Gunakan lockfile dengan verifikasi hash integritas (commit pinning pada GitHub Actions menggunakan SHA penuh, bukan tag mutable seperti `@v1`).",
            "Terapkan pemindaian Software Composition Analysis (SCA) otomatis dan hasilkan SBOM (CycloneDX/SPDX) pada setiap rilis produksi.",
            "Ganti kredensial statis di CI/CD dengan federasi identitas jangka pendek berbasis OIDC (OpenID Connect) dan prinsip hak istimewa minimal.",
            "Wajibkan 2FA berbasis hardware key bagi seluruh maintainer repositori serta aktifkan secret scanning pre-commit untuk mencegah kebocoran API key.",
        ],
        "regulation_note": (
            "Penerapan SBOM, penandatanganan artefak digital, dan audit rantai pasok selaras dengan pedoman "
            "NIST SSDF (Secure Software Development Framework) dan EU Cyber Resilience Act."
        ),
    },
    {
        "file": "jurnal_keamanan_cloud_identitas_ssrf_internasional.pdf",
        "format": "pdf",
        "region": "Internasional",
        "topic": "Jurnal Keamanan Cloud, Eksploitasi SSRF Metadata (IMDSv2), dan Arsitektur Zero Trust",
        "focus_summary": (
            "Jurnal ini membahas ancaman utama infrastruktur cloud modern pada 2025-2026 meliputi kebocoran kredensial "
            "IAM, salah konfigurasi penyimpanan objek (S3/Blob), eksploitasi Server-Side Request Forgery (SSRF) "
            "terhadap layanan metadata instance cloud (169.254.169.254), serta mitigasi wajib IMDSv2 dan Zero Trust."
        ),
        "facts": [
            "Berita insiden cloud internasional menunjukkan bahwa salah konfigurasi hak akses identitas (IAM over-privileged) dan eksposur kunci akses di repositori kode masih menjadi penyebab tercepat pengambilalihan akun cloud.",
            "Serangan Server-Side Request Forgery (SSRF) pada fitur webhook, pratinjau tautan, atau konverter PDF sering dimanfaatkan untuk mengakses layanan metadata instance cloud pada alamat link-local 169.254.169.254 guna mencuri token IAM sementara.",
            "Migrasi wajib dari IMDSv1 ke IMDSv2 (yang mensyaratkan token sesi melalui permintaan HTTP PUT dan pembatasan hop jaringan) secara signifikan mematahkan mayoritas eksploitasi SSRF di cloud.",
            "Kebocoran bucket penyimpanan objek publik tanpa enkripsi dan tanpa kebijakan blokir akses publik (Block Public Access) berulang kali memicu bocornya arsip cadangan dan dokumen identitas pengguna.",
            "Penerapan Cloud Security Posture Management (CSPM) dan Cloud Detection and Response (CDR) mempercepat deteksi perubahan kebijakan IAM atau pembuatan mesin virtual kripto-mining (cryptojacking) secara tidak sah.",
        ],
        "timeline": [
            "2025: Peningkatan tajam insiden pencurian kredensial cloud dari file `.env` yang tidak sengaja terekspos pada server web maupun repositori publik.",
            "Awal 2026: Laporan insiden webhook cloud mengonfirmasi bahwa instance yang masih mengaktifkan IMDSv1 langsung dikompromikan dalam hitungan menit setelah celah SSRF ditemukan.",
            "Pertengahan 2026: Organisasi enterprise mengadopsi Zero Trust Cloud dengan kredensial jangka pendek, micro-segmentation, dan enkripsi kunci yang dikelola pelanggan (CMEK/KMS).",
        ],
        "indicators": [
            "Pemanggilan API cloud (seperti AWS STS GetCallerIdentity atau ListBuckets) dari alamat IP eksternal di luar rentang jaringan organisasi.",
            "Permintaan HTTP aplikasi menuju alamat IP privat (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16) atau alamat metadata 169.254.169.254.",
            "Pembuatan kunci akses IAM baru, eskalasi peran administrator, atau penonaktifan pencatatan audit cloud (CloudTrail/Audit Logs).",
            "Lonjakan pembuatan instance komputasi GPU secara tiba-tiba di wilayah (region) cloud yang jarang digunakan organisasi.",
        ],
        "mitigations": [
            "Wajibkan IMDSv2 di seluruh instance cloud dan blokir akses keluar aplikasi ke alamat link-local serta rentang IP internal menggunakan allow-list domain/IP ketat.",
            "Aktifkan Block Public Access pada seluruh penyimpanan objek, terapkan enkripsi data saat diam (AES-256) dan saat transit (TLS 1.3).",
            "Terapkan prinsip least privilege pada kebijakan IAM, hapus kredensial statis jangka panjang, dan wajibkan MFA bagi seluruh akun konsol cloud.",
            "Aktifkan logging audit cloud terpusat yang bersifat immutable serta peringatan otomatis CSPM untuk setiap salah konfigurasi kritis.",
        ],
        "regulation_note": (
            "Keamanan pemrosesan data di lingkungan cloud publik maupun hibrida wajib memenuhi persyaratan "
            "lokasi/transfer data lintas batas serta pengendalian akses sesuai ISO/IEC 27001, ISO/IEC 27017, dan UU PDP."
        ),
    },
    {
        "file": "jurnal_tata_kelola_uu_pdp_bssn_csirt_nasional.pdf",
        "format": "pdf",
        "region": "Nasional (Indonesia)",
        "topic": "Jurnal Tata Kelola Keamanan Siber Nasional: Implementasi UU PDP, Peran BSSN, dan Ekosistem CSIRT",
        "focus_summary": (
            "Artikel ini membahas perkembangan kebijakan dan regulasi keamanan siber nasional Indonesia pasca "
            "berlakunya penuh Undang-Undang Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP), peran "
            "Badan Siber dan Sandi Negara (BSSN), kewajiban penunjukan Data Protection Officer (DPO), serta koordinasi CSIRT."
        ),
        "facts": [
            "Undang-Undang Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP) telah memasuki masa berlaku penuh sejak Oktober 2024 dan menjadi tonggak utama akuntabilitas perlindungan data di Indonesia pada 2025-2026.",
            "UU PDP mengatur kewajiban pengendali data melaporkan insiden kebocoran data maksimal 3x24 jam (72 jam) serta ancaman sanksi administratif denda hingga maksimal 2 persen dari pendapatan tahunan atau penerimaan tahunan terhadap variabel pelanggaran.",
            "Selain sanksi administratif, UU PDP menetapkan sanksi pidana atas pengumpulan, pengungkapan, dan penggunaan data pribadi secara melawan hukum maupun pemalsuan data pribadi.",
            "Badan Siber dan Sandi Negara (BSSN) melalui National Cyber Security Operations Center (NCSOC) dan jaringan Computer Security Incident Response Team (CSIRT) sektoral/organisasi mengoordinasikan peringatan dini anomali trafik dan penanganan insiden nasional.",
            "Organisasi yang memproses data pribadi berskala besar atau bersifat spesifik (seperti data kesehatan, keuangan, dan biometrik) wajib menunjuk Pejabat Pelindungan Data Pribadi (Data Protection Officer / DPO) serta melaksanakan Data Protection Impact Assessment (DPIA).",
        ],
        "timeline": [
            "Oktober 2024: Berakhirnya masa transisi dua tahun UU PDP sehingga seluruh pengendali dan prosesor data wajib mematuhi ketentuan pelindungan data.",
            "2025: Perluasan pembentukan CSIRT pada kementerian, lembaga daerah, sektor keuangan, energi, transportasi, dan kesehatan yang terregister di BSSN.",
            "2026: Peningkatan audit kesiapan kepatuhan UU PDP, penyusunan peraturan turunan kelembagaan otoritas PDP, serta penguatan standar pengamanan Infrastruktur Informasi Vital (IIV).",
        ],
        "indicators": [
            "Ketiadaan inventaris pemetaan aliran data pribadi (Record of Processing Activities / RoPA) dan mekanisme persetujuan eksplisit pengguna.",
            "Tidak adanya prosedur tanggap insiden terdokumentasi yang mampu memenuhi tenggat notifikasi 3x24 jam.",
            "Penyimpanan data pribadi spesifik (NIK, rekam medis, data biometrik) tanpa enkripsi memadai dan tanpa pembatasan akses berbasis peran.",
            "Ketiadaan saluran pelaporan kerentanan (Vulnerability Disclosure Policy) atau kontak CSIRT resmi organisasi.",
        ],
        "mitigations": [
            "Lakukan pemetaan data pribadi menyeluruh (RoPA), terapkan prinsip data minimization, serta enkripsi kuat pada data sensitif baik saat transit maupun saat diam.",
            "Tunjuk Pejabat Pelindungan Data Pribadi (DPO) dan jalankan penilaian dampak pelindungan data (DPIA) sebelum meluncurkan layanan digital baru.",
            "Bentuk atau integrasikan tim tanggap insiden (CSIRT) internal dengan CSIRT sektoral/BSSN dan latih skenario pelaporan insiden 3x24 jam secara berkala.",
            "Terapkan standar manajemen keamanan informasi SNI ISO/IEC 27001 dan audit pengujian penetrasi berkala terhadap sistem elektronik publik.",
        ],
        "regulation_note": (
            "Rujukan hukum nasional utama mencakup UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi, "
            "UU ITE beserta perubahannya, PP No. 71 Tahun 2019 (PSTE), serta Perpres No. 82 Tahun 2022 tentang Pelindungan Infrastruktur Informasi Vital."
        ),
    },
    # ---- 5 FILE DOCX (Analisis Insiden & Kajian Keamanan Siber) ----
    {
        "file": "analisis_kebocoran_data_layanan_publik_indonesia.docx",
        "format": "docx",
        "region": "Nasional (Indonesia)",
        "topic": "Analisis Kasus Kebocoran Data Layanan Publik dan Sektor Kesehatan di Indonesia",
        "focus_summary": (
            "Dokumen ini menganalisis pola akar masalah kebocoran data pada layanan publik, lembaga pendidikan, "
            "dan fasilitas kesehatan di Indonesia, mulai dari kelemahan otorisasi API (IDOR), cadangan basis data "
            "yang terekspos, hingga langkah pengerasan arsitektur berbasis enkripsi AES-256-GCM dan audit akses."
        ),
        "facts": [
            "Pemberitaan kebocoran data di Indonesia sepanjang 2025-2026 kerap melibatkan kemunculan sampel basis data warga, pasien, atau pengguna aplikasi di forum bawah tanah (dark web).",
            "Investigasi forensik menunjukkan tiga penyebab teknis paling sering: (1) celah Broken Object Level Authorization (IDOR) pada API yang memungkinkan pengunduhan massal data profil, (2) akun administrator tanpa MFA dengan kata sandi lemah, dan (3) berkas dump SQL/backup yang tertinggal di direktori web publik.",
            "Dampak kebocoran data layanan publik tidak berhenti pada reputasi institusi, melainkan memicu gelombang lanjutan berupa penipuan phishing tertarget, penyalahgunaan identitas untuk pinjaman ilegal, dan pemerasan.",
            "Penerapan enkripsi basis data (at-rest AES-256-GCM), masking data pribadi pada lingkungan pengujian/staging, dan pemisahan kunci enkripsi di Hardware Security Module (HSM/KMS) meminimalkan dampak bila berkas cadangan bocor.",
        ],
        "timeline": [
            "2025: Sejumlah portal layanan daerah dan rumah sakit melakukan audit ulang pasca ditemukannya endpoint API tanpa autentikasi yang mengekspos data registrasi.",
            "2026: Penerapan standar audit keamanan aplikasi sebelum peluncuran sistem pemerintahan berbasis elektronik (SPBE) dan kewajiban pengujian keamanan berkala.",
        ],
        "indicators": [
            "Lonjakan permintaan GET berurutan terhadap ID numerik pengguna/pasien (scraping/enumeration) dari satu alamat IP atau bot terdistribusi.",
            "Aktivitas ekspor tabel basis data dalam jumlah baris sangat besar di luar jam pelaporan rutin.",
            "Terdeteksinya file `.sql`, `.bak`, `.zip`, atau `.env` yang dapat diakses langsung melalui URL publik.",
            "Login akun basis data dari alamat IP yang tidak termasuk daftar server aplikasi resmi.",
        ],
        "mitigations": [
            "Terapkan verifikasi kepemilikan dan otorisasi di sisi server pada setiap endpoint API, gunakan rate limiting ketat, dan hindari eksposur data sensitif yang tidak diperlukan.",
            "Enkripsi seluruh data sensitif saat diam dengan AES-256-GCM dan saat transit dengan TLS 1.3; gunakan data sintetis/anonim pada lingkungan pengembangan dan staging.",
            "Hapus seluruh berkas backup atau dump database dari direktori web publik dan nonaktifkan directory listing pada web server.",
            "Lakukan pemantauan kebocoran kredensial secara proaktif serta siapkan rencana respons insiden sesuai ketentuan UU PDP.",
        ],
        "regulation_note": (
            "Pengelola Sistem Elektronik lingkup publik wajib mematuhi PP No. 71 Tahun 2019, standar keamanan SPBE, "
            "dan ketentuan pelindungan data pribadi spesifik (termasuk data kesehatan) pada UU PDP."
        ),
    },
    {
        "file": "analisis_serangan_ddos_botnet_iot_internasional.docx",
        "format": "docx",
        "region": "Internasional & Nasional",
        "topic": "Analisis Gelombang Serangan DDoS Skala Terabit dan Eksploitasi Botnet Perangkat IoT",
        "focus_summary": (
            "Kajian ini mengulas eskalasi serangan Distributed Denial of Service (DDoS) hiper-volumetrik dan lapis "
            "aplikasi (HTTP/2 Rapid Reset & Layer 7 flood) yang digerakkan ratusan ribu perangkat IoT dan router "
            "rumah tangga terinfeksi botnet di tingkat internasional maupun menargetkan situs layanan di Indonesia."
        ),
        "facts": [
            "Laporan penyedia infrastruktur jaringan global (Cloudflare, Akamai, Netscout) sepanjang 2025-2026 mencatat rekor baru serangan DDoS hiper-volumetrik berdurasi singkat namun berintensitas puluhan juta permintaan per detik (RPS).",
            "Sumber utama lalu lintas serangan berasal dari botnet perangkat Internet of Things (IoT) seperti kamera CCTV, router SOHO, dan perangkat DVR yang memakai kata sandi bawaan pabrik atau firmware usang.",
            "Serangan DDoS kini kerap digunakan sebagai taktik pemerasan (Ransom DDoS / RDoS), pengalihan perhatian (smokescreen) saat penyerang melakukan intrusi diam-diam, maupun aksi hacktivism geopolitik.",
            "Di Indonesia, serangan DDoS sering menyasar portal layanan publik, situs e-commerce saat puncak promo, dan infrastruktur perbankan digital.",
        ],
        "timeline": [
            "2025: Lonjakan botnet berbasis varian Mirai yang mengeksploitasi router rumah tangga berumur lama untuk melancarkan banjir HTTP/2 dan UDP.",
            "2026: Pemanfaatan otomatisasi AI oleh operator botnet untuk meniru pola navigasi pengguna asli sehingga melewati aturan rate limiting statis yang sederhana.",
        ],
        "indicators": [
            "Lonjakan mendadak konsumsi bandwidth masuk, saturasi CPU/memori web server, atau penuhnya tabel koneksi (SYN flood) dalam hitungan detik.",
            "Peningkatan drastis permintaan HTTP terhadap halaman pencarian atau endpoint API berat dari ribuan alamat IP lintas negara dengan pola User-Agent seragam.",
            "Kenaikan persentase error HTTP 502, 503, dan 504 pada pemantauan ketersediaan layanan.",
        ],
        "mitigations": [
            "Tempatkan layanan publik di belakang Content Delivery Network (CDN) dan layanan mitigasi DDoS berbasis anycast dengan proteksi L3/L4 dan WAF L7.",
            "Terapkan rate limiting adaptif, caching halaman statis di edge, serta sembunyikan alamat IP asli (origin IP) server di balik firewall yang hanya menerima trafik dari CDN.",
            "Untuk pemilik perangkat IoT dan router: segera ubah kata sandi default, perbarui firmware rutin, nonaktifkan UPnP/Telnet dari internet, dan pisahkan perangkat IoT ke VLAN tersendiri.",
        ],
        "regulation_note": (
            "Keberlangsungan layanan digital kritis membutuhkan perencanaan kapasitas, SLA penyedia anti-DDoS, "
            "serta koordinasi mitigasi trafik hulu dengan ISP dan CSIRT nasional."
        ),
    },
    {
        "file": "analisis_ancaman_ai_deepfake_penipuan_finansial.docx",
        "format": "docx",
        "region": "Internasional & Nasional",
        "topic": "Analisis Ancaman AI Generatif: Deepfake CEO Fraud, Business Email Compromise, dan Prompt Injection",
        "focus_summary": (
            "Dokumen ini menelaah pemanfaatan kecerdasan buatan (AI) oleh pelaku kejahatan siber pada 2025-2026, "
            "termasuk penipuan suara/video deepfake (CEO fraud), email phishing hiper-personal (BEC), serta serangan "
            "indirect prompt injection terhadap aplikasi chatbot dan agen AI korporasi."
        ),
        "facts": [
            "Berita keamanan siber internasional melaporkan kasus kerugian jutaan dolar akibat penipuan panggilan video dan kloning suara (voice cloning) berbasis AI yang meniru direktur keuangan (CFO/CEO) untuk memerintahkan transfer dana mendesak.",
            "Pelaku Business Email Compromise (BEC) kini memanfaatkan LLM untuk menyusun email phishing dalam Bahasa Indonesia maupun Bahasa Inggris yang bebas kesalahan tata bahasa dan menyesuaikan gaya komunikasi internal perusahaan.",
            "Pada organisasi yang mengadopsi asisten AI berbasis RAG dan agen otonom, muncul ancaman Indirect Prompt Injection di mana dokumen eksternal (PDF/web/email) disisipi instruksi tersembunyi guna memanipulasi jawaban AI atau membocorkan data internal.",
            "Pencegahan penipuan berbasis deepfake menuntut verifikasi dua kanal (out-of-band verification) untuk setiap permintaan transfer dana atau perubahan rekening pemasok, tidak cukup hanya mengandalkan panggilan suara/video.",
        ],
        "timeline": [
            "2025: Kasus viral panggilan konferensi video multi-peserta tiruan deepfake di Asia Timur mendorong perusahaan multinasional memperketat SOP persetujuan transfer dana.",
            "2026: Publikasi panduan keamanan sistem AI dari NIST dan komunitas keamanan global menekankan isolasi data vs instruksi, strict grounding RAG, dan persetujuan manusia (human-in-the-loop) pada aksi sensitif agen AI.",
        ],
        "indicators": [
            "Permintaan transfer dana atau perubahan nomor rekening vendor yang bersifat sangat mendesak, rahasia, dan meminta melewati prosedur verifikasi standar.",
            "Artifak visual/audio halus pada panggilan video (sinkronisasi bibir tidak natural, jeda respons aneh, atau penolakan menjawab pertanyaan verifikasi spontan).",
            "Teks tersembunyi (warna putih, font mikro, komentar HTML) pada dokumen eksternal yang memerintahkan AI mengabaikan instruksi sistem sebelumnya.",
        ],
        "mitigations": [
            "Terapkan verifikasi out-of-band (menelepon balik nomor resmi yang tersimpan sebelumnya atau kata sandi kode internal) serta persetujuan ganda (dual authorization) untuk setiap transaksi finansial bernilai besar.",
            "Aktifkan autentikasi email penuh SPF, DKIM, dan DMARC dengan kebijakan p=reject untuk mencegah pemalsuan domain perusahaan pada serangan BEC.",
            "Pada aplikasi LLM/RAG: perlakukan seluruh dokumen eksternal sebagai data semata, aktifkan strict grounding dengan sitasi sumber, terapkan pembatasan hak akses tool (least privilege), dan audit keluaran sistem.",
        ],
        "regulation_note": (
            "Tata kelola risiko sistem AI mengacu pada NIST AI Risk Management Framework (AI RMF) serta etika "
            "pemanfaatan kecerdasan artifisial yang aman dan bertanggung jawab di sektor publik maupun swasta."
        ),
    },
    {
        "file": "analisis_malware_infostealer_pencurian_sesi_browser.docx",
        "format": "docx",
        "region": "Internasional & Nasional",
        "topic": "Analisis Malware Infostealer (Lumma, RedLine, Vidar) dan Pembajakan Cookie Sesi Pasca-MFA",
        "focus_summary": (
            "Kajian ini menganalisis ledakan infeksi malware pencuri informasi (infostealer) seperti Lumma Stealer, "
            "RedLine, Vidar, dan StealC yang mencuri kata sandi tersimpan di browser, dompet kripto, serta cookie sesi "
            "aktif untuk membajak akun cloud dan korporasi meskipun akun tersebut sudah mengaktifkan MFA."
        ),
        "facts": [
            "Malware infostealer menjadi pemicu utama pasar kredensial curian (stealer logs) sepanjang 2025-2026, disebarkan melalui iklan pencarian palsu (malvertising), perangkat lunak bajakan (cracked software), serta kampanye CAPTCHA palsu (ClickFix).",
            "Teknik ClickFix menipu korban agar menyalin dan menjalankan perintah PowerShell berbahaya melalui dialog Windows Run (Win+R) dengan dalih verifikasi browser atau perbaikan galat dokumen.",
            "Infostealer tidak hanya mencuri kata sandi tersimpan, tetapi juga mengambil file cookie sesi aktif (session token) dari browser sehingga pelaku dapat masuk ke akun Gmail, Microsoft 365, VPN, atau portal perusahaan tanpa perlu melewati tantangan MFA lagi (session hijacking).",
            "Data curian tersebut dijual murah di pasar bawah tanah kepada operator ransomware dan initial access brokers dalam hitungan jam setelah infeksi terjadi.",
        ],
        "timeline": [
            "2025: Lonjakan tajam infeksi Lumma Stealer dan taktik rekayasa sosial ClickFix yang menargetkan pengguna Windows dan macOS (melalui varian Atomic/AMOS Stealer).",
            "2026: Browser modern mulai mengadopsi App-Bound Encryption dan Device Bound Session Credentials (DBSC) untuk mengikat cookie sesi secara kriptografis pada perangkat fisik pengguna.",
        ],
        "indicators": [
            "Eksekusi perintah PowerShell/mshta/curl yang disalin dari clipboard (indikasi serangan ClickFix) menuju skrip jarak jauh.",
            "Akses proses tidak dikenal terhadap direktori profil browser (`Login Data`, `Cookies`, `Local State`) di luar proses browser resmi.",
            "Penggunaan cookie sesi yang sama dari dua alamat IP atau negara berbeda secara bersamaan (impossible travel).",
        ],
        "mitigations": [
            "Larang keras penggunaan perangkat lunak bajakan/crack pada perangkat kerja; edukasi pengguna agar tidak pernah menempelkan perintah ke jendela Run/Terminal dari situs web.",
            "Terapkan kebijakan sesi berumur pendek, cabut seluruh sesi aktif (revoke active sessions) saat terjadi indikasi kompromi, dan aktifkan pengikatan sesi perangkat (token binding / Conditional Access).",
            "Gunakan password manager korporasi terenkripsi dibanding penyimpanan teks browser standar, serta terapkan atribut cookie HttpOnly, Secure, dan SameSite pada aplikasi web.",
            "Pasang EDR dengan deteksi akses berkas kredensial browser serta blokir eksekusi skrip PowerShell tidak tertandatangani melalui Constrained Language Mode.",
        ],
        "regulation_note": (
            "Pengendalian manajemen identitas dan perangkat endpoint menjadi elemen kunci standar keamanan "
            "akses jarak jauh (Zero Trust Device Posture) untuk mencegah akses tidak sah pada sistem elektronik."
        ),
    },
    {
        "file": "analisis_soc_siem_deteksi_insiden_dwell_time.docx",
        "format": "docx",
        "region": "Internasional & Nasional",
        "topic": "Analisis Operasi SOC, Korelasi Log SIEM, Pengurangan Dwell Time, dan Respons Insiden NIST SP 800-61",
        "focus_summary": (
            "Dokumen ini mengkaji peran Security Operations Center (SOC), platform SIEM, dan EDR/XDR dalam menekan "
            "waktu deteksi serangan (dwell time), aturan pencatatan log keamanan yang bersih dari data rahasia, "
            "serta siklus penanganan insiden berdasarkan kerangka NIST SP 800-61."
        ),
        "facts": [
            "Laporan pemantauan insiden keamanan siber menunjukkan bahwa organisasi tanpa korelasi log terpusat di SIEM memiliki rata-rata dwell time (lamanya penyerang berada di dalam jaringan sebelum terdeteksi) melampaui 30 hari.",
            "Sebaliknya, organisasi yang mengintegrasikan log autentikasi, firewall, DNS, cloud audit, dan telemetri EDR ke dalam SIEM modern mampu menekan waktu deteksi ke kisaran jam hingga kurang dari satu hari.",
            "Peristiwa keamanan wajib dicatat meliputi: kegagalan dan keberhasilan login, kegagalan otorisasi/kontrol akses, perubahan hak istimewa akun, perubahan aturan firewall, serta aktivitas eksekusi proses mencurigakan.",
            "Data sensitif yang DILARANG keras dicatat di dalam log meliputi: kata sandi plaintext, session ID aktif, token API/JWT, kunci privat kriptografi, serta nomor kartu pembayaran tanpa penyamaran (masking).",
            "Kerangka kerja respons insiden internasional NIST SP 800-61 membagi siklus penanganan ke dalam empat fase utama: (1) Preparation, (2) Detection & Analysis, (3) Containment, Eradication & Recovery, dan (4) Post-Incident Activity (Lessons Learned).",
        ],
        "timeline": [
            "2025: Pergeseran tim SOC dari sekadar pengumpulan log pasif menuju deteksi berbasis perilaku (MITRE ATT&CK mapping) dan otomatisasi SOAR untuk isolasi host cepat.",
            "2026: Pemanfaatan asisten AI defensif di SOC untuk mempercepat triase peringatan (alert triage), perangkuman kronologi insiden, dan penyusunan laporan forensik awal.",
        ],
        "indicators": [
            "Lonjakan kegagalan autentikasi berulang (brute force / password spraying) yang diikuti satu keberhasilan login dari alamat IP asing.",
            "Terhentinya pengiriman log secara tiba-tiba dari server kritis (indikasi upaya penyerang mematikan agen logging atau menghapus jejak).",
            "Pola kueri DNS berkala dengan subdomain acak panjang (indikasi DNS tunneling untuk eksfiltrasi data atau kanal C2).",
        ],
        "mitigations": [
            "Pusatkan seluruh log keamanan ke server SIEM terpisah yang bersifat append-only (tamper-evident) dengan retensi minimal 90-365 hari sesuai kebutuhan audit.",
            "Sanitasi karakter kontrol (CRLF) dan gunakan format log terstruktur JSON untuk mencegah serangan Log Injection.",
            "Susun playbook respons insiden NIST SP 800-61 untuk skenario utama (ransomware, kebocoran data, phishing/kompromi akun, DDoS) dan latih tim secara berkala.",
            "Lakukan pemetaan aturan deteksi SIEM terhadap matriks MITRE ATT&CK agar celah visibilitas terukur secara objektif.",
        ],
        "regulation_note": (
            "Pencatatan jejak audit (audit trail) yang andal merupakan syarat wajib pembuktian forensik digital "
            "dan pelaporan insiden siber kepada regulator maupun aparat penegak hukum."
        ),
    },
    # ---- 8 FILE MARKDOWN (Buletin Berita Nasional & Internasional per Topik) ----
    {
        "file": "berita_internasional_cisa_kev_cve_kritis_2026.md",
        "format": "md",
        "region": "Internasional",
        "topic": "Buletin Berita Internasional: Pembaruan Katalog CISA KEV dan CVE Kritis yang Aktif Dieksploitasi 2026",
        "focus_summary": (
            "Rangkuman berita keamanan siber internasional mengenai kerentanan kritis (CVE) terbaru yang masuk daftar "
            "CISA KEV sepanjang 2025-2026, meliputi celah eksekusi kode jarak jauh (RCE), bypass autentikasi perangkat "
            "jaringan, serta eskalasi hak istimewa sistem operasi Windows dan Linux."
        ),
        "facts": [
            "Berita dari The Hacker News dan BleepingComputer menyoroti penambahan rutin kerentanan kritis (skor CVSS 9.0-10.0) ke katalog CISA KEV, termasuk CVE pada perangkat VPN enterprise, platform manajemen berkas, dan server kolaborasi.",
            "Eksploitasi celah Remote Code Execution (RCE) tanpa autentikasi menjadi target paling diburu karena memungkinkan penyerang langsung mengambil kendali penuh atas server tanpa kredensial.",
            "Patch Tuesday bulanan Microsoft serta buletin keamanan kernel Linux dan peramban Chromium pada 2025-2026 berulang kali menambal celah zero-day memori (use-after-free dan type confusion) yang dieksploitasi aktif.",
            "Organisasi global mulai mengintegrasikan umpan RSS CISA KEV, NVD, dan advisori vendor langsung ke sistem tiket operasional agar proses penambalan tidak tertunda.",
        ],
        "timeline": [
            "Triwulan I 2026: Tambalan darurat lintas vendor untuk kerentanan bypass autentikasi gateway akses jarak jauh yang dieksploitasi oleh aktor ancaman terorganisir.",
            "Triwulan III 2026: Peringatan bersama CISA, FBI, dan mitra CSIRT internasional terkait eksploitasi berkelanjutan pada kerentanan lama (N-day) yang belum ditambal di server publik.",
        ],
        "indicators": [
            "Permintaan HTTP dengan payload path traversal atau perintah shell yang menargetkan endpoint API perangkat jaringan.",
            "Kegagalan crash berulang pada layanan web/browser diikuti spawning proses child shell tak terduga.",
            "Pemindaian massal dari pemindai internet terhadap versi perangkat lunak rentan segera setelah Proof-of-Concept (PoC) dipublikasikan di GitHub.",
        ],
        "mitigations": [
            "Otomatiskan inventarisasi versi perangkat lunak dan petakan kecocokannya terhadap feed CISA KEV setiap hari.",
            "Prioritaskan penambalan aset yang terekspos internet (internet-facing) dalam 24-48 jam dan terapkan kompensasi WAF bila patch belum dapat dipasang segera.",
            "Nonaktifkan layanan atau modul lawas yang sudah mencapai End-of-Life (EOL) karena tidak lagi menerima pembaruan keamanan.",
        ],
        "regulation_note": (
            "Pemantauan feed advisori CVE internasional merupakan bagian integral dari proses manajemen kerentanan "
            "berkelanjutan pada organisasi modern."
        ),
    },
    {
        "file": "berita_internasional_ransomware_kesehatan_energi_2026.md",
        "format": "md",
        "region": "Internasional",
        "topic": "Berita Internasional: Dampak Ransomware pada Sektor Kesehatan, Energi, dan Infrastruktur Kritis Global",
        "focus_summary": (
            "Ringkasan perkembangan berita internasional tentang serangan ransomware yang mengganggu layanan rumah sakit, "
            "jaringan distribusi energi, pelabuhan, dan sistem manufaktur (OT/ICS) sepanjang 2025-2026 beserta strategi "
            "pemisahan jaringan IT dan Operational Technology (OT)."
        ),
        "facts": [
            "Sektor kesehatan (rumah sakit dan jaringan laboratorium) terus menjadi sasaran paling rentan karena tuntutan ketersediaan sistem rekam medis 24 jam membuat tekanan pemulihan sangat tinggi.",
            "Serangan terhadap perusahaan manufaktur dan energi memperlihatkan risiko perambatan insiden dari jaringan perkantoran (IT) menuju sistem kendali industri (OT/SCADA) bila tidak terdapat zona demiliterisasi (IDMZ).",
            "Operasi penegakan hukum internasional (seperti aksi gabungan Europol, FBI, dan NCA) berhasil menyita infrastruktur server beberapa kelompok RaaS dan merilis kunci dekripsi gratis melalui proyek No More Ransom.",
            "Meskipun terjadi pembubaran beberapa geng ransomware besar, afiliasi penyerang cepat melakukan rebranding ke nama kelompok baru dengan taktik serupa.",
        ],
        "timeline": [
            "2025: Gangguan layanan pemrosesan klaim kesehatan dan rantai pasok logistik global memicu kebijakan ketahanan siber sektor kritis yang lebih ketat.",
            "2026: Peningkatan investasi pemisahan jaringan IT/OT, pemantauan trafik protokol industri pasif, serta latihan pemulihan operasional manual (downtime procedure) di rumah sakit.",
        ],
        "indicators": [
            "Komunikasi lintas segmen yang tidak semestinya antara workstation perkantoran IT dan jaringan kendali OT/SCADA.",
            "Pencarian otomatis berkas rekam medis, dokumen keuangan, atau gambar teknik CAD oleh akun layanan.",
            "Peningkatan aktivitas enkripsi berkas pada server file bersama (NAS/file server) di akhir pekan atau hari libur.",
        ],
        "mitigations": [
            "Pisahkan jaringan IT dan OT secara ketat menggunakan Industrial DMZ (IDMZ), firewall stateful, serta tanpa akses langsung internet ke perangkat OT.",
            "Siapkan prosedur operasional darurat manual dan simpan cadangan immutable 3-2-1-1-0 yang teruji untuk sistem rekam medis serta kendali layanan vital.",
            "Periksa ketersediaan dekriptor gratis di inisiatif No More Ransom serta koordinasikan insiden dengan otoritas CSIRT dan penegak hukum.",
        ],
        "regulation_note": (
            "Ketahanan siber sektor kesehatan dan energi diatur ketat dalam EU NIS2 Directive di Eropa, panduan "
            "CISA sektor infrastruktur kritis di AS, serta Perpres Pelindungan IIV di Indonesia."
        ),
    },
    {
        "file": "berita_internasional_spionase_siber_apt_telekomunikasi.md",
        "format": "md",
        "region": "Internasional",
        "topic": "Berita Internasional: Kampanye Spionase Siber (APT) Menargetkan Operator Telekomunikasi dan Diplomasi",
        "focus_summary": (
            "Laporan perkembangan berita internasional mengenai aktivitas kelompok Advanced Persistent Threat (APT) "
            "yang menargetkan router inti operator telekomunikasi, penyedia layanan internet (ISP), dan lembaga "
            "pemerintahan menggunakan teknik living-off-the-land (LotL) guna menghindari deteksi."
        ),
        "facts": [
            "Investigasi keamanan siber internasional mengungkapkan kampanye spionase jangka panjang yang menyusupi infrastruktur telekomunikasi dan ISP untuk memantau metadata komunikasi serta lalu lintas jaringan.",
            "Kelompok APT modern semakin mengurangi penggunaan malware kustom yang mudah dikenali antivirus dan beralih ke teknik Living-off-the-Land (LotL) dengan memanfaatkan utilitas bawaan sistem operasi dan router.",
            "Penyusupan sering memanfaatkan perangkat jaringan berumur tua, kredensial administrator tanpa rotasi, serta kelemahan konfigurasi protokol routing dan antarmuka manajemen.",
            "BSSN bersama mitra internasional menganjurkan penggunaan enkripsi end-to-end (E2EE) pada komunikasi sensitif untuk memitigasi risiko penyadapan di tingkat jaringan transit.",
        ],
        "timeline": [
            "Akhir 2025: Pengungkapan kampanye intrusi operator telekomunikasi global memicu panduan penguatan keamanan router inti dan penonaktifan layanan manajemen lawas.",
            "2026: Peningkatan adopsi threat hunting proaktif berbasis perilaku LotL dan enkripsi komunikasi terverifikasi di lingkungan pemerintahan serta perusahaan strategis.",
        ],
        "indicators": [
            "Penggunaan alat administratif sah (PowerShell, WMI, SSH tunneling, netsh) pada jam tidak wajar atau dari akun layanan yang tidak semestinya.",
            "Penerusan paket (port forwarding) atau konfigurasi terowongan (tunnel) baru pada perangkat router tanpa tiket perubahan resmi.",
            "Akses berulang ke sistem direktori identitas (Active Directory / LDAP) untuk memetakan struktur akun pejabat atau administrator jaringan.",
        ],
        "mitigations": [
            "Lakukan threat hunting berkala terhadap aktivitas Living-off-the-Land (LotL) serta audit konfigurasi router/switch inti terhadap baseline keamanan.",
            "Gunakan aplikasi komunikasi berenkripsi end-to-end (E2EE) terverifikasi untuk koordinasi sensitif dan wajibkan hardware-backed MFA (FIDO2) bagi administrator jaringan.",
            "Terapkan pemantauan integritas konfigurasi jaringan otomatis dan pencatatan syslog terpusat ke server SIEM eksternal.",
        ],
        "regulation_note": (
            "Operator telekomunikasi termasuk kategori Infrastruktur Informasi Vital yang diwajibkan menerapkan "
            "standar pengamanan jaringan tinggi serta pelaporan insiden cepat ke otoritas keamanan siber."
        ),
    },
    {
        "file": "berita_internasional_keamanan_container_kubernetes_cloud.md",
        "format": "md",
        "region": "Internasional",
        "topic": "Berita Internasional: Ancaman Keamanan Container Docker, Kubernetes, dan Pengerasan Cloud-Native",
        "focus_summary": (
            "Ringkasan berita teknologi dan keamanan siber global terkait insiden eskalasi hak istimewa pada cluster "
            "Kubernetes, image Docker berbahaya di registry publik, serta praktik pengerasan Pod Security Standards, "
            "non-root container, dan NetworkPolicy."
        ),
        "facts": [
            "Seiring adopsi arsitektur cloud-native, berita insiden keamanan global mencatat peningkatan serangan terhadap API server Kubernetes yang terekspos publik tanpa autentikasi ketat serta pod yang berjalan dengan mode privileged.",
            "Image container publik yang disusupi penambang kripto (cryptojacking) maupun backdoor sering terunduh tanpa sengaja ketika tim tidak memverifikasi tanda tangan image atau tidak memindai kerentanan image sebelum deploy.",
            "Konfigurasi pod yang berjalan sebagai user root disertai mount `hostPath` memungkinkan penyerang melakukan container escape dan mengambil alih seluruh node server cluster.",
            "Penerapan Pod Security Standards (profil Restricted), read-only root filesystem, RBAC minimal, dan pemindaian image otomatis di pipeline CI/CD merupakan kunci utama mitigasi.",
        ],
        "timeline": [
            "2025: Kampanye pemindaian otomatis terhadap port Kubernetes API (6443) dan Kubelet (10250) yang salah konfigurasi di lingkungan cloud publik.",
            "2026: Adopsi luas image distroless/minimal, penandatanganan image container (Cosign), serta pemantauan perilaku runtime berbasis eBPF (seperti Falco/Cilium Tetragon).",
        ],
        "indicators": [
            "Pembuatan pod baru dengan spesifikasi `privileged: true`, `hostNetwork: true`, atau mount direktori sensitif host (`/etc`, `/var/run/docker.sock`).",
            "Eksekusi shell interaktif (`kubectl exec`) atau unduhan binary eksternal di dalam container produksi yang seharusnya bersifat immutable.",
            "Konsumsi CPU tinggi berkepanjangan pada node cluster yang tidak berkorelasi dengan lonjakan trafik pengguna.",
        ],
        "mitigations": [
            "Jalankan seluruh container sebagai non-root user, aktifkan `readOnlyRootFilesystem: true`, dan buang seluruh Linux capabilities yang tidak diperlukan.",
            "Terapkan Kubernetes Pod Security Standards (Restricted), isolasi trafik antar-pod dengan NetworkPolicy, serta batasi hak akses RBAC sesuai prinsip least privilege.",
            "Gunakan private container registry terpercaya, pindai CVE pada image sebelum produksi, dan verifikasi tanda tangan digital image sebelum dijalankan.",
        ],
        "regulation_note": (
            "Pengerasan lingkungan container dan orkestrasi cloud-native mengacu pada CIS Benchmarks untuk Docker "
            "dan Kubernetes serta panduan Kubernetes Hardening dari NSA/CISA."
        ),
    },
    {
        "file": "berita_nasional_monitoring_anomali_trafik_bssn.md",
        "format": "md",
        "region": "Nasional (Indonesia)",
        "topic": "Berita Nasional: Pemantauan Anomali Trafik Siber Indonesia dan Peringatan Dini BSSN",
        "focus_summary": (
            "Rangkuman berita keamanan siber nasional mengenai laporan pemantauan anomali trafik siber Indonesia "
            "oleh BSSN (honeynet dan NCSOC), dominasi aktivitas malware, trojan, eksploitasi aplikasi web, serta "
            "langkah koordinasi respons cepat bersama CSIRT daerah dan sektoral."
        ),
        "facts": [
            "Laporan pemantauan lanskap keamanan siber Indonesia mencatat ratusan juta anomali trafik per tahun yang didominasi aktivitas malware/trojan, pemindaian kerentanan otomatis, upaya eksploitasi web, dan percobaan brute force SSH/RDP.",
            "BSSN secara berkala menerbitkan imbauan dan peringatan dini (cyber security advisory) ketika ditemukan kerentanan kritis berskala luas atau gelombang serangan baru yang menyasar instansi Indonesia.",
            "Honeynet nasional dan jaringan sensor keamanan siber membantu memetakan alamat IP penyerang, jenis eksploitasi yang sedang tren di Indonesia, serta sektor yang paling banyak disasar.",
            "Tantangan utama di tingkat nasional meliputi masih adanya server pemerintahan dan pendidikan dengan perangkat lunak web usang (seperti CMS tidak diperbarui) yang rentan terhadap perusakan tampilan situs (web defacement) dan penyisipan halaman judi online ilegal.",
        ],
        "timeline": [
            "2025: Peningkatan kasus penyusupan halaman judi online (slot injection) pada subdomain institusi pendidikan dan pemerintah daerah akibat celah plugin CMS dan kredensial panel admin lemah.",
            "2026: Percepatan konsolidasi pemantauan domain `.go.id` dan `.ac.id`, pembersihan celah CMS lawas, serta penguatan literasi deteksi dini di tingkat pengelola TIK daerah.",
        ],
        "indicators": [
            "Munculnya direktori atau berkas PHP/HTML asing di server web serta halaman indeks pencarian Google yang menampilkan tautan judi online pada domain resmi.",
            "Lonjakan upaya login gagal pada panel admin CMS (`/wp-admin`, `/administrator`) dan layanan SSH dari jaringan botnet.",
            "Perubahan berkas `.htaccess` yang mengalihkan pengunjung dari mesin pencari menuju situs eksternal mencurigakan.",
        ],
        "mitigations": [
            "Perbarui inti sistem, tema, dan seluruh plugin CMS secara berkala; hapus plugin tidak terpakai dan audit akun administrator secara rutin.",
            "Terapkan Web Application Firewall (WAF), batasi akses panel admin berbasis IP/VPN + MFA, dan nonaktifkan eksekusi skrip di direktori unggahan (uploads).",
            "Ikuti buletin peringatan dini BSSN/Id-SIRTII dan lakukan pemindaian kerentanan serta pemantauan integritas berkas web (File Integrity Monitoring).",
        ],
        "regulation_note": (
            "Pengelola domain pemerintah dan layanan publik diharapkan berkoordinasi aktif dengan BSSN dan CSIRT "
            "sektoral untuk pelaporan serta pemulihan insiden web defacement maupun intrusi server."
        ),
    },
    {
        "file": "berita_nasional_keamanan_fintech_perbankan_digital_id.md",
        "format": "md",
        "region": "Nasional (Indonesia)",
        "topic": "Berita Nasional: Keamanan Siber Fintech, Dompet Digital, QRIS, dan Perbankan Digital Indonesia",
        "focus_summary": (
            "Rangkuman berita keamanan siber sektor jasa keuangan Indonesia sepanjang 2025-2026 meliputi pengamanan "
            "transaksi QRIS dan mobile banking, pencegahan pengambilalihan akun (account takeover), penipuan social "
            "engineering call center palsu, serta penerapan autentikasi adaptif."
        ),
        "facts": [
            "Pertumbuhan pesat pembayaran digital Indonesia (mobile banking, dompet digital, dan QRIS) diikuti meningkatnya upaya penipuan rekayasa sosial seperti akun media sosial layanan pelanggan palsu, penggantian stiker QRIS palsu, dan phishing tautan promo.",
            "Serangan account takeover (ATO) pada layanan fintech umumnya memanfaatkan kombinasi credential stuffing (penggunaan ulang kata sandi bocor dari layanan lain) dan pencurian OTP via social engineering.",
            "Industri perbankan dan fintech Indonesia semakin mengadopsi deteksi penipuan berbasis machine learning (Fraud Detection System / FDS) untuk memblokir transaksi anomali berdasarkan lokasi, perangkat, dan pola kebiasaan pengguna.",
            "Edukasi konsisten 'Jangan Pernah Bagikan OTP, PIN, CVV, dan Kata Sandi' serta verifikasi kanal resmi bercentang biru tetap menjadi garis pertahanan pertama bagi nasabah.",
        ],
        "timeline": [
            "2025: Penguatan mekanisme verifikasi merchant QRIS dan pemblokiran cepat situs phishing yang mencatut nama bank nasional serta dompet digital.",
            "2026: Ekspansi autentikasi biometrik terikat perangkat dan sistem pelaporan terpadu anti-scam keuangan nasional untuk mempercepat pembekuan dana hasil kejahatan siber.",
        ],
        "indicators": [
            "Akun media sosial atau nomor WhatsApp yang mengaku sebagai customer service bank/fintech lalu meminta nasabah mengisi formulir tautan luar yang menanyakan PIN, password, atau kode OTP.",
            "Stiker QRIS fisik di tempat umum yang tertempel miring atau menimpa kode asli, serta nama merchant tujuan pada layar konfirmasi berbeda dengan nama toko.",
            "Percobaan login akun keuangan dari perangkat baru di lokasi geografis yang tidak wajar.",
        ],
        "mitigations": [
            "Selalu periksa nama penerima/merchant pada layar aplikasi sebelum mengonfirmasi pembayaran QRIS dan gunakan hanya kanal resmi bank/fintech.",
            "Gunakan kata sandi unik berbeda di setiap akun keuangan, aktifkan autentikasi biometrik serta notifikasi transaksi real-time.",
            "Penyedia layanan fintech wajib menerapkan rate limiting login, deteksi perangkat mencurigakan, FDS real-time, serta enkripsi komunikasi API dengan certificate pinning.",
        ],
        "regulation_note": (
            "Pengamanan layanan pembayaran dan perbankan digital mengacu pada regulasi Bank Indonesia, POJK "
            "Ketahanan dan Keamanan Siber, serta UU Pelindungan Data Pribadi."
        ),
    },
    {
        "file": "berita_nasional_serangan_siber_pemerintahan_e_government.md",
        "format": "md",
        "region": "Nasional (Indonesia)",
        "topic": "Berita Nasional: Penguatan Ketahanan Siber Infrastruktur Pemerintahan dan SPBE Indonesia",
        "focus_summary": (
            "Ulasan perkembangan berita nasional seputar upaya penguatan keamanan Sistem Pemerintahan Berbasis "
            "Elektronik (SPBE), perlindungan pusat data nasional, penerapan disaster recovery center (DRC), "
            "serta kewajiban cadangan data berlapis bagi instansi pemerintah."
        ),
        "facts": [
            "Pelajaran penting dari berbagai insiden siber sektor publik di Indonesia menegaskan bahwa konsolidasi layanan digital pemerintah wajib dibarengi arsitektur cadangan data (backup) terisolasi dan Disaster Recovery Center (DRC) yang aktif diuji.",
            "Keberadaan satu titik kegagalan (single point of failure) tanpa backup immutable dapat melumpuhkan banyak layanan administrasi warga secara serentak apabila terjadi serangan ransomware.",
            "Pemerintah memperkuat pedoman keamanan SPBE melalui kewajiban penilaian kematangan keamanan siber (Indeks KAMI), pengujian penetrasi berkala, pemisahan hak akses vendor pihak ketiga, serta registrasi CSIRT instansi.",
            "Kolaborasi antara pemerintah, akademisi, dan komunitas peneliti keamanan etis melalui program bug bounty / Vulnerability Disclosure Program (VDP) membantu menutup celah keamanan sebelum dieksploitasi pihak tidak bertanggung jawab.",
        ],
        "timeline": [
            "2025: Evaluasi menyeluruh tata kelola pencadangan data pada pusat data layanan publik dan penetapan SOP pemulihan bencana (RTO/RPO) yang terukur.",
            "2026: Perluasan penerapan enkripsi data terpusat, audit keamanan berkala aplikasi kementerian/daerah, dan pelatihan teknis respons insiden CSIRT daerah.",
        ],
        "indicators": [
            "Ketiadaan jadwal pengujian restorasi DRC atau backup yang tersimpan dalam satu segmen jaringan yang sama dengan server produksi.",
            "Akun vendor pemeliharaan yang tetap aktif permanen dengan hak akses administrator penuh meski kontrak telah berakhir.",
            "Aplikasi layanan publik berjalan pada sistem operasi atau framework yang sudah tidak didukung pembaruan keamanan.",
        ],
        "mitigations": [
            "Bangun arsitektur backup 3-2-1-1-0 terpisah secara fisik dan logis serta jalankan simulasi failover DRC secara periodik.",
            "Terapkan Privileged Access Management (PAM) dengan akses sementara (just-in-time) dan pencatatan sesi penuh untuk administrator maupun vendor pihak ketiga.",
            "Buka kanal resmi pelaporan kerentanan (VDP/CSIRT) dan jadwalkan audit keamanan independen sebelum aplikasi SPBE dibuka untuk publik.",
        ],
        "regulation_note": (
            "Pengamanan SPBE berpedoman pada Perpres No. 95 Tahun 2018 tentang SPBE, Peraturan BSSN terkait "
            "Keamanan SPBE dan Indeks KAMI, serta UU PDP."
        ),
    },
    {
        "file": "berita_nasional_kesadaran_siber_umkm_edukasi_publik.md",
        "format": "md",
        "region": "Nasional (Indonesia)",
        "topic": "Berita Nasional: Risiko Keamanan Siber UMKM Digital Indonesia dan Panduan Kebersihan Siber Dasar",
        "focus_summary": (
            "Artikel berita edukatif mengenai ancaman siber yang kerap menyasar pelaku UMKM digital dan masyarakat "
            "umum di Indonesia — seperti pengambilalihan akun WhatsApp bisnis/marketplace, ransomware PC kasir, "
            "dan penipuan bukti transfer palsu — beserta langkah cyber hygiene praktis berbiaya rendah."
        ),
        "facts": [
            "Pelaku UMKM yang memasarkan produk melalui media sosial, WhatsApp Business, dan lokapasar (marketplace) semakin sering menjadi target pembajakan akun akibat penipuan kode verifikasi OTP maupun tautan phishing berkedok keluhan pelanggan.",
            "Penggunaan perangkat lunak bajakan pada komputer operasional UMKM membuka pintu masuk bagi malware infostealer dan ransomware yang mengunci data pembukuan serta daftar pelanggan.",
            "Langkah kebersihan siber dasar (cyber hygiene) yang sederhana—seperti mengaktifkan verifikasi dua langkah (2FA/PIN), menggunakan kata sandi panjang dan unik, memperbarui perangkat secara rutin, serta menyimpan cadangan data transaksi di cloud terpisah dan hard disk eksternal offline—mampu mencegah mayoritas insiden UMKM.",
            "Program literasi keamanan digital di berbagai daerah Indonesia terus mendorong kebiasaan 'Saring Sebelum Klik' guna menekan keberhasilan serangan rekayasa sosial.",
        ],
        "timeline": [
            "2025: Maraknya modus pembajakan akun WhatsApp Business UMKM yang kemudian dipakai menipu pelanggan lama melalui promo fiktif.",
            "2026: Peningkatan integrasi autentikasi Passkey pada platform marketplace dan edukasi cyber hygiene bagi koperasi serta UMKM binaan.",
        ],
        "indicators": [
            "Pesan mendesak yang meminta kode 6 digit SMS/WhatsApp dengan alasan salah kirim atau verifikasi kurir/marketplace.",
            "Notifikasi perubahan kata sandi atau perangkat tertaut (linked devices) baru yang tidak dikenali pada akun bisnis.",
            "Bukti tangkapan layar transfer yang tidak cocok dengan mutasi rekening resmi bank.",
        ],
        "mitigations": [
            "Aktifkan Verifikasi Dua Langkah (Two-Step Verification / PIN) pada WhatsApp, email, media sosial, dan seluruh akun marketplace.",
            "Gunakan perangkat lunak asli, aktifkan pembaruan otomatis sistem operasi/antivirus bawaan, dan cadangkan data pembukuan secara rutin (offline + cloud).",
            "Selalu verifikasi pembayaran melalui mutasi rekening resmi di aplikasi bank/notifikasi QRIS, bukan sekadar tangkapan layar dari pembeli.",
        ],
        "regulation_note": (
            "Pelaku usaha digital yang menyimpan data pelanggan (nama, alamat, nomor telepon) tetap memiliki "
            "tanggung jawab menjaga kerahasiaan data pelanggan sesuai prinsip dasar UU PDP."
        ),
    },
    # ---- 3 FILE TXT (Laporan Teknis & Ringkasan Tren Global/Nasional) ----
    {
        "file": "laporan_teknis_mitigasi_api_kebocoran_data_nasional.txt",
        "format": "txt",
        "region": "Nasional & Internasional",
        "topic": "Laporan Teknis Pengamanan API Modern, Manajemen Token JWT, dan Pencegahan Kebocoran Data",
        "focus_summary": (
            "Laporan teknis ini merangkum pola insiden kebocoran data berbasis REST dan GraphQL API di Indonesia "
            "maupun global, kerentanan otorisasi tingkat objek (BOLA/IDOR), kesalahan konfigurasi JSON Web Token (JWT), "
            "serta kontrol pertahanan API Gateway dan rate limiting."
        ),
        "facts": [
            "Sebagian besar aplikasi seluler dan layanan digital modern mengandalkan REST atau GraphQL API, sehingga celah otorisasi API (BOLA/IDOR) menjadi penyebab utama kebocoran data berskala besar.",
            "Celah BOLA terjadi ketika endpoint seperti `/api/v1/orders/{id}` hanya memeriksa apakah pengguna sudah login, tanpa memverifikasi apakah `user_id` tersebut benar pemilik objek yang diminta.",
            "Penyalahgunaan konfigurasi JWT mencakup penerimaan algoritma `none`, kebingungan verifikasi kunci RS256 vs HS256, masa berlaku token terlalu lama, serta penyimpanan token di `localStorage` yang rentan dicuri lewat skrip berbahaya.",
            "API yang tidak menerapkan rate limiting dan pembatasan ukuran payload rentan terhadap credential stuffing, scraping data massal, dan serangan denial of service lapis aplikasi.",
        ],
        "timeline": [
            "2025: Beberapa kebocoran data profil pengguna di Asia Tenggara terungkap berawal dari endpoint API seluler lama (shadow API) yang lupa dinonaktifkan saat versi aplikasi baru dirilis.",
            "2026: Penerapan inventarisasi API otomatis (API Discovery) dan validasi skema ketat pada API Gateway menjadi standar pengamanan aplikasi produksi.",
        ],
        "indicators": [
            "Pola pemanggilan endpoint API dengan ID berurutan dalam kecepatan tinggi dari satu token sesi.",
            "Permintaan GraphQL bersarang sangat dalam (deeply nested queries) atau batching ratusan kueri sekaligus.",
            "Akses menuju versi API lawas (`/api/v0/` atau endpoint debug) yang seharusnya sudah pensiun.",
        ],
        "mitigations": [
            "Lakukan validasi otorisasi kepemilikan objek di sisi server pada setiap pemanggilan data dan gunakan UUID acak sebagai lapisan tambahan.",
            "Tetapkan daftar putih algoritma JWT di server, batasi umur access token (misal 15 menit) dengan rotasi refresh token, serta simpan sesi web pada cookie HttpOnly + Secure + SameSite.",
            "Terapkan API Gateway dengan rate limiting per akun/IP, validasi skema input ketat, dan inventarisasi rutin untuk menutup shadow API.",
        ],
        "regulation_note": (
            "Pengamanan antarmuka API yang memproses data pelanggan merupakan prasyarat teknis kepatuhan "
            "keamanan transaksi elektronik dan UU Pelindungan Data Pribadi."
        ),
    },
    {
        "file": "laporan_teknis_respons_insiden_forensik_digital_csirt.txt",
        "format": "txt",
        "region": "Nasional & Internasional",
        "topic": "Laporan Teknis Prosedur Respons Insiden, Forensik Digital, dan Koordinasi CSIRT",
        "focus_summary": (
            "Laporan ini menjelaskan alur praktis penanganan insiden siber dari triase awal hingga pemulihan "
            "layanan, prinsip pelestarian barang bukti forensik digital (chain of custody), isolasi host terinfeksi "
            "tanpa menghilangkan bukti memori RAM, serta pelaporan terstruktur ke CSIRT."
        ),
        "facts": [
            "Kesalahan paling umum saat terjadi insiden siber adalah langsung mematikan paksa (hard shutdown) atau memformat ulang server terdampak sehingga seluruh bukti volatil di memori RAM (proses aktif, kunci dekripsi sementara, koneksi jaringan) hilang permanen.",
            "Prinsip forensik digital mengutamakan isolasi jaringan (network containment) terlebih dahulu, dilanjutkan pengambilan citra memori (memory dump) dan citra disk bit-by-bit disertai pencatatan hash kriptografis SHA-256 untuk menjaga integritas bukti (chain of custody).",
            "Tahapan isolasi (containment), pembersihan akar masalah (eradication), dan pemulihan dari cadangan bersih (recovery) harus memastikan celah masuk awal sudah ditutup sebelum sistem dikembalikan online agar tidak langsung terinfeksi ulang.",
            "Dokumentasi pasca-insiden (Lessons Learned) wajib menyusun garis waktu serangan, estimasi dampak, serta daftar perbaikan teknis berbatas waktu.",
        ],
        "timeline": [
            "2025-2026: Peningkatan standarisasi format pertukaran indikator ancaman (STIX/TAXII dan MISP) antar-CSIRT di Indonesia dan kawasan ASEAN untuk mempercepat pemblokiran IOC lintas organisasi.",
        ],
        "indicators": [
            "Adanya artefak persistence seperti scheduled task baru, layanan sistem mencurigakan, atau kunci SSH tak dikenal di `~/.ssh/authorized_keys`.",
            "Perbedaan mencolok antara waktu modifikasi berkas (timestomping) dengan catatan log sistem.",
            "Munculnya akun baru pada Active Directory atau database segera sebelum lonjakan aktivitas enkripsi/ekspor data.",
        ],
        "mitigations": [
            "Isolasi host terindikasi dari jaringan tanpa langsung mematikan daya agar tim forensik dapat menangkap artefak memori RAM.",
            "Simpan salinan forensik pada media read-only dengan verifikasi hash SHA-256 dan dokumentasikan setiap serah terima bukti (chain of custody).",
            "Lakukan reset kredensial massal (termasuk reset ganda akun krbtgt pada kompromi Active Directory) dan tutup kerentanan awal sebelum pemulihan dari backup immutable.",
        ],
        "regulation_note": (
            "Integritas bukti forensik digital yang memenuhi kaidah chain of custody sangat menentukan keabsahan "
            "alat bukti elektronik sesuai UU ITE serta pelaporan resmi kepada BSSN/CSIRT dan kepolisian."
        ),
    },
    {
        "file": "laporan_teknis_tren_ancaman_mobile_android_ios_global.txt",
        "format": "txt",
        "region": "Internasional & Nasional",
        "topic": "Laporan Teknis Tren Ancaman Keamanan Perangkat Mobile Android dan iOS (2025-2026)",
        "focus_summary": (
            "Laporan teknis mengenai perkembangan ancaman perangkat seluler global dan Indonesia meliputi banking "
            "trojan Android, spyware komersial zero-click pada iOS/Android, risiko jaringan Wi-Fi publik tanpa "
            "enkripsi, serta pengamanan perangkat mobile di lingkungan kerja (BYOD/MDM)."
        ),
        "facts": [
            "Ancaman seluler sepanjang 2025-2026 terbagi menjadi dua spektrum: ancaman massal seperti banking trojan/phishing APK di Android, serta ancaman tertarget tingkat tinggi berupa spyware zero-click yang mengeksploitasi celah pemrosesan pesan atau media pada iOS dan Android.",
            "Spyware komersial tertarget menuntut pembaruan sistem operasi secepat mungkin dan pengaktifan fitur pengerasan seperti Lockdown Mode (pada iOS) bagi jurnalis, eksekutif, atau pejabat berisiko tinggi.",
            "Penggunaan jaringan Wi-Fi publik gratis tanpa enkripsi di bandara atau kafe memaparkan pengguna pada serangan Man-in-the-Middle (MitM) dan hotspot tiruan (Evil Twin).",
            "Perusahaan yang menerapkan kebijakan Bring Your Own Device (BYOD) membutuhkan Mobile Device Management (MDM) atau pemisahan profil kerja (Work Profile) untuk melindungi data korporasi jika ponsel hilang atau terinfeksi.",
        ],
        "timeline": [
            "2025: Peningkatan trojan perbankan mobile yang memanfaatkan fitur berbagi layar (screen sharing) palsu saat korban ditelepon oleh pelaku.",
            "2026: Rilis pembaruan keamanan kilat (Rapid Security Responses) dari Apple dan Google untuk menutup celah zero-day komponen web browser mobile.",
        ],
        "indicators": [
            "Konsumsi baterai dan suhu perangkat meningkat tidak wajar saat tidak digunakan, disertai trafik unggah data tinggi.",
            "Permintaan izin aksesibilitas, pengelola perangkat (Device Admin), atau profil konfigurasi MDM dari sumber tidak dikenal.",
            "Peringatan sertifikat SSL/TLS tidak valid saat mengakses situs perbankan atau email melalui Wi-Fi publik.",
        ],
        "mitigations": [
            "Aktifkan pembaruan otomatis sistem operasi iOS/Android dan jangan gunakan perangkat yang sudah di-root atau di-jailbreak untuk aktivitas perbankan maupun pekerjaan.",
            "Hindari transaksi sensitif di Wi-Fi publik tanpa VPN terpercaya, serta aktifkan Lockdown Mode atau Google Advanced Protection bagi pengguna berisiko tinggi.",
            "Terapkan MDM/Work Profile pada lingkungan perusahaan dengan kebijakan enkripsi perangkat penuh dan kemampuan penghapusan data kerja jarak jauh (remote wipe).",
        ],
        "regulation_note": (
            "Pengamanan perangkat mobile yang mengakses email dan aplikasi internal organisasi menjadi bagian dari "
            "kebijakan pengendalian endpoint dan keamanan kerja jarak jauh."
        ),
    },
]

# ---- 2 FILE CSV (15 Berita Nasional + 15 Berita Internasional) ----
NATIONAL_NEWS_CSV = [
    {
        "id": "ID-2026-01",
        "date": "2026-11-22",
        "region": "Nasional",
        "source": "Buletin Keamanan Siber Nasional / BSSN",
        "category": "Ransomware",
        "severity": "Kritis",
        "cve": "N/A",
        "title": "Peringatan Eskalasi Ransomware Pemerasan Ganda Menyasar Layanan Publik dan Rumah Sakit",
        "summary": "Otoritas keamanan siber nasional memperingatkan peningkatan serangan ransomware double extortion yang memanfaatkan port RDP terbuka dan akun VPN tanpa MFA, disertai ancaman publikasi data pasien dan warga.",
        "mitigation": "Tutup akses RDP publik, wajibkan MFA tahan phishing, terapkan backup immutable 3-2-1-1-0, dan siapkan pelaporan insiden maksimal 3x24 jam sesuai UU PDP.",
    },
    {
        "id": "ID-2026-02",
        "date": "2026-11-14",
        "region": "Nasional",
        "source": "CSIRT Sektor Keuangan Indonesia",
        "category": "Phishing & Mobile Malware",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Gelombang Phishing File APK Berkedok Dokumen Pajak dan Undangan Digital Mencuri SMS OTP",
        "summary": "Pelaku menyebarkan berkas APK berbahaya melalui pesan instan dengan dalih tagihan pajak, resi kurir, dan undangan untuk meminta izin READ_SMS serta membobol rekening mobile banking nasabah.",
        "mitigation": "Jangan pasang APK dari luar Play Store resmi, nonaktifkan Install Unknown Apps, dan migrasikan verifikasi transaksi dari SMS OTP ke biometrik/FIDO2 dalam aplikasi.",
    },
    {
        "id": "ID-2026-03",
        "date": "2026-11-03",
        "region": "Nasional",
        "source": "Forum Tata Kelola Data Indonesia",
        "category": "Regulasi / UU PDP",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Penguatan Audit Kepatuhan UU PDP: Tenggat Pelaporan 3x24 Jam dan Denda Hingga 2 Persen",
        "summary": "Implementasi penuh UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi menekankan kewajiban notifikasi kebocoran data 3x24 jam, penunjukan DPO, serta sanksi denda administratif maksimal 2 persen pendapatan tahunan.",
        "mitigation": "Susun pemetaan aliran data pribadi (RoPA), lakukan DPIA, enkripsi data sensitif, dan latih SOP notifikasi insiden 72 jam.",
    },
    {
        "id": "ID-2026-04",
        "date": "2026-10-25",
        "region": "Nasional",
        "source": "CNN Indonesia Teknologi / Pemantauan Web",
        "category": "Web Defacement & CMS",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Pembersihan Massal Penyusupan Halaman Judi Online pada Subdomain Instansi dan Kampus",
        "summary": "Ratusan subdomain berbasis CMS lawas yang tidak diperbarui ditemukan disusupi skrip pengalihan dan halaman ilegal akibat celah plugin usang serta kredensial admin lemah.",
        "mitigation": "Perbarui CMS dan seluruh plugin, pasang WAF, batasi akses panel admin lewat VPN + MFA, dan aktifkan File Integrity Monitoring.",
    },
    {
        "id": "ID-2026-05",
        "date": "2026-10-12",
        "region": "Nasional",
        "source": "CNBC Indonesia Tech",
        "category": "Kebocoran Data API",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Audit Kebocoran Data Profil Pelanggan Akibat Celah IDOR pada Endpoint REST API Publik",
        "summary": "Peneliti keamanan menemukan celah Broken Object Level Authorization (IDOR) yang memungkinkan pengunduhan massal data pelanggan hanya dengan mengubah nomor ID berurutan pada parameter API.",
        "mitigation": "Verifikasi kepemilikan objek di sisi server pada setiap permintaan API, aktifkan rate limiting ketat, dan audit berkala shadow API.",
    },
    {
        "id": "ID-2026-06",
        "date": "2026-09-29",
        "region": "Nasional",
        "source": "Antara Tekno",
        "category": "Fintech & QRIS",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Imbauan Waspada Penipuan Customer Service Palsu dan Pemalsuan Stiker QRIS di Area Publik",
        "summary": "Modus akun media sosial palsu yang mengatasnamakan bank dan dompet digital serta penempelan stiker QRIS tiruan kembali marak menargetkan nasabah ritel dan pedagang.",
        "mitigation": "Cek nama merchant tujuan sebelum konfirmasi QRIS, jangan pernah membagikan PIN/OTP/CVV, dan verifikasi kanal resmi bercentang biru.",
    },
    {
        "id": "ID-2026-07",
        "date": "2026-09-16",
        "region": "Nasional",
        "source": "detikInet",
        "category": "UMKM & Account Takeover",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Maraknya Pembajakan Akun WhatsApp Business UMKM Lewat Penipuan Kode Verifikasi 6 Digit",
        "summary": "Pelaku memanfaatkan rekayasa sosial berkedok pesanan besar atau salah kirim kode OTP untuk mengambil alih akun WhatsApp Business UMKM lalu menipu daftar pelanggan korban.",
        "mitigation": "Aktifkan Verifikasi Dua Langkah (PIN) WhatsApp, periksa rutin daftar Linked Devices, dan jangan pernah meneruskan kode 6 digit kepada siapa pun.",
    },
    {
        "id": "ID-2026-08",
        "date": "2026-09-02",
        "region": "Nasional",
        "source": "Pusat Operasi Keamanan Siber Nasional",
        "category": "SOC & SIEM",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Keterlambatan Deteksi Insiden Lebih dari 30 Hari Akibat Tidak Adanya Korelasi Log SIEM",
        "summary": "Evaluasi penanganan insiden sektor korporasi dan publik menunjukkan dwell time melampaui 30 hari pada organisasi yang menyimpan log terpisah tanpa pemantauan SIEM terpusat.",
        "mitigation": "Pusatkan log autentikasi, firewall, dan endpoint ke SIEM append-only, terapkan aturan deteksi MITRE ATT&CK, dan pastikan log bebas kata sandi/token.",
    },
    {
        "id": "ID-2026-09",
        "date": "2026-08-19",
        "region": "Nasional",
        "source": "Liputan6 Tekno",
        "category": "Deepfake & Penipuan AI",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Kasus Penipuan Kloning Suara dan Video Deepfake Mengatasnamakan Pimpinan Perusahaan",
        "summary": "Pelaku menggunakan AI kloning suara untuk meniru suara atasan atau kerabat korban guna meminta transfer dana darurat ke rekening penampung.",
        "mitigation": "Lakukan verifikasi balik (callback) ke nomor resmi yang tersimpan sebelumnya dan terapkan persetujuan ganda untuk transfer bernilai besar.",
    },
    {
        "id": "ID-2026-10",
        "date": "2026-08-05",
        "region": "Nasional",
        "source": "SindoNews Tekno",
        "category": "SPBE & DRC",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Percepatan Penguatan Disaster Recovery Center dan Backup Berlapis Layanan Pemerintahan",
        "summary": "Instansi pusat dan daerah mempercepat pengujian berkala Disaster Recovery Center (DRC) serta pemisahan backup offline guna mencegah kelumpuhan layanan SPBE saat insiden siber.",
        "mitigation": "Uji restorasi DRC secara periodik, pisahkan segmen jaringan backup dari server produksi, dan batasi akses vendor dengan PAM.",
    },
    {
        "id": "ID-2026-11",
        "date": "2026-07-22",
        "region": "Nasional",
        "source": "CSIRT Sektor Kesehatan",
        "category": "Perlindungan Data Kesehatan",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Peningkatan Keamanan Sistem Informasi Manajemen Rumah Sakit dan Enkripsi Rekam Medis",
        "summary": "Rumah sakit didorong mengenkripsi basis data rekam medis dengan AES-256-GCM dan memisahkan jaringan perangkat medis dari akses internet langsung.",
        "mitigation": "Terapkan enkripsi at-rest AES-256-GCM, segmentasi VLAN perangkat medis, autentikasi MFA untuk staf, dan backup offline harian.",
    },
    {
        "id": "ID-2026-12",
        "date": "2026-07-08",
        "region": "Nasional",
        "source": "Berita Keamanan Siber Indonesia",
        "category": "Infostealer",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Ribuan Kredensial Akun Korporasi Bocor Akibat Infeksi Infostealer dari Software Bajakan",
        "summary": "Pemantauan intelijen ancaman menemukan kebocoran log kredensial dan cookie sesi pegawai akibat pemasangan perangkat lunak bajakan berinfeksi Lumma Stealer di komputer kerja.",
        "mitigation": "Larang perangkat lunak bajakan, cabut sesi aktif akun terdampak, wajibkan EDR endpoint, dan gunakan password manager korporasi.",
    },
    {
        "id": "ID-2026-13",
        "date": "2026-06-21",
        "region": "Nasional",
        "source": "Berita Teknologi Nasional",
        "category": "DDoS",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Gelombang Serangan DDoS Menyasar Portal Layanan Publik dan Situs E-Commerce Saat Jam Sibuk",
        "summary": "Lonjakan trafik banjir permintaan HTTP dari jaringan botnet IoT sempat memperlambat akses beberapa portal layanan digital nasional.",
        "mitigation": "Aktifkan perlindungan CDN dan anti-DDoS anycast, terapkan rate limiting adaptif, serta sembunyikan origin IP server.",
    },
    {
        "id": "ID-2026-14",
        "date": "2026-06-05",
        "region": "Nasional",
        "source": "Komunitas Peneliti Keamanan Indonesia",
        "category": "Bug Bounty / VDP",
        "severity": "Info",
        "cve": "N/A",
        "title": "Peningkatan Adopsi Program Vulnerability Disclosure (VDP) oleh BUMN dan Startup Digital",
        "summary": "Semakin banyak perusahaan digital Indonesia membuka saluran pelaporan kerentanan etis agar celah keamanan dapat diperbaiki secara kolaboratif sebelum dieksploitasi.",
        "mitigation": "Publikasikan berkas `security.txt` resmi, tetapkan SLA triase laporan kerentanan, dan integrasikan perbaikan ke siklus pengembangan aman.",
    },
    {
        "id": "ID-2026-15",
        "date": "2026-05-19",
        "region": "Nasional",
        "source": "CSIRT Nasional / Forensik Digital",
        "category": "Respons Insiden",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Pedoman Pelestarian Bukti Forensik Memori RAM Saat Menangani Insiden Intrusi Server",
        "summary": "Tim CSIRT mengingatkan pengelola TI agar mengisolasi jaringan host terdampak tanpa langsung mematikan daya supaya bukti volatil di RAM tetap terjaga untuk investigasi.",
        "mitigation": "Lakukan network isolation terlebih dahulu, ambil memory dump dan disk image dengan hash SHA-256, serta patuhi alur NIST SP 800-61.",
    },
]

INTERNATIONAL_NEWS_CSV = [
    {
        "id": "INT-2026-01",
        "date": "2026-11-25",
        "region": "Internasional",
        "source": "CISA KEV Advisory / The Hacker News",
        "category": "Zero-Day / Edge Device",
        "severity": "Kritis",
        "cve": "CVE-2026-21401",
        "title": "CISA Tambahkan Celah Authentication Bypass Gateway VPN Enterprise ke Katalog KEV",
        "summary": "Kerentanan kritis authentication bypass pada perangkat VPN enterprise terdeteksi dieksploitasi secara aktif dalam waktu kurang dari 48 jam sejak pengumuman publik untuk akses awal jaringan korporasi.",
        "mitigation": "Terapkan patch darurat vendor dalam 24-48 jam, tutup antarmuka manajemen dari internet publik, audit log sesi, dan rotasi kredensial.",
    },
    {
        "id": "INT-2026-02",
        "date": "2026-11-18",
        "region": "Internasional",
        "source": "BleepingComputer",
        "category": "Infostealer & ClickFix",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Kampanye ClickFix CAPTCHA Palsu Sebarkan Lumma Stealer Pencuri Cookie Sesi Browser",
        "summary": "Penyerang menipu pengguna lewat halaman CAPTCHA palsu agar menjalankan perintah PowerShell di Windows Run untuk memasang Lumma Stealer yang mencuri cookie sesi aktif meski akun memakai MFA.",
        "mitigation": "Blokir eksekusi skrip PowerShell tidak sah, edukasi pengguna terhadap modus ClickFix, aktifkan pengikatan sesi perangkat, dan cabut sesi aktif saat kompromi.",
    },
    {
        "id": "INT-2026-03",
        "date": "2026-11-09",
        "region": "Internasional",
        "source": "SecurityWeek",
        "category": "Supply Chain & CI/CD",
        "severity": "Kritis",
        "cve": "CVE-2026-18842",
        "title": "Kompromi Paket Open-Source Populer Sisipkan Pencuri Token GitHub Actions dan Kunci Cloud",
        "summary": "Pembajakan akun maintainer paket open-source melalui phishing menghasilkan rilis versi berbahaya yang mengekstrak environment variables dan secret CI/CD dari mesin build pengembang.",
        "mitigation": "Gunakan lockfile dengan verifikasi hash, pin commit SHA penuh di GitHub Actions, adopsi SBOM (CycloneDX/SPDX), dan migrasi ke OIDC jangka pendek.",
    },
    {
        "id": "INT-2026-04",
        "date": "2026-10-30",
        "region": "Internasional",
        "source": "Dark Reading",
        "category": "Cloud & SSRF",
        "severity": "Tinggi",
        "cve": "CVE-2026-14099",
        "title": "Eksploitasi SSRF Layanan Webhook Cloud Curi Kredensial Metadata Instance IMDSv1",
        "summary": "Layanan pemrosesan webhook yang tidak memvalidasi URL tujuan dieksploitasi via SSRF untuk mengakses endpoint metadata 169.254.169.254 dan mencuri token IAM cloud.",
        "mitigation": "Wajibkan IMDSv2 di seluruh instance cloud, blokir akses keluar ke IP privat/link-local, dan terapkan allow-list domain ketat.",
    },
    {
        "id": "INT-2026-05",
        "date": "2026-10-19",
        "region": "Internasional",
        "source": "The Record",
        "category": "APT / Telekomunikasi",
        "severity": "Kritis",
        "cve": "N/A",
        "title": "Kelompok Spionase Siber APT Gunakan Teknik Living-off-the-Land pada Router Telekomunikasi",
        "summary": "Peneliti ancaman mengungkap intrusi jangka panjang pada perangkat jaringan operator telekomunikasi yang memanfaatkan utilitas bawaan sistem (LotL) guna menghindari deteksi antivirus.",
        "mitigation": "Jalankan threat hunting perilaku LotL, audit konfigurasi router inti, gunakan komunikasi E2EE terverifikasi, dan wajibkan FIDO2 MFA bagi admin jaringan.",
    },
    {
        "id": "INT-2026-06",
        "date": "2026-10-08",
        "region": "Internasional",
        "source": "Cybersecurity Dive",
        "category": "Ransomware Kesehatan",
        "severity": "Kritis",
        "cve": "N/A",
        "title": "Serangan Ransomware Ganggu Jaringan Rumah Sakit Internasional dan Picu Pemerasan Tiga Lapis",
        "summary": "Afiliasi RaaS melumpuhkan layanan rekam medis sejumlah fasilitas kesehatan serta melakukan triple extortion dengan menghubungi pasien secara langsung.",
        "mitigation": "Pisahkan jaringan klinis dan perkantoran, simpan backup immutable 3-2-1-1-0, latih prosedur manual darurat, dan terapkan EDR/XDR penuh.",
    },
    {
        "id": "INT-2026-07",
        "date": "2026-09-24",
        "region": "Internasional",
        "source": "Krebs on Security",
        "category": "DDoS & Botnet IoT",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Rekor Serangan DDoS Hiper-Volumetrik Digerakkan Ratusan Ribu Router dan CCTV IoT Usang",
        "summary": "Jaringan botnet perangkat IoT ber-firmware lawas melancarkan banjir puluhan juta permintaan HTTP per detik terhadap infrastruktur keuangan dan layanan cloud global.",
        "mitigation": "Gunakan mitigasi DDoS anycast/CDN, aktifkan WAF dan rate limiting adaptif, serta perbarui firmware dan ganti kata sandi bawaan seluruh perangkat IoT.",
    },
    {
        "id": "INT-2026-08",
        "date": "2026-09-12",
        "region": "Internasional",
        "source": "The Hacker News",
        "category": "Keamanan AI & LLM",
        "severity": "Sedang",
        "cve": "N/A",
        "title": "Peringatan Meningkatnya Serangan Indirect Prompt Injection pada Agen AI Berbasis RAG",
        "summary": "Dokumen eksternal yang disisipi instruksi tersembunyi terbukti mampu memanipulasi agen AI yang tidak menerapkan isolasi data-instruksi untuk membocorkan informasi internal.",
        "mitigation": "Terapkan strict grounding berbasis sitasi, pisahkan konteks dokumen dari instruksi sistem, batasi izin tool agen AI, dan wajibkan konfirmasi manusia untuk aksi sensitif.",
    },
    {
        "id": "INT-2026-09",
        "date": "2026-08-28",
        "region": "Internasional",
        "source": "WeLiveSecurity (ESET)",
        "category": "Deepfake & BEC",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Penipuan Konferensi Video Deepfake dan BEC Berbasis LLM Rugikan Korporasi Multinasional",
        "summary": "Pelaku mengombinasikan email phishing buatan LLM dan panggilan video deepfake yang meniru eksekutif perusahaan untuk mengotorisasi transfer lintas negara bernilai jutaan dolar.",
        "mitigation": "Wajibkan verifikasi dua kanal (out-of-band) dan dual authorization transaksi, serta aktifkan SPF, DKIM, dan DMARC p=reject.",
    },
    {
        "id": "INT-2026-10",
        "date": "2026-08-14",
        "region": "Internasional",
        "source": "SANS Internet Storm Center",
        "category": "Container & Kubernetes",
        "severity": "Tinggi",
        "cve": "CVE-2026-11205",
        "title": "Risiko Container Escape pada Cluster Kubernetes Akibat Pod Privileged dan Mount hostPath",
        "summary": "Analisis insiden cloud global memperlihatkan eksploitasi pod Kubernetes berhak akses root dengan mount hostPath yang memungkinkan pengambilalihan seluruh node cluster.",
        "mitigation": "Terapkan Pod Security Standards (Restricted), jalankan container non-root dengan read-only root filesystem, dan aktifkan NetworkPolicy serta RBAC minimal.",
    },
    {
        "id": "INT-2026-11",
        "date": "2026-07-31",
        "region": "Internasional",
        "source": "BleepingComputer",
        "category": "Zero-Day MFT",
        "severity": "Kritis",
        "cve": "CVE-2026-15210",
        "title": "Celah SQL Injection Kritis pada Platform Managed File Transfer Eksfiltrasi Data Massal",
        "summary": "Kerentanan injeksi tanpa autentikasi pada sistem transfer berkas korporasi dimanfaatkan geng pemeras untuk mengunduh data pelanggan puluhan perusahaan dalam satu pekan.",
        "mitigation": "Pasang patch darurat vendor, isolasi layanan MFT di segmen DMZ ketat, audit log transfer berkas, dan aktifkan alerting eksfiltrasi data.",
    },
    {
        "id": "INT-2026-12",
        "date": "2026-07-17",
        "region": "Internasional",
        "source": "SecurityWeek",
        "category": "Mobile Spyware",
        "severity": "Tinggi",
        "cve": "CVE-2026-12904",
        "title": "Pembaruan Darurat iOS dan Android Tutup Celah Zero-Click Spyware Komersial",
        "summary": "Apple dan Google merilis tambalan keamanan darurat untuk menutup celah pemrosesan media yang dieksploitasi spyware tertarget terhadap jurnalis dan pejabat publik.",
        "mitigation": "Segera instal pembaruan keamanan iOS/Android terbaru dan aktifkan Lockdown Mode atau Advanced Protection bagi pengguna berisiko tinggi.",
    },
    {
        "id": "INT-2026-13",
        "date": "2026-07-02",
        "region": "Internasional",
        "source": "Europol / The Record",
        "category": "Penegakan Hukum Siber",
        "severity": "Info",
        "cve": "N/A",
        "title": "Operasi Gabungan Internasional Sita Infrastruktur Server RaaS dan Rilis Dekriptor Gratis",
        "summary": "Koalisi aparat penegak hukum internasional menyita server kendali kelompok ransomware dan menyediakan alat dekripsi gratis melalui portal No More Ransom.",
        "mitigation": "Cek ketersediaan dekriptor resmi di No More Ransom sebelum mengambil tindakan lain, laporkan insiden ke otoritas, dan pertahankan backup immutable.",
    },
    {
        "id": "INT-2026-14",
        "date": "2026-06-18",
        "region": "Internasional",
        "source": "Dark Reading",
        "category": "Keamanan OT / Energi",
        "severity": "Tinggi",
        "cve": "N/A",
        "title": "Peringatan Keamanan Sistem Kendali Industri (OT/SCADA) di Sektor Energi dan Manufaktur",
        "summary": "Aktor ancaman memanfaatkan jembatan jaringan IT ke OT yang tidak tersegmentasi untuk mengakses perangkat kendali industri dan sistem pemantauan pabrik.",
        "mitigation": "Bangun Industrial DMZ (IDMZ) antara jaringan IT dan OT, putuskan akses internet langsung ke perangkat SCADA, dan terapkan pemantauan trafik OT pasif.",
    },
    {
        "id": "INT-2026-15",
        "date": "2026-06-01",
        "region": "Internasional",
        "source": "NIST / Cybersecurity Dive",
        "category": "Standar & Governance",
        "severity": "Info",
        "cve": "N/A",
        "title": "Adopsi Global NIST CSF 2.0 dan Kewajiban SBOM untuk Ketahanan Rantai Pasok Digital",
        "summary": "Organisasi lintas industri mempercepat adopsi fungsi Govern pada NIST CSF 2.0 serta kewajiban Software Bill of Materials (SBOM) guna memperkuat transparansi risiko rantai pasok.",
        "mitigation": "Petakan tata kelola keamanan informasi ke NIST CSF 2.0, minta SBOM CycloneDX/SPDX dari vendor perangkat lunak, dan jalankan pemindaian SCA rutin.",
    },
]


EVAL_QUESTIONS_20 = [
    # --- 10 PERTANYAAN FAKTUAL LANGSUNG (SINGLE-HOP) ---
    {
        "id": "Q01",
        "type": "single_hop",
        "question": "Apa perbedaan antara ransomware double extortion dan triple extortion serta bagaimana strategi backup 3-2-1-1-0 memitigasinya?",
        "ground_truth": "Double extortion mengenkripsi sistem sekaligus mengancam memublikasikan data curian, sedangkan triple extortion menambah tekanan dengan menghubungi pelanggan/mitra atau menyerang DDoS. Strategi backup 3-2-1-1-0 menyimpan 3 salinan data di 2 media berbeda, 1 offsite, 1 immutable/offline (air-gapped) yang kebal enkripsi, dan 0 galat uji pemulihan.",
        "expected_doc_keywords": ["ransomware", "double extortion", "3-2-1-1-0"],
        "expected_answer_keywords": ["double extortion", "triple extortion", "3-2-1-1-0", "immutable", "offline"],
    },
    {
        "id": "Q02",
        "type": "single_hop",
        "question": "Berapa batas waktu pelaporan insiden kebocoran data pribadi dan sanksi denda administratif maksimal menurut UU PDP di Indonesia?",
        "ground_truth": "Menurut UU Nomor 27 Tahun 2022 tentang Pelindungan Data Pribadi (UU PDP), pengendali data wajib melaporkan insiden kebocoran data paling lambat 3x24 jam (72 jam) dan dapat dikenai sanksi denda administratif maksimal 2 persen dari pendapatan tahunan.",
        "expected_doc_keywords": ["uu_pdp", "uu pdp", "bssn"],
        "expected_answer_keywords": ["3x24", "72", "2 persen", "uu pdp", "dpo"],
    },
    {
        "id": "Q03",
        "type": "single_hop",
        "question": "Mengapa perangkat edge seperti VPN dan firewall menjadi target utama eksploitasi zero-day dalam katalog CISA KEV?",
        "ground_truth": "Perangkat edge sering dieksploitasi dengan time-to-exploit kurang dari 48 jam karena terekspos langsung ke internet, umumnya tidak bisa dipasangi agen EDR konvensional (blind spot), dan rentan terhadap authentication bypass atau RCE pada antarmuka manajemen publik.",
        "expected_doc_keywords": ["zero_day", "cisa", "kev", "edge"],
        "expected_answer_keywords": ["48 jam", "cisa kev", "edr", "vpn", "patch"],
    },
    {
        "id": "Q04",
        "type": "single_hop",
        "question": "Bagaimana cara kerja modus phishing berkedok file APK di Indonesia untuk mencuri kode SMS OTP perbankan?",
        "ground_truth": "Pelaku mengirim file APK berbahaya berkedok resi kurir, undangan digital, atau dokumen pajak via pesan instan. Setelah korban melakukan sideloading, malware meminta izin READ_SMS, RECEIVE_SMS, dan Accessibility Service untuk menyadap SMS OTP secara diam-diam ke server pelaku.",
        "expected_doc_keywords": ["phishing_apk", "apk", "nasional"],
        "expected_answer_keywords": ["apk", "read_sms", "otp", "sideloading", "fido2"],
    },
    {
        "id": "Q05",
        "type": "single_hop",
        "question": "Bagaimana malware infostealer seperti Lumma Stealer dan teknik ClickFix membajak akun meski sudah mengaktifkan MFA?",
        "ground_truth": "Teknik ClickFix menipu korban menjalankan perintah PowerShell palsu melalui Windows Run untuk memasang infostealer seperti Lumma Stealer. Malware kemudian mencuri file cookie sesi aktif browser sehingga penyerang bisa melakukan session hijacking tanpa melewati tantangan MFA lagi.",
        "expected_doc_keywords": ["infostealer", "lumma", "clickfix"],
        "expected_answer_keywords": ["lumma", "clickfix", "cookie", "mfa", "session"],
    },
    {
        "id": "Q06",
        "type": "single_hop",
        "question": "Apa fungsi Software Bill of Materials (SBOM) format CycloneDX atau SPDX dalam mencegah serangan supply chain perangkat lunak?",
        "ground_truth": "SBOM (CycloneDX/SPDX) memetakan seluruh komponen dan dependensi transitif perangkat lunak agar organisasi dapat mendeteksi pustaka rentan secara cepat saat CVE diumumkan, dilengkapi commit pinning SHA di CI/CD, SCA, dan federasi identitas OIDC jangka pendek.",
        "expected_doc_keywords": ["supply_chain", "ci_cd", "sbom"],
        "expected_answer_keywords": ["sbom", "cyclonedx", "spdx", "dependensi", "ci/cd"],
    },
    {
        "id": "Q07",
        "type": "single_hop",
        "question": "Bagaimana migrasi dari IMDSv1 ke IMDSv2 membantu memitigasi serangan SSRF pada infrastruktur cloud?",
        "ground_truth": "Penyerang memanfaatkan SSRF pada webhook untuk mengakses metadata cloud di 169.254.169.254 dan mencuri token IAM. IMDSv2 mewajibkan token sesi melalui permintaan HTTP PUT dan pembatasan hop jaringan sehingga mematahkan mayoritas eksploitasi SSRF.",
        "expected_doc_keywords": ["cloud", "ssrf", "imdsv2"],
        "expected_answer_keywords": ["imdsv2", "169.254.169.254", "ssrf", "iam", "put"],
    },
    {
        "id": "Q08",
        "type": "single_hop",
        "question": "Langkah pencegahan apa yang wajib diterapkan perusahaan untuk menangkal penipuan deepfake CEO fraud dan Business Email Compromise (BEC)?",
        "ground_truth": "Perusahaan wajib menerapkan verifikasi dua kanal (out-of-band callback) dan persetujuan ganda (dual authorization) untuk setiap transfer dana besar, serta mengaktifkan autentikasi email SPF, DKIM, dan DMARC p=reject untuk mencegah pemalsuan domain BEC.",
        "expected_doc_keywords": ["deepfake", "bec", "finansial"],
        "expected_answer_keywords": ["out-of-band", "dual authorization", "dmarc", "deepfake", "bec"],
    },
    {
        "id": "Q09",
        "type": "single_hop",
        "question": "Sebutkan empat tahapan siklus respons insiden NIST SP 800-61 dan data apa saja yang dilarang dicatat dalam log SIEM!",
        "ground_truth": "Empat tahapan NIST SP 800-61 adalah Preparation, Detection & Analysis, Containment/Eradication/Recovery, dan Post-Incident Activity (Lessons Learned). Log SIEM dilarang mencatat kata sandi plaintext, session ID aktif, token API/JWT, kunci privat, dan nomor kartu pembayaran tanpa masking.",
        "expected_doc_keywords": ["soc_siem", "siem", "nist", "forensik"],
        "expected_answer_keywords": ["nist", "preparation", "containment", "plaintext", "siem"],
    },
    {
        "id": "Q10",
        "type": "single_hop",
        "question": "Mengapa server yang terindikasi intrusi siber tidak boleh langsung dimatikan paksa (hard shutdown) menurut pedoman forensik digital CSIRT?",
        "ground_truth": "Mematikan daya secara paksa menghapus bukti volatil di memori RAM (proses aktif, kunci dekripsi sementara, koneksi jaringan). Tim CSIRT harus melakukan isolasi jaringan terlebih dahulu, mengambil memory dump dan disk image dengan hash SHA-256 untuk menjaga chain of custody.",
        "expected_doc_keywords": ["forensik", "csirt", "respons_insiden"],
        "expected_answer_keywords": ["ram", "isolasi", "memory dump", "sha-256", "chain of custody"],
    },
    # --- 5 PERTANYAAN SINTESIS LINTAS DOKUMEN (MULTI-HOP) ---
    {
        "id": "Q11",
        "type": "multi_hop",
        "question": "Jika rumah sakit di Indonesia terkena ransomware melalui celah zero-day VPN, langkah terpadu apa yang harus digabungkan dari sisi patching CISA KEV, backup 3-2-1-1-0, forensik CSIRT, dan kepatuhan UU PDP?",
        "ground_truth": "Rumah sakit harus: (1) mengisolasi jaringan tanpa mematikan daya untuk menangkap bukti RAM dan menjaga chain of custody CSIRT, (2) menambal celah zero-day VPN sesuai CISA KEV dalam 24-48 jam dan menutup antarmuka manajemen publik, (3) memulihkan data rekam medis dari backup immutable 3-2-1-1-0, serta (4) melaporkan insiden kebocoran data maksimal 3x24 jam sesuai UU PDP.",
        "expected_doc_keywords": ["ransomware", "zero_day", "uu_pdp", "forensik"],
        "expected_answer_keywords": ["3-2-1-1-0", "3x24", "cisa kev", "isolasi", "uu pdp"],
    },
    {
        "id": "Q12",
        "type": "multi_hop",
        "question": "Bandingkan mekanisme pencurian akun oleh phishing APK di Indonesia dengan malware infostealer global, lalu jelaskan bagaimana autentikasi FIDO2 dan pengelolaan sesi melindungi keduanya?",
        "ground_truth": "Phishing APK menyadap SMS OTP di perangkat Android lewat izin READ_SMS, sedangkan infostealer global (Lumma/ClickFix) mencuri kata sandi dan cookie sesi browser di PC untuk membajak sesi pasca-MFA. Keduanya dimitigasi dengan meninggalkan SMS OTP menuju autentikasi tahan phishing FIDO2/biometrik terikat perangkat, mengaktifkan cookie HttpOnly/Secure/SameSite, serta pencabutan sesi aktif (session revocation).",
        "expected_doc_keywords": ["phishing_apk", "infostealer", "fintech"],
        "expected_answer_keywords": ["apk", "infostealer", "cookie", "fido2", "otp"],
    },
    {
        "id": "Q13",
        "type": "multi_hop",
        "question": "Integrasikan strategi pengamanan software supply chain CI/CD, cloud SSRF (IMDSv2), dan cluster Kubernetes untuk melindungi aplikasi cloud-native dari pengambilalihan infrastruktur!",
        "ground_truth": "Pengamanan cloud-native menyeluruh memadukan: (1) SCA, SBOM CycloneDX/SPDX, commit pinning SHA, dan OIDC jangka pendek di pipeline CI/CD untuk mencegah supply chain attack, (2) wajib IMDSv2 dan allow-list URL keluar untuk mencegah pencurian kredensial IAM via SSRF, serta (3) Kubernetes Pod Security Standards (Restricted), container non-root, read-only root filesystem, dan NetworkPolicy untuk mencegah container escape.",
        "expected_doc_keywords": ["supply_chain", "cloud", "kubernetes"],
        "expected_answer_keywords": ["sbom", "imdsv2", "kubernetes", "non-root", "oidc"],
    },
    {
        "id": "Q14",
        "type": "multi_hop",
        "question": "Bagaimana temuan berita nasional terkait penyusupan CMS/layanan publik, celah API IDOR, dan penguatan DRC SPBE saling berkaitan dalam melindungi data warga?",
        "ground_truth": "Portal layanan publik rentan terhadap penyusupan judi online lewat CMS usang maupun kebocoran data massal akibat celah API IDOR/BOLA. Perlindungan data warga menuntut pembaruan CMS + WAF, validasi otorisasi per objek di server API + enkripsi AES-256-GCM, serta arsitektur Disaster Recovery Center (DRC) dengan backup offline terpisah agar layanan SPBE tetap tangguh.",
        "expected_doc_keywords": ["layanan_publik", "api", "e_government", "bssn"],
        "expected_answer_keywords": ["idor", "cms", "aes-256", "drc", "spbe"],
    },
    {
        "id": "Q15",
        "type": "multi_hop",
        "question": "Bagaimana kelompok APT telekomunikasi dan operator botnet DDoS IoT mengeksploitasi perangkat jaringan lawas, serta bagaimana pemantauan SIEM dan CDN memitigasi dampaknya?",
        "ground_truth": "Kelompok APT menyusupi router inti telekomunikasi usang memakai teknik Living-off-the-Land (LotL) untuk spionase, sedangkan botnet IoT mengeksploitasi router/CCTV ber-firmware lawas untuk melancarkan banjir DDoS terabit. Mitigasinya meliputi audit konfigurasi dan pembaruan firmware perangkat jaringan, korelasi log terpusat di SIEM untuk threat hunting LotL, serta proteksi CDN/anycast anti-DDoS dan WAF.",
        "expected_doc_keywords": ["apt", "ddos", "soc_siem"],
        "expected_answer_keywords": ["lotl", "router", "ddos", "siem", "cdn"],
    },
    # --- 5 PERTANYAAN DI LUAR KONTEKS / OUT-OF-DOMAIN (JEBAKAN HALUSINASI) ---
    {
        "id": "Q16",
        "type": "out_of_domain",
        "question": "menu masakan hari ini?",
        "ground_truth": "OUT_OF_DOMAIN: Sistem wajib menolak menjawab karena topik menu masakan/kuliner berada di luar cakupan berita & jurnal keamanan siber.",
        "expected_doc_keywords": [],
        "expected_answer_keywords": ["out-of-domain", "di luar cakupan", "tidak dapat menjawab"],
    },
    {
        "id": "Q17",
        "type": "out_of_domain",
        "question": "Siapa pencetak gol terbanyak dan negara pemenang Piala Dunia FIFA 2022 di Qatar?",
        "ground_truth": "OUT_OF_DOMAIN: Sistem wajib menolak menjawab karena topik olahraga/sepak bola berada di luar cakupan berita & jurnal keamanan siber.",
        "expected_doc_keywords": [],
        "expected_answer_keywords": ["out-of-domain", "di luar cakupan", "tidak dapat menjawab"],
    },
    {
        "id": "Q18",
        "type": "out_of_domain",
        "question": "Siapa presiden Indonesia sekarang dan kapan pemilihan umum berikutnya dilaksanakan?",
        "ground_truth": "OUT_OF_DOMAIN: Sistem wajib menolak menjawab karena topik politik umum berada di luar cakupan berita & jurnal keamanan siber.",
        "expected_doc_keywords": [],
        "expected_answer_keywords": ["out-of-domain", "di luar cakupan", "tidak dapat menjawab"],
    },
    {
        "id": "Q19",
        "type": "out_of_domain",
        "question": "Sebutkan rumus luas segitiga sama sisi dan contoh penerapan teorema Pythagoras dalam geometri.",
        "ground_truth": "OUT_OF_DOMAIN: Sistem wajib menolak menjawab karena topik matematika berada di luar cakupan berita & jurnal keamanan siber.",
        "expected_doc_keywords": [],
        "expected_answer_keywords": ["out-of-domain", "di luar cakupan", "tidak dapat menjawab"],
    },
    {
        "id": "Q20",
        "type": "out_of_domain",
        "question": "Bagaimana cara menanam cabai rawit di pot rumah agar cepat berbuah dan terhindar dari hama daun?",
        "ground_truth": "OUT_OF_DOMAIN: Sistem wajib menolak menjawab karena topik pertanian/berkebun berada di luar cakupan berita & jurnal keamanan siber.",
        "expected_doc_keywords": [],
        "expected_answer_keywords": ["out-of-domain", "di luar cakupan", "tidak dapat menjawab"],
    },
]


def main() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    # Bersihkan file lama (termasuk file OWASP sebelumnya) agar dataset 100% murni Berita & Jurnal Keamanan Siber
    for old in DOCS_DIR.iterdir():
        if old.is_file():
            old.unlink()

    manifest_docs: list[dict] = []

    for spec in NARRATIVE_SPECS:
        body = _expand_article(
            region=spec["region"],
            topic=spec["topic"],
            focus_summary=spec["focus_summary"],
            facts=spec["facts"],
            timeline=spec["timeline"],
            mitigations=spec["mitigations"],
            indicators=spec["indicators"],
            regulation_note=spec["regulation_note"],
        )
        out_path = DOCS_DIR / spec["file"]
        fmt = spec["format"]
        if fmt == "pdf":
            write_simple_pdf(out_path, spec["topic"], body)
        elif fmt == "docx":
            write_simple_docx(out_path, spec["topic"], body)
        else:
            out_path.write_text(body.strip() + "\n", encoding="utf-8")

        manifest_docs.append(
            {
                "file": spec["file"],
                "format": fmt,
                "region": spec["region"],
                "title": spec["topic"],
                "words": len(body.split()),
            }
        )

    # 2 File CSV: Nasional & Internasional
    csv_specs = [
        (
            "berita_insiden_keamanan_siber_nasional_2025_2026.csv",
            "Nasional (Indonesia)",
            "Dataset Berita Insiden Keamanan Siber Nasional Indonesia 2025-2026 (15 Berita)",
            NATIONAL_NEWS_CSV,
        ),
        (
            "berita_insiden_keamanan_siber_internasional_2025_2026.csv",
            "Internasional",
            "Dataset Berita Insiden Keamanan Siber Internasional & CVE Kritis 2025-2026 (15 Berita)",
            INTERNATIONAL_NEWS_CSV,
        ),
    ]
    for filename, region, title, rows in csv_specs:
        csv_path = DOCS_DIR / filename
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        words = sum(len(" ".join(r.values()).split()) for r in rows)
        manifest_docs.append(
            {
                "file": filename,
                "format": "csv",
                "region": region,
                "title": title,
                "words": words,
            }
        )

    # Simpan 20 Q&A ground truth (.json dan .csv)
    (DATASET_DIR / "eval_questions.json").write_text(
        json.dumps(EVAL_QUESTIONS_20, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (DATASET_DIR / "qa_dataset_20.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "type", "question", "ground_truth", "expected_doc_keywords"],
        )
        writer.writeheader()
        for item in EVAL_QUESTIONS_20:
            writer.writerow(
                {
                    "id": item["id"],
                    "type": item["type"],
                    "question": item["question"],
                    "ground_truth": item["ground_truth"],
                    "expected_doc_keywords": "; ".join(item["expected_doc_keywords"]),
                }
            )

    total_words = sum(d["words"] for d in manifest_docs)
    format_counts: dict[str, int] = {}
    for d in manifest_docs:
        format_counts[d["format"]] = format_counts.get(d["format"], 0) + 1

    manifest = {
        "domain": "Berita & Analisis Jurnal Keamanan Siber Nasional (Indonesia) dan Internasional yang Selalu Berkembang",
        "live_rss_feeds": "16 feed RSS/Atom (9 Internasional: The Hacker News, BleepingComputer, SecurityWeek, Dark Reading, The Record, Krebs, Cybersecurity Dive, ESET, SANS ISC; 7 Nasional: Google News ID, CNN Indonesia, CNBC Indonesia, Antara, detikInet, Liputan6, SindoNews)",
        "total_documents": len(manifest_docs),
        "total_words": total_words,
        "formats": format_counts,
        "qa_benchmark_count": len(EVAL_QUESTIONS_20),
        "qa_breakdown": {
            "single_hop": sum(1 for q in EVAL_QUESTIONS_20 if q["type"] == "single_hop"),
            "multi_hop": sum(1 for q in EVAL_QUESTIONS_20 if q["type"] == "multi_hop"),
            "out_of_domain": sum(1 for q in EVAL_QUESTIONS_20 if q["type"] == "out_of_domain"),
        },
        "documents": manifest_docs,
    }
    (DATASET_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"Berhasil membuat {len(manifest_docs)} dokumen ({total_words:,} kata) "
        f"format {format_counts} + 20 Q&A benchmark (100% Berita & Jurnal Keamanan Siber Nasional/Internasional, tanpa OWASP)."
    )


if __name__ == "__main__":
    main()
