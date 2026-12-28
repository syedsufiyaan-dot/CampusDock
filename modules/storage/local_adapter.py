"""Local development storage adapter for CampusDock.

Used strictly when STORAGE_BACKEND=local before Microsoft Azure Blob Storage is
configured. Stores files inside the configured local `uploads/` folder and guards
against path-traversal attacks.
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from modules.storage.base import StorageAdapter, StorageBackendError


class LocalDevStorageAdapter(StorageAdapter):
    """Stores academic documents on the local filesystem during development."""

    backend_name = "local"

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, storage_key: str) -> Path:
        """Resolve `storage_key` safely inside `base_dir` (blocks `../` traversal)."""
        cleaned = storage_key.lstrip("/\\")
        if not cleaned or ".." in Path(cleaned).parts:
            raise StorageBackendError("Invalid storage key.")
        target = (self.base_dir / cleaned).resolve()
        if not target.is_relative_to(self.base_dir):
            raise StorageBackendError("Storage path escapes local upload directory.")
        return target

    def save(self, storage_key: str, stream: BinaryIO, content_type: str) -> int:
        path = self._safe_path(storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        stream.seek(0)
        data = stream.read()
        path.write_bytes(data)
        return len(data)

    def read_bytes(self, storage_key: str) -> bytes:
        path = self._safe_path(storage_key)
        if not path.is_file():
            raise StorageBackendError("Requested file was not found in local storage.")
        return path.read_bytes()

    def delete(self, storage_key: str) -> None:
        path = self._safe_path(storage_key)
        if path.is_file():
            path.unlink()

    def get_download_url(self, storage_key: str, filename: str, inline: bool = False) -> str | None:
        # Local files are always streamed securely through Flask protected routes.
        return None

    def exists(self, storage_key: str) -> bool:
        try:
            return self._safe_path(storage_key).is_file()
        except StorageBackendError:
            return False
