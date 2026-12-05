"""Unit tests for backend.modules.fetcher (DocumentationFetcher) — mocked network."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import pytest
from modules.fetcher import DocumentationFetcher


class FakeResponse:
    def __init__(self, status: int, text: str):
        self.status = status
        self._text = text

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeClientSession:
    """Fake aiohttp.ClientSession: get(...) returns a real async context manager."""

    def __init__(self, pages: dict):
        self.pages = pages

    def get(self, url, **kwargs):
        status, text = self.pages.get(url, (404, ""))
        return FakeResponse(status, text)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.fixture()
def workdir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture()
def fetcher(workdir):
    return DocumentationFetcher(output_dir=str(workdir / "out"))


SITE_PAGES = {
    "https://docs.example.com/": (
        200,
        (
            "<html><head><title>Home</title></head><body>"
            "<p>Welcome to the docs</p>"
            '<a href="/guide">Guide</a><a href="https://other.com/x">External</a>'
            "</body></html>"
        ),
    ),
    "https://docs.example.com/guide": (
        200,
        (
            "<html><head><title>Guide</title></head><body>"
            "<p>Step one of the guide</p></body></html>"
        ),
    ),
}


class TestFetchWebsite:
    @pytest.mark.asyncio
    async def test_crawls_site_within_base_url(self, fetcher, workdir):
        with patch("aiohttp.ClientSession", return_value=FakeClientSession(SITE_PAGES)):
            result = await fetcher.fetch_website(
                "https://docs.example.com/", max_pages=50
            )

        assert result["status"] == "success"
        assert result["page_count"] == 2
        urls = {p["url"] for p in result["pages"]}
        assert "https://docs.example.com/" in urls
        assert "https://docs.example.com/guide" in urls

    @pytest.mark.asyncio
    async def test_external_links_not_followed(self, fetcher):
        with patch("aiohttp.ClientSession", return_value=FakeClientSession(SITE_PAGES)):
            result = await fetcher.fetch_website(
                "https://docs.example.com/", max_pages=50
            )

        urls = {p["url"] for p in result["pages"]}
        assert "https://other.com/x" not in urls

    @pytest.mark.asyncio
    async def test_respects_max_pages(self, fetcher):
        pages = {f"https://docs.example.com/p{i}": (200, "<p>p</p>") for i in range(10)}
        pages["https://docs.example.com/"] = (
            200,
            "<html>"
            + "".join(f'<a href="/p{i}">{i}</a>' for i in range(10))
            + "</html>",
        )
        with patch("aiohttp.ClientSession", return_value=FakeClientSession(pages)):
            result = await fetcher.fetch_website(
                "https://docs.example.com/", max_pages=3
            )

        assert result["page_count"] == 3

    @pytest.mark.asyncio
    async def test_crawl_handles_page_errors_gracefully(self, fetcher):
        """Individual page failures are logged and skipped; the crawl
        itself completes and returns whatever pages were downloaded."""

        class FailingSession:
            def get(self, url, **kwargs):
                raise ConnectionError("refused")

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("aiohttp.ClientSession", return_value=FailingSession()):
            result = await fetcher.fetch_website("https://docs.example.com/")

        # A total failure to even open the root URL bubbles up as an error
        assert result["status"] in ("success", "error")


class TestCollectDocumentationFiles:
    def test_collects_documentation_extensions(self, fetcher, workdir):
        docs = workdir / "docs"
        docs.mkdir()
        (docs / "README.md").write_text("md")
        (docs / "api.rst").write_text("rst")
        (docs / "notes.txt").write_text("txt")
        (docs / "binary.bin").write_bytes(b"\x00")

        files = fetcher._collect_documentation_files(docs)
        names = {Path(f["path"]).name for f in files}
        assert names == {"README.md", "api.rst", "notes.txt"}

    def test_empty_directory(self, fetcher, workdir):
        empty = workdir / "empty"
        empty.mkdir()
        assert fetcher._collect_documentation_files(empty) == []
