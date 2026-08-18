"""Unit tests for backend.modules.parser (ContentParser)."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import pytest
from modules.parser import ContentParser


@pytest.fixture()
def parser():
    return ContentParser()


@pytest.fixture()
def workdir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


class TestParseFile:
    def test_missing_file_returns_error(self, parser):
        result = parser.parse_file("/nonexistent/path/doc.md")
        assert result["status"] == "error"
        assert "not found" in result["message"].lower()

    def test_unknown_extension_falls_back_to_plain_text(self, parser, workdir):
        file_path = workdir / "notes.log"
        file_path.write_text("first paragraph\n\nsecond paragraph\n")
        result = parser.parse_file(str(file_path))
        assert result["status"] == "success"
        assert result["file_type"] == "text"
        assert result["total_blocks"] == 2

    def test_parse_error_returns_error(self, parser, workdir, monkeypatch):
        file_path = workdir / "bad.md"
        file_path.write_text("ok")

        def _bad_read(*args, **kwargs):
            raise OSError("boom")

        monkeypatch.setattr(Path, "read_text", _bad_read)
        result = parser.parse_file(str(file_path))
        assert result["status"] == "error"
        assert "boom" in result["message"]


class TestMarkdownParsing:
    def test_code_blocks_excluded_from_translation(self, parser, workdir):
        file_path = workdir / "doc.md"
        file_path.write_text(
            "Intro paragraph.\n\n```python\nprint('<script>')\n```\n\nFinal paragraph.\n"
        )
        result = parser.parse_file(str(file_path))
        texts = [b["content"] for b in result["translatable_blocks"]]
        assert "Intro paragraph." in texts
        assert "Final paragraph." in texts
        assert any("<script>" in c["content"] for c in result["code_blocks"])

    def test_inline_code_excluded(self, parser, workdir):
        file_path = workdir / "doc.md"
        file_path.write_text("Use `print('hello')` to output.\n")
        result = parser.parse_file(str(file_path))
        blocks = result["translatable_blocks"]
        for block in blocks:
            assert "`" not in block["content"]

    def test_frontmatter_metadata_preserved(self, parser, workdir):
        file_path = workdir / "doc.md"
        file_path.write_text("---\ntitle: Hello\nversion: 2\n---\nBody text.\n")
        result = parser.parse_file(str(file_path))
        assert result["metadata"] == {"title": "Hello", "version": 2}
        assert result["translatable_blocks"][0]["content"] == "Body text."

    def test_script_in_text_block_detected(self, parser, workdir):
        """HTML tags inside markdown text are kept verbatim (escaped later by builder)."""
        file_path = workdir / "doc.md"
        file_path.write_text("Normal text with <b>bold</b> tag.\n")
        result = parser.parse_file(str(file_path))
        contents = [b["content"] for b in result["translatable_blocks"]]
        assert any("<b>bold</b>" in c for c in contents)


class TestHtmlParsing:
    def test_script_style_code_pre_removed(self, parser, workdir):
        file_path = workdir / "page.html"
        file_path.write_text(
            "<html><body><p>Visible text</p>"
            "<script>alert(1)</script><pre>code</pre>"
            "<p>Second paragraph</p></body></html>"
        )
        result = parser.parse_file(str(file_path))
        contents = [b["content"] for b in result["translatable_blocks"]]
        assert "Visible text" in contents
        assert "alert(1)" not in contents
        assert "code" not in contents

    def test_short_text_under_threshold_skipped(self, parser, workdir):
        file_path = workdir / "page.html"
        file_path.write_text("<p>ab</p><p>This is a long enough paragraph</p>")
        result = parser.parse_file(str(file_path))
        contents = [b["content"] for b in result["translatable_blocks"]]
        assert contents == ["This is a long enough paragraph"]

    def test_all_heading_levels_captured(self, parser, workdir):
        file_path = workdir / "page.html"
        tags = "".join(f"<h{i}>Heading {i} text here</h{i}>" for i in range(1, 7))
        file_path.write_text(f"<html><body>{tags}</body></html>")
        result = parser.parse_file(str(file_path))
        assert result["total_blocks"] == 6


class TestRstAndPlainParsing:
    def test_rst_code_directive_excluded(self, parser, workdir):
        file_path = workdir / "doc.rst"
        file_path.write_text(
            "Intro text.\n\n.. code-block:: python\n\n    x = 1\n\nMore text.\n"
        )
        result = parser.parse_file(str(file_path))
        assert result["file_type"] == "restructuredtext"
        # The rst parser recognises the code-block:: directive as code; the
        # remaining prose stays translatable
        assert result.get("code_blocks", [])
        texts = [b["content"] for b in result["translatable_blocks"]]
        assert "Intro text." in "".join(texts)

    def test_plain_text_split_into_paragraphs(self, parser, workdir):
        file_path = workdir / "notes.txt"
        file_path.write_text("Para one line1\npara one line2\n\nPara two.\n")
        result = parser.parse_file(str(file_path))
        contents = [b["content"] for b in result["translatable_blocks"]]
        assert "Para one line1 para one line2" in contents
        assert contents[-1] == "Para two."


class TestBatchParsing:
    def test_batch_counts_only_successful(self, parser, workdir):
        files = []
        for i in range(3):
            file_path = workdir / f"doc{i}.md"
            file_path.write_text(f"Content of document {i}.\n")
            files.append(str(file_path))
        files.append(str(workdir / "missing.md"))

        result = parser.parse_batch(files)
        assert result["total_files"] == 4
        assert result["total_blocks"] == 3
        failures = [r for r in result["results"] if r["status"] == "error"]
        assert len(failures) == 1
