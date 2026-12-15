"""SQLite access used by the shared query engine."""

from __future__ import annotations

from pathlib import Path

from .models import Page
from .sqlite_backend import SQLiteBackend as Backend

_backend: Backend | None = None


def configure_backend(backend: Backend) -> None:
    global _backend
    if _backend is not None and _backend is not backend:
        _backend.close()
    _backend = backend


def current_backend() -> Backend:
    if _backend is None:
        raise RuntimeError("document-search backend was not configured")
    return _backend


def skill_root() -> Path:
    return current_backend().skill_root


def load_records() -> list[dict]:
    return current_backend().load_records()


def load_search_content_index() -> dict[str, str]:
    return current_backend().load_search_content_index()


def load_page_content(relative_path: str) -> str:
    return current_backend().load_page_content(relative_path)


def load_pages(
    selected: list[tuple[dict, int]], include_content: bool = True
) -> list[Page]:
    return current_backend().load_pages(selected, include_content)

