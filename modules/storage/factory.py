"""Storage adapter factory selecting Local Dev Storage or Azure Blob Storage."""

from __future__ import annotations

from flask import current_app

from modules.storage.azure_adapter import AzureBlobStorageAdapter
from modules.storage.base import StorageAdapter, StorageBackendError
from modules.storage.local_adapter import LocalDevStorageAdapter


def get_storage_service(backend: str | None = None) -> StorageAdapter:
    """Return an active StorageAdapter matching the requested or configured backend.

    When serving an existing note version, callers pass `version["storage_backend"]`
    so files uploaded under `local` stay readable even after switching to `azure`!
    """
    cfg = current_app.config
    target = (backend or cfg["STORAGE_BACKEND"]).strip().lower()

    if target == "azure":
        return AzureBlobStorageAdapter(
            connection_string=cfg["AZURE_STORAGE_CONNECTION_STRING"],
            container_name=cfg["AZURE_STORAGE_CONTAINER_NAME"],
            sas_expiry_minutes=cfg["AZURE_SAS_EXPIRY_MINUTES"],
        )
    if target == "local":
        return LocalDevStorageAdapter(cfg["LOCAL_UPLOAD_DIR"])
    raise StorageBackendError(f"Unsupported storage backend: {target}")
