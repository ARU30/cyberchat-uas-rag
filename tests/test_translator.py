from app.rag.translator import (
    Translator,
    _model_is_cached,
    looks_english,
    mask_preserved,
    restore_preserved,
    split_preserved,
)


def test_model_is_cached_requires_config_and_weights(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snapshot = tmp_path / "models--Helsinki-NLP--opus-mt-en-id" / "snapshots" / "abc123"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    assert not _model_is_cached("Helsinki-NLP/opus-mt-en-id")

    (snapshot / "pytorch_model.bin").write_text("weights")
    assert _model_is_cached("Helsinki-NLP/opus-mt-en-id")


def test_looks_english_detects_english():
    assert looks_english("Use prepared statements to prevent SQL injection attacks.")


def test_looks_english_rejects_indonesian():
    assert not looks_english("Gunakan parameterized query untuk mencegah SQL injection.")


def test_split_preserved_keeps_code_and_url():
    text = "Use `SELECT * FROM users` and see https://example.org/docs for details."
    parts = split_preserved(text)
    preserved = [piece for translatable, piece in parts if not translatable]
    assert "`SELECT * FROM users`" in preserved
    assert "https://example.org/docs" in preserved


def test_split_preserved_keeps_fenced_code():
    text = "Example:\n\n```python\nprint('halo')\n```\n\nDone."
    parts = split_preserved(text)
    preserved = [piece for translatable, piece in parts if not translatable]
    assert any("```python" in piece and "print('halo')" in piece for piece in preserved)


def test_split_preserved_keeps_unclosed_fence():
    text = "Contoh: ```java\nstatement.execute();"
    parts = split_preserved(text)
    preserved = [piece for translatable, piece in parts if not translatable]
    assert any(piece.startswith("```java") for piece in preserved)
    assert not any("statement.execute" in piece for translatable, piece in parts if translatable)


def test_mask_preserved_keeps_full_markdown_link():
    text = "See [the guide](https://example.org/a_b) for details."
    masked, preserved = mask_preserved(text)
    assert masked == "See ZPH0Z for details."
    assert preserved == ["[the guide](https://example.org/a_b)"]
    assert restore_preserved(masked, preserved) == text


def test_mask_preserved_keeps_link_with_parentheses():
    text = "Read [Foo](https://en.wikipedia.org/wiki/Foo_(bar)) for context."
    masked, preserved = mask_preserved(text)
    assert masked == "Read ZPH0Z for context."
    assert preserved == ["[Foo](https://en.wikipedia.org/wiki/Foo_(bar))"]
    assert restore_preserved(masked, preserved) == text


def test_mask_preserved_numbers_multiple_spans():
    text = "Use `SELECT 1` and read https://example.org/docs now."
    masked, preserved = mask_preserved(text)
    assert masked == "Use ZPH0Z and read ZPH1Z now."
    assert restore_preserved(masked, preserved) == text


class FakeModelTranslator(Translator):
    def __init__(self, template: str = "DITERJEMAHKAN: {text}") -> None:
        super().__init__(model_name="fake", device="cpu")
        self.template = template

    def _translate_batch(self, texts: list[str]) -> list[str]:
        return [self.template.format(text=text) for text in texts]


def test_translation_keeps_markdown_link_intact():
    translator = FakeModelTranslator()
    text = "Use the [OWASP guide](https://owasp.org/guide) to prevent SQL injection attacks."
    output = translator.translate_texts([text])[0]
    assert "[OWASP guide](https://owasp.org/guide)" in output
    assert "ZPH0Z" not in output


def test_translation_falls_back_when_placeholder_is_lost():
    translator = FakeModelTranslator(template="Terjemahan tanpa penanda")
    text = "Use the [OWASP guide](https://owasp.org/guide) to prevent SQL injection attacks."
    output = translator.translate_texts([text])[0]
    assert output == text
    assert "[OWASP guide](https://owasp.org/guide)" in output
