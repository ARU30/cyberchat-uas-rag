from app.rag.chunker import chunk_markdown, embedding_text


def test_heading_path_is_kept():
    markdown = """# Dokumen Uji

Paragraf pembuka yang cukup panjang agar tidak dibuang oleh batas minimum.

## Bagian A

Isi bagian A yang menjelaskan sesuatu dengan cukup detail untuk diuji.

### Sub A1

Isi subbagian A1 juga cukup panjang supaya lolos penyaringan potongan.
"""
    chunks = chunk_markdown(markdown, max_chars=500, overlap=50)
    headings = {chunk.heading for chunk in chunks}
    assert "Dokumen Uji > Bagian A" in headings
    assert "Dokumen Uji > Bagian A > Sub A1" in headings


def test_long_section_is_split():
    body = "\n\n".join(f"Paragraf {index}. " + ("kata " * 90) for index in range(6))
    markdown = f"## Bagian Panjang\n\n{body}"
    chunks = chunk_markdown(markdown, max_chars=400, overlap=40)
    assert len(chunks) > 2
    assert all(len(chunk.text) <= 420 for chunk in chunks)


def test_code_fence_is_not_treated_as_heading():
    markdown = (
        "# Judul\n\n## Kode\n\n```python\n# ini komentar, bukan heading\n"
        "print('halo')\n```\n\n" + ("Penjelasan tambahan yang cukup panjang. " * 20)
    )
    chunks = chunk_markdown(markdown, max_chars=600, overlap=50)
    assert any("```python" in chunk.text for chunk in chunks)
    assert all("ini komentar" not in (chunk.heading or "") for chunk in chunks)


def test_heading_markup_is_cleaned():
    markdown = (
        '# A01:2025 Broken Access Control ![icon](../assets/icon.png){: style="height:80px"}\n\n'
        "Isi bagian ini cukup panjang agar potongan tidak dibuang oleh filter minimum.\n"
    )
    chunks = chunk_markdown(markdown, max_chars=500, overlap=50)
    assert chunks
    assert chunks[0].heading == "A01:2025 Broken Access Control"


def test_embedding_text_contains_context():
    text = embedding_text("Judul", "Bagian > Sub", "Isi dokumen")
    assert "Judul" in text
    assert "Bagian > Sub" in text
    assert "Isi dokumen" in text
