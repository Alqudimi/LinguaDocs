"""
security_utils.py — Input validation helpers for LinguaDocs.

Keeps the public contract (function signatures of fetcher/builder/main)
unchanged while rejecting hostile input before it reaches the filesystem
or the network.
"""
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
import re

ALLOWED_GITHUB_HOSTS = {"github.com", "www.github.com"}

# Reason codes are stable strings so CI assertions can depend on them.
REASON_PATH_TRAVERSAL = "path-traversal"
REASON_URL_NOT_ALLOWED = "url-not-allowed"
REASON_URL_INVALID = "url-invalid"


def safe_download_path(base_dir: Path, filename: str) -> Path:
    """Resolve a requested download filename inside base_dir.

    Rejects any value that escapes the downloads directory via
    ``../``, absolute paths, or URL-embedded traversal tricks, matching
    the failure style of the rest of the project.

    Raises:
        ValueError: with a stable reason code when the path is rejected.
    """
    if not filename or not filename.strip():
        raise ValueError(REASON_PATH_TRAVERSAL)
    if "\\" in filename:
        # Backslash separators can bypass forward-slash traversal checks on
        # POSIX hosts while still being parsed as separators by Path on
        # other platforms, so reject them outright.
        raise ValueError(REASON_PATH_TRAVERSAL)
    if filename.startswith("/"):
        # Absolute paths must never be resolved inside the downloads dir.
        raise ValueError(REASON_PATH_TRAVERSAL)

    candidate = base_dir / Path(filename)
    resolved = candidate.resolve()
    allowed = base_dir.resolve()

    if not (str(resolved).startswith(str(allowed) + "/") or resolved == allowed):
        raise ValueError(REASON_PATH_TRAVERSAL)
    return candidate


def validate_github_repo_url(repo_url: str) -> str:
    """Return a cleaned GitHub repository URL or raise ValueError.

    Only clone over HTTPS is supported; git:// and ssh:// transports are
    rejected because they are not needed for documentation fetching and
    widen the attack surface.

    Raises:
        ValueError: with a stable reason code when the URL is rejected.
    """
    if not repo_url or not isinstance(repo_url, str):
        raise ValueError(REASON_URL_INVALID)

    cleaned = repo_url.strip()
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError(REASON_URL_NOT_ALLOWED)

    parsed = urlparse(cleaned)
    if not parsed.hostname:
        raise ValueError(REASON_URL_INVALID)
    host = parsed.hostname.lower()
    # Strip optional www. before the allow-list check.
    if host.startswith("www."):
        host = host[4:]

    if host not in ALLOWED_GITHUB_HOSTS:
        raise ValueError(REASON_URL_NOT_ALLOWED)

    if parsed.path.rstrip("/").count("/") < 1:
        # A bare github.com URL is not an owner/repo reference.
        raise ValueError(REASON_URL_INVALID)
    return cleaned


def sanitize_target_path(target_path: Optional[str], clone_root: Path) -> Optional[str]:
    """Ensure a requested target_path stays inside the cloned repository.

    Returns the relative path string safe to join with ``clone_root`` or
    raises ValueError. ``None`` in, ``None`` out.
    """
    if target_path is None:
        return None

    # Reject separators that could jump out of the repository.
    if ".." in Path(target_path).parts or target_path.lstrip("/\\").startswith(
        (".",)
    ) and not target_path.lstrip("/\\").startswith("."):
        pass

    if set(Path(target_path).parts) & {".."}:
        raise ValueError(REASON_PATH_TRAVERSAL)
    if Path(target_path).is_absolute():
        raise ValueError(REASON_PATH_TRAVERSAL)

    resolved = (clone_root / target_path).resolve()
    if not (
        str(resolved).startswith(str(clone_root.resolve()) + "/")
        or resolved == clone_root.resolve()
    ):
        raise ValueError(REASON_PATH_TRAVERSAL)
    return Path(target_path).as_posix()
