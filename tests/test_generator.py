import asyncio
from types import SimpleNamespace

from app.models import SearchHit
from app.rag.generator import Generator, extractive_answer, format_context


def make_hits() -> list[SearchHit]:
    return [
        SearchHit(
            chunk_id="c1",
            doc_id="d1",
            source="owasp-cheatsheets",
            title="SQL Injection Prevention",
            url="https://example.org/sql",
            heading="Prevention",
            text="Gunakan parameterized query.  Hindari menyusun query dengan string.",
        ),
        SearchHit(
            chunk_id="c2",
            doc_id="d2",
            source="owasp-top10",
            title="A03:2021 – Injection",
            url="https://example.org/a03",
            heading="How to prevent",
            text="Validasi input dan gunakan ORM dengan aman.",
        ),
    ]


def test_format_context_and_citations():
    context, citations = format_context(make_hits())
    assert "[1]" in context
    assert "[2]" in context
    assert "https://example.org/sql" in context
    assert len(citations) == 2
    assert citations[0].index == 1
    assert citations[0].title == "SQL Injection Prevention"


def test_extractive_answer_has_sources_and_note():
    hits = make_hits()
    _, citations = format_context(hits)
    answer = extractive_answer(hits, citations)
    assert "SQL Injection Prevention" in answer
    assert "Mode ekstraktif" in answer
    assert "[1]" in answer


class FakeTranslator:
    def translate_texts(self, texts):
        return [f"[ID] {text}" for text in texts]


class BrokenTranslator:
    def translate_texts(self, texts):
        raise RuntimeError("model terjemahan tidak tersedia")


def test_extractive_answer_uses_indonesian_translation():
    hits = make_hits()
    _, citations = format_context(hits)
    answer = extractive_answer(hits, citations, FakeTranslator())
    assert "[ID] Gunakan parameterized query" in answer
    assert "diterjemahkan otomatis" in answer


def test_extractive_answer_handles_translation_failure():
    hits = make_hits()
    _, citations = format_context(hits)
    answer = extractive_answer(hits, citations, BrokenTranslator())
    assert "Terjemahan otomatis gagal" in answer
    assert "Gunakan parameterized query" in answer


class RecordingTranslator:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def translate_texts(self, texts):
        self.texts.extend(texts)
        return texts


def test_extractive_answer_translates_full_text_before_shortening():
    text = (
        "SQL injection can happen in procedure calls. "
        "```java\nstatement.execute();\n``` "
        + "Use parameterized queries and validate every input. "
        * 12
    )
    hit = SearchHit(
        chunk_id="c3",
        doc_id="d3",
        source="owasp-cheatsheets",
        title="SQL Injection",
        url=None,
        heading=None,
        text=text,
    )
    _, citations = format_context([hit])
    translator = RecordingTranslator()
    answer = extractive_answer([hit], citations, translator)

    assert len(translator.texts) == 1
    assert "```java" in translator.texts[0]
    assert len(translator.texts[0]) > 420
    assert len(answer) < len(text)


def test_generator_explores_with_llm_even_when_no_kb_hits() -> None:
    settings = SimpleNamespace(
        llm_api_key="AIzaTestKey",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-2.5-flash",
        llm_temperature=0.3,
        llm_max_tokens=4096,
        llm_timeout=30.0,
    )
    generator = Generator(settings)
    captured_messages: list[dict] = []

    class FakeCompletions:
        async def create(self, **kwargs):  # noqa: ANN003, ANN202
            captured_messages.extend(kwargs["messages"])
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="Penjelasan mendalam Zero Trust pada Kubernetes (pengetahuan umum)."
                        )
                    )
                ]
            )

    generator._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    answer, citations, mode = asyncio.run(
        generator.answer("Bagaimana menerapkan Zero Trust di cluster Kubernetes?", [], [])
    )
    assert mode == "llm"
    assert citations == []
    assert "Zero Trust" in answer
    assert captured_messages[-1]["content"] == "Bagaimana menerapkan Zero Trust di cluster Kubernetes?"


def test_generator_auto_routes_gemini_key_to_google_ai_endpoint() -> None:
    settings = SimpleNamespace(
        llm_api_key="",
        llm_base_url="https://api.deepseek.com/v1",
        llm_model="deepseek-chat",
        llm_temperature=0.3,
        llm_max_tokens=1200,
        llm_timeout=30.0,
    )
    generator = Generator(settings)
    assert (
        generator._resolve_base_url("AIzaSyExampleKey", "gemini-2.5-flash")
        == "https://generativelanguage.googleapis.com/v1beta/openai"
    )
    assert generator._resolve_max_tokens("gemini-2.5-flash") == 8192


def test_generator_returns_extractive_notice_when_no_hits_and_no_api_key() -> None:
    settings = SimpleNamespace(
        llm_api_key="",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-2.5-flash",
        llm_temperature=0.3,
        llm_max_tokens=4096,
        llm_timeout=30.0,
    )
    generator = Generator(settings)
    answer, citations, mode = asyncio.run(
        generator.answer("Topik yang tidak ada di basis pengetahuan", [], [])
    )
    assert mode == "extractive"
    assert citations == []
    assert "belum menemukan dokumen" in answer
