"""Unit tests for backend.modules.builder (StaticSiteBuilder)."""

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import pytest
from modules.builder import StaticSiteBuilder


@pytest.fixture()
def workdir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def _translated_doc(file_path: str, blocks=None, code_blocks=None, metadata=None):
    return {
        "status": "success",
        "translated_content": {
            "file_path": file_path,
            "metadata": metadata or {},
            "translatable_blocks": blocks or [{"type": "text", "content": "Hello"}],
            "code_blocks": code_blocks or [],
        },
    }


import tempfile


@pytest.fixture()
def builder(workdir):
    return StaticSiteBuilder(output_dir=str(workdir / "out"))


class TestBuildSite:
    def test_generates_page_with_escaped_text(self, builder, workdir):
        doc = _translated_doc(
            "/docs/README.md",
            blocks=[{"type": "text", "content": "<script>alert('xss')</script>"}],
            metadata={"title": "My Doc"},
        )
        result = builder.build_site("proj", [doc], "fr", source_lang="en")
        assert result["status"] == "success"
        assert result["total_pages"] == 1

        site_dir = Path(result["site_dir"])
        page = site_dir / "README.html"
        assert page.exists()
        html = page.read_text(encoding="utf-8")
        assert "<script>alert('xss')</script>" not in html
        assert "&lt;script&gt;" in html

    def test_skips_failed_documents(self, builder):
        docs = [_translated_doc("/a.md"), {"status": "error", "message": "bad"}]
        result = builder.build_site("proj", docs, "de")
        assert result["total_pages"] == 1

    def test_index_lists_all_pages(self, builder):
        docs = [_translated_doc("/first.md"), _translated_doc("/second.md")]
        result = builder.build_site("proj", docs, "es")
        index = Path(result["site_dir"]) / "index.html"
        html = index.read_text(encoding="utf-8")
        assert "first.html" in html
        assert "second.html" in html

    def test_index_escapes_malicious_titles(self, builder):
        doc = _translated_doc('/<img src=x onerror="alert(1)">.md')
        result = builder.build_site("proj", [doc], "es")
        index = Path(result["site_dir"]) / "index.html"
        html = index.read_text(encoding="utf-8")
        assert 'onerror="alert(1)"' not in html
        assert "&lt;img" in html

    def test_code_blocks_escaped_in_document(self, builder):
        doc = _translated_doc(
            "/c.md",
            blocks=[],
            code_blocks=[{"type": "code", "content": "<script>alert(1)</script>"}],
        )
        result = builder.build_site("proj", [doc], "ja")
        page = Path(result["site_dir"]) / "c.html"
        html = page.read_text(encoding="utf-8")
        assert "&lt;script&gt;" in html

    def test_asset_css_copied(self, builder):
        result = builder.build_site("proj", [_translated_doc("/x.md")], "ko")
        assert (Path(result["site_dir"]) / "assets" / "style.css").exists()

    def test_build_error_returns_error_dict(self, builder, monkeypatch):
        def _boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(Path, "mkdir", _boom)
        result = builder.build_site("proj", [_translated_doc("/x.md")], "ko")
        assert result["status"] == "error"
        assert "disk full" in result["message"]

    def test_rebuild_overwrites_previous_site(self, builder):
        builder.build_site("proj", [_translated_doc("/x.md")], "zh")
        result = builder.build_site("proj", [_translated_doc("/y.md")], "zh")
        site = Path(result["site_dir"])
        assert (site / "y.html").exists()
        assert not (site / "x.html").exists()


class TestDownloadablePackage:
    def test_zip_contains_site_files(self, builder):
        result = builder.build_site("proj", [_translated_doc("/a.md")], "ar")
        pkg = builder.create_downloadable_package(result["site_dir"], "proj", "ar")
        assert pkg["status"] == "success"
        zip_path = Path(pkg["zip_path"])
        assert zip_path.exists()
        names = zipfile.ZipFile(zip_path).namelist()
        assert any("index.html" in n for n in names)
        assert any("style.css" in n for n in names)

    def test_missing_dir_returns_error(self, builder):
        # rglob over a nonexistent directory raises an OSError that the
        # builder catches and reports as an error package result
        from unittest.mock import patch

        with patch("pathlib.Path.rglob", side_effect=OSError("dir gone")):
            pkg = builder.create_downloadable_package("/no/such/dir", "proj", "ar")
        assert pkg["status"] == "error"
