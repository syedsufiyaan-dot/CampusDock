"""Abstract interface for CampusDock document storage backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import BinaryIO


class StorageBackendError(RuntimeError):
    """Raised when a storage backend is misconfigured or encounters an I/O failure."""


class StorageAdapter(ABC):
    """Common contract shared by LocalDevStorageAdapter and AzureBlobStorageAdapter."""

    backend_name: str

    @abstractmethod
    def save(self, storage_key: str, stream: BinaryIO, content_type: str) -> int:
        """Persist bytes from `stream` under `storage_key`. Returns bytes written."""

    @abstractmethod
    def read_bytes(self, storage_key: str) -> bytes:
        """Read and return raw document bytes for protected streaming."""

    @abstractmethod
    def delete(self, storage_key: str) -> None:
        """Delete a stored object if it exists."""

    @abstractmethod
    def get_download_url(self, storage_key: str, filename: str, inline: bool = False) -> str | None:
        """Return a short-lived signed URL when supported (Azure SAS), else None."""

    @abstractmethod
    def exists(self, storage_key: str) -> bool:
        """Return True if the object exists in this storage backend."""
