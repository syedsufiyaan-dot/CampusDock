"""Microsoft Azure Blob Storage adapter for CampusDock.

Uses a private blob container and generates short-lived Shared Access Signature
(SAS) URLs server-side. Never exposes storage keys or connection strings to the
browser, and never fakes success when Azure credentials are missing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import BinaryIO
from urllib.parse import quote

from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.storage.blob import (
    BlobSasPermissions,
    BlobServiceClient,
    ContentSettings,
    generate_blob_sas,
)

from modules.storage.base import StorageAdapter, StorageBackendError


class AzureBlobStorageAdapter(StorageAdapter):
    """Stores academic documents in a private Microsoft Azure Blob container."""

    backend_name = "azure"

    def __init__(
        self,
        connection_string: str,
        container_name: str,
        sas_expiry_minutes: int = 15,
    ) -> None:
        if not connection_string or not container_name:
            raise StorageBackendError(
                "Azure Blob Storage is not configured. Set AZURE_STORAGE_CONNECTION_STRING "
                "and AZURE_STORAGE_CONTAINER_NAME in your .env file."
            )
        self.connection_string = connection_string
        self.container_name = container_name
        self.sas_expiry_minutes = max(1, int(sas_expiry_minutes))
        self._service_client = BlobServiceClient.from_connection_string(connection_string)
        self._container_client = self._service_client.get_container_client(container_name)
        self._ensure_private_container()

    def _ensure_private_container(self) -> None:
        """Create the container privately if it doesn't exist yet."""
        try:
            if not self._container_client.exists():
                self._container_client.create_container(public_access=None)
        except AzureError as exc:
            raise StorageBackendError(f"Azure container initialization failed: {exc}") from exc

    def _parse_account_credentials(self) -> tuple[str, str]:
        """Extract AccountName and AccountKey from the connection string for SAS signing."""
        parts = dict(
            item.split("=", 1) for item in self.connection_string.split(";") if "=" in item
        )
        account_name = parts.get("AccountName", "")
        account_key = parts.get("AccountKey", "")
        if not account_name or not account_key:
            raise StorageBackendError(
                "Connection string must include AccountName and AccountKey to sign SAS URLs."
            )
        return account_name, account_key

    def save(self, storage_key: str, stream: BinaryIO, content_type: str) -> int:
        stream.seek(0)
        data = stream.read()
        try:
            blob_client = self._container_client.get_blob_client(storage_key)
            blob_client.upload_blob(
                data,
                overwrite=False,
                content_settings=ContentSettings(content_type=content_type),
            )
            return len(data)
        except AzureError as exc:
            raise StorageBackendError(f"Azure upload failed: {exc}") from exc

    def read_bytes(self, storage_key: str) -> bytes:
        try:
            blob_client = self._container_client.get_blob_client(storage_key)
            return blob_client.download_blob().readall()
        except ResourceNotFoundError as exc:
            raise StorageBackendError("Requested blob was not found in Azure Storage.") from exc
        except AzureError as exc:
            raise StorageBackendError(f"Azure download failed: {exc}") from exc

    def delete(self, storage_key: str) -> None:
        try:
            blob_client = self._container_client.get_blob_client(storage_key)
            if blob_client.exists():
                blob_client.delete_blob()
        except AzureError as exc:
            raise StorageBackendError(f"Azure delete failed: {exc}") from exc

    def get_download_url(self, storage_key: str, filename: str, inline: bool = False) -> str | None:
        account_name, account_key = self._parse_account_credentials()
        disposition_type = "inline" if inline else "attachment"
        safe_name = quote(filename)
        expiry = datetime.now(timezone.utc) + timedelta(minutes=self.sas_expiry_minutes)
        sas_token = generate_blob_sas(
            account_name=account_name,
            container_name=self.container_name,
            blob_name=storage_key,
            account_key=account_key,
            permission=BlobSasPermissions(read=True),
            expiry=expiry,
            content_disposition=f"{disposition_type}; filename*=UTF-8''{safe_name}",
        )
        blob_client = self._container_client.get_blob_client(storage_key)
        return f"{blob_client.url}?{sas_token}"

    def exists(self, storage_key: str) -> bool:
        try:
            return self._container_client.get_blob_client(storage_key).exists()
        except AzureError:
            return False
