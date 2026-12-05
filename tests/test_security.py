"""
tests/test_security.py — Security hardening verification for LinguaDocs.

These tests lock in the behavior of the input-validation hardening added
to ``backend/main.py`` and ``backend/modules/security_utils.py`` so that
regressions (a re-introduced path traversal, a permissive URL policy, or
a wildcard+CORS-credentials combo) are caught automatically.

Run from the repo root:

    python -m pytest tests/ -q
"""
import sys
from pathlib import Path

import pytest

# Make the backend importable when tests run from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from fastapi.testclient import TestClient

from main import app, ALLOWED_ORIGINS  # noqa: E402
from modules.security_utils import (  # noqa: E402
    REASON_PATH_TRAVERSAL,
    REASON_URL_INVALID,
    REASON_URL_NOT_ALLOWED,
    safe_download_path,
    sanitize_target_path,
    validate_github_repo_url,
)

BASE = Path(__file__).resolve().parent.parent


@pytest.fixture
def client():
    """Fresh client for every test so module-level status is cross-checked."""
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# Download endpoint — path traversal (CWE-22)
# ---------------------------------------------------------------------------


class TestDownloadEndpoint:
    def test_legitimate_package_is_served(self, client, tmp_path, monkeypatch):
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        (downloads / "pkg_es_docs.zip").write_bytes(b"PK" * 4)
        import main
        monkeypatch.setattr(main, "DOWNLOADS_DIR", downloads)

        assert client.get("/api/download/pkg_es_docs.zip").status_code == 200

    def test_dotdot_traversal_is_rejected(self, client):
        # FastAPI's router decodes and normalises ``../`` segments before
        # they reach the handler, so the framework itself returns 404
        # (unmatched route) while the handler rejects deeper tricks; both
        # paths must deny access.
        response = client.get("/api/download/../backend/main.py")
        assert response.status_code == 404

    def test_encoded_dotdot_traversal_is_rejected(self, client):
        # %2E%2E is URL-decoded by the framework into ".." before the
        # endpoint sees it; the resolver must still reject it.
        response = client.get("/api/download/%2E%2E/backend/main.py")
        assert response.status_code == 404

    def test_absolute_path_is_rejected(self, client):
        response = client.get("/api/download/etc/passwd")
        assert response.status_code == 404

    def test_backslash_traversal_is_rejected(self, client):
        response = client.get("/api/download/..%5C..%5Cwindows")
        assert response.status_code == 404

    def test_traversal_inside_subfolder_is_rejected(self, client):
        response = client.get("/api/download/subfolder/../../backend/main.py")
        assert response.status_code == 404

    def test_empty_filename_is_rejected(self, client):
        response = client.get("/api/download/")
        assert response.status_code in (404, 422)


# ---------------------------------------------------------------------------
# Fetch endpoint — repository URL and target path validation
# ---------------------------------------------------------------------------


class TestFetchEndpoint:
    def test_non_github_url_is_rejected_with_400(self, client):
        response = client.post(
            "/api/fetch",
            json={"url": "https://evil.example/clone", "source_type": "github"},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_URL_NOT_ALLOWED

    def test_git_transport_is_rejected_with_400(self, client):
        response = client.post(
            "/api/fetch",
            json={"url": "git://github.com/owner/repo", "source_type": "github"},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_URL_NOT_ALLOWED

    def test_ssh_transport_is_rejected_with_400(self, client):
        response = client.post(
            "/api/fetch",
            json={"url": "ssh://github.com/owner/repo", "source_type": "github"},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_URL_NOT_ALLOWED

    def test_bare_github_url_without_repo_is_rejected(self, client):
        response = client.post(
            "/api/fetch", json={"url": "https://github.com", "source_type": "github"}
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_URL_INVALID

    def test_path_traversal_target_path_is_rejected(self, client):
        response = client.post(
            "/api/fetch",
            json={
                "url": "https://github.com/Alqudimi/LinguaDocs",
                "source_type": "github",
                "target_path": "docs/../../backend",
            },
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_PATH_TRAVERSAL

    def test_absolute_target_path_is_rejected(self, client):
        response = client.post(
            "/api/fetch",
            json={
                "url": "https://github.com/Alqudimi/LinguaDocs",
                "source_type": "github",
                "target_path": "/etc",
            },
        )
        assert response.status_code == 400
        assert response.json()["detail"] == REASON_PATH_TRAVERSAL

    def test_valid_target_path_is_accepted(self, client):
        """Sanity check: a clean target path must not be rejected."""
        response = client.post(
            "/api/fetch",
            json={
                "url": "https://github.com/Alqudimi/LinguaDocs",
                "source_type": "github",
                "target_path": "docs",
            },
        )
        # Validation must pass; the actual clone may still fail for
        # unrelated network reasons, but never with the traversal code.
        assert response.json().get("detail") != REASON_PATH_TRAVERSAL


# ---------------------------------------------------------------------------
# CORS hardening
# ---------------------------------------------------------------------------


class TestCors:
    def test_wildcard_origins_are_no_longer_allowed(self):
        assert ALLOWED_ORIGINS != ["*"]

    def test_only_explicit_trusted_origins(self):
        for origin in ALLOWED_ORIGINS:
            assert origin.startswith("http://localhost") or origin.startswith(
                "https://"
            )

    def test_credential_header_absent_for_unknown_origin(self, client, tmp_path):
        """Browsers must not see credentials leaked to an arbitrary origin."""
        response = client.get(
            "/", headers={"Origin": "https://evil.example"}
        )
        assert response.status_code == 200
        assert "access-control-allow-credentials" not in {
            k.lower() for k in response.headers
        } or response.headers.get("access-control-allow-origin") is None


# ---------------------------------------------------------------------------
# security_utils unit behavior (stable reason codes)
# ---------------------------------------------------------------------------


class TestSecurityUtils:
    def test_safe_download_rejects_empty(self, tmp_path):
        with pytest.raises(ValueError) as exc:
            safe_download_path(tmp_path, "")
        assert str(exc.value) == REASON_PATH_TRAVERSAL

    def test_safe_download_accepts_normal_package(self, tmp_path):
        resolved = safe_download_path(tmp_path, "proj_es_docs.zip")
        assert resolved.parent == tmp_path

    def test_url_allows_github_with_and_without_www(self):
        assert validate_github_repo_url("https://www.github.com/o/r") == (
            "https://www.github.com/o/r"
        )
        assert validate_github_repo_url("https://github.com/o/r.git") == (
            "https://github.com/o/r.git"
        )

    def test_url_rejects_non_github_hosts(self):
        with pytest.raises(ValueError) as exc:
            validate_github_repo_url("https://gitlab.com/o/r")
        assert str(exc.value) == REASON_URL_NOT_ALLOWED

    def test_target_path_none_passes_through(self, tmp_path):
        assert sanitize_target_path(None, tmp_path) is None

    def test_target_path_normal_is_kept(self, tmp_path):
        assert sanitize_target_path("docs/guides", tmp_path) == "docs/guides"

    def test_target_path_dotdot_rejected(self, tmp_path):
        with pytest.raises(ValueError) as exc:
            sanitize_target_path("docs/../../secret", tmp_path)
        assert str(exc.value) == REASON_PATH_TRAVERSAL

    def test_target_path_absolute_rejected(self, tmp_path):
        with pytest.raises(ValueError) as exc:
            sanitize_target_path("/tmp", tmp_path)
        assert str(exc.value) == REASON_PATH_TRAVERSAL
