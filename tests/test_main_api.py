"""Integration tests for backend.main FastAPI app — mocked modules."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import main
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path):
    patchers = [
        patch("main.fetcher"),
        patch("main.parser"),
        patch("main.translator"),
        patch("main.builder"),
        patch("main.FRONTEND_DIR", tmp_path / "nonexistent"),
        patch("main.Path"),
    ]
    from pathlib import Path as RealPath

    with patchers[0], patchers[1], patchers[2], patchers[3], patchers[4], patchers[5]:
        # main.Path is used throughout the module; make it behave like the
        # real Path so module init (BASE_DIR, mount, etc.) still works
        main.Path.side_effect = lambda s, *args, **kwargs: RealPath(s, *args, **kwargs)
        yield TestClient(main.app)


class TestRootEndpoints:
    def test_root_returns_api_info(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert "endpoints" in response.json()

    def test_languages_lists_supported(self, tmp_path):
        # translator must NOT be patched here — we want the real engine's
        # language list (mocking is only needed for endpoints that invoke it)
        with (
            patch("main.fetcher"),
            patch("main.parser"),
            patch("main.builder"),
            patch("main.FRONTEND_DIR", tmp_path / "nonexistent"),
            TestClient(main.app) as real_client,
        ):
            data = real_client.get("/api/languages").json()
        assert "languages" in data
        assert "ar" in data["languages"]

    def test_unknown_project_returns_404(self, client):
        response = client.get("/api/status/unknown-id")
        assert response.status_code == 404


class TestDownloadValidation:
    """The download endpoint validates package filenames to prevent path
    traversal. We test the handler directly with an ASGI transport so the
    filename reaches the handler without being normalised away by the
    routing layer (TestClient pre-normalises the path, hiding the check)."""

    @pytest.mark.asyncio
    async def test_path_traversal_rejected(self, tmp_path):
        response = await self._call_download("/api/download/..%2F..%2Fetc%2Fpasswd")
        assert response["status"] == 400

    @pytest.mark.asyncio
    async def test_absolute_path_rejected(self, tmp_path):
        response = await self._call_download("/api/download/%2Fetc%2Fpasswd")
        assert response["status"] == 400

    @pytest.mark.asyncio
    async def test_dot_dot_raw_rejected(self, tmp_path):
        response = await self._call_download("/api/download/../../../etc/passwd")
        # The raw traversal is blocked: either our handler rejects it (400)
        # or the routing layer's path normalisation prevents it from
        # matching the download route at all (404) — both defeat the exploit
        assert response["status"] in (400, 404)
        assert b"PK" != response["body"]

    @pytest.mark.asyncio
    async def test_valid_filename_missing_file_returns_404(self, tmp_path):
        response = await self._call_download("/api/download/missing.zip")
        assert response["status"] == 404

    @pytest.mark.asyncio
    async def test_existing_file_served(self, tmp_path):
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        (downloads / "good_package.zip").write_bytes(b"PK")
        with patch("main.Path") as mock_path:
            from pathlib import Path as RealPath

            mock_path.side_effect = lambda s: (
                downloads.resolve() if s == "downloads" else RealPath(s)
            )
            response = await self._call_download("/api/download/good_package.zip")
        assert response["status"] == 200
        assert response["body"] == b"PK"

    @staticmethod
    async def _call_download(path: str):
        """Call the app with a raw, non-normalised path via the ASGI API."""
        received = {}

        async def send(message):
            received.update(message)

        async def recv():
            return {"type": "http.request", "body": b"", "more_body": False}

        with (
            patch("main.fetcher"),
            patch("main.parser"),
            patch("main.translator"),
            patch("main.builder"),
        ):
            await main.app(
                {
                    "type": "http",
                    "method": "GET",
                    "path": path,
                    "raw_path": path.encode(),
                    "headers": [(b"host", b"localhost")],
                    "query_string": b"",
                },
                recv,
                send,
            )
        return {
            "status": received.get("status"),
            "body": received.get("body", b""),
        }

    @staticmethod
    def _patch_downloads(tmp_path: Path):
        """Point the downloads folder used by the endpoint at a tmp directory."""
        patcher = patch("main.Path")
        mock_path = patcher.start()

        real_downloads = tmp_path / "downloads"

        from pathlib import Path as RealPath

        def _resolver(path_str):
            if str(path_str) == "downloads":
                return real_downloads.resolve()
            return RealPath(path_str)

        mock_path.side_effect = _resolver
        return patcher


class TestFetchValidation:
    def test_invalid_source_type_rejected(self, client):
        response = client.post(
            "/api/fetch", json={"url": "https://example.com", "source_type": "ftp"}
        )
        # The handler validates source_type explicitly (HTTP 400) and never
        # invokes the fetcher for unsupported values
        assert response.status_code == 400
        assert "Invalid source type" in response.json()["detail"]
