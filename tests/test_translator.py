"""Unit tests for backend.modules.translator (TranslationEngine) — mock backend."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import pytest
from modules.translator import TranslationEngine


class MockEngine(TranslationEngine):
    """Engine with a stubbed translate_batch so tests never need torch/transformers."""

    def __init__(self, fail_batch=False):
        super().__init__(model_type="marian")
        # Pretend the model is already loaded so no real MarianMT download happens
        self.model = object()
        self.tokenizer = object()
        self._fail_batch = fail_batch

    async def translate_batch(
        self, texts, source_lang="en", target_lang="es", batch_size=8
    ):
        if self._fail_batch:
            raise RuntimeError("batch failed")
        return {
            "status": "mock",
            "total_texts": len(texts),
            "translated_texts": [f"[{target_lang.upper()}] {t}" for t in texts],
            "source_lang": source_lang,
            "target_lang": target_lang,
        }


@pytest.fixture()
def engine():
    return MockEngine()


def _parsed_doc(blocks=None):
    return {
        "status": "success",
        "file_path": "/docs/README.md",
        "metadata": {"title": "Readme"},
        "translatable_blocks": blocks or [{"type": "text", "content": "Hello"}],
        "code_blocks": [],
        "total_blocks": 1,
    }


class TestTranslateDocument:
    @pytest.mark.asyncio
    async def test_attaches_translations_to_blocks(self, engine):
        result = await engine.translate_document(_parsed_doc(), "en", "es")
        assert result["status"] == "success"
        block = result["translated_content"]["translatable_blocks"][0]
        assert block["translated_content"] == "[ES] Hello"
        assert block["original_content"] == "Hello"

    @pytest.mark.asyncio
    async def test_does_not_mutate_input(self, engine):
        """Repeated translation of the same document must not corrupt content."""
        doc = _parsed_doc([{"type": "text", "content": "Hello"}])
        await engine.translate_document(doc, "en", "es")
        await engine.translate_document(doc, "en", "fr")
        # The caller's document must be unchanged after two translations
        assert doc["translatable_blocks"][0]["content"] == "Hello"
        assert "translated_content" not in doc["translatable_blocks"][0]

    @pytest.mark.asyncio
    async def test_translation_metadata_recorded(self, engine):
        result = await engine.translate_document(_parsed_doc(), "en", "de")
        meta = result["translated_content"]["translation_metadata"]
        assert meta["source_lang"] == "en"
        assert meta["target_lang"] == "de"
        assert meta["total_blocks"] == 1

    @pytest.mark.asyncio
    async def test_empty_translatable_content(self, engine):
        doc = _parsed_doc(blocks=[])
        result = await engine.translate_document(doc, "en", "es")
        assert result["status"] == "success"
        # Either a no-op pass-through or an explicit message is acceptable
        if "message" in result:
            assert "No translatable content" in result["message"]

    @pytest.mark.asyncio
    async def test_invalid_parsed_status_returns_error(self, engine):
        result = await engine.translate_document({"status": "error"}, "en", "es")
        assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_batch_failure_propagates(self, engine):
        bad = MockEngine(fail_batch=True)
        result = await bad.translate_document(_parsed_doc(), "en", "es")
        assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_code_blocks_preserved(self, engine):
        doc = _parsed_doc(blocks=[])
        doc["code_blocks"] = [{"type": "code", "content": "x = 1"}]
        result = await engine.translate_document(doc, "en", "es")
        assert result["translated_content"]["code_blocks"][0]["content"] == "x = 1"


class TestSupportedLanguages:
    def test_lists_twelve_languages(self, engine):
        result = engine.get_supported_languages()
        assert result["status"] == "success"
        assert len(result["languages"]) == 12
        assert result["languages"]["ar"] == "Arabic"

    @pytest.mark.asyncio
    async def test_translate_text_validates_empty_input(self):
        engine = TranslationEngine()
        # Monkeypatch load_model so no real model download is attempted
        engine.load_model = lambda *a, **k: None
        result = await engine.translate_text("", "en", "es")
        assert result["status"] == "success"
        assert result["translated_text"] == ""

    @pytest.mark.asyncio
    async def test_unsupported_model_type(self):
        engine = TranslationEngine(model_type="unknown")
        result = await engine.load_model()
        assert result["status"] == "error"
        assert "Unsupported model type" in result["message"]
