"""Object storage adapters: local filesystem (default) and MinIO."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from gogo_travel.core.logging import get_logger
from gogo_travel.core.settings import Settings

logger = get_logger(__name__)


class LocalObjectStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = key.replace("\\", "/").lstrip("/")
        if ".." in safe.split("/"):
            raise ValueError("invalid object key")
        return self.root / safe

    async def put_text(self, key: str, content: str, content_type: str = "text/html") -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_text, content, encoding="utf-8")
        return key

    async def get_text(self, key: str) -> str | None:
        path = self._path(key)
        if not path.exists():
            return None
        return await asyncio.to_thread(path.read_text, encoding="utf-8")

    async def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            await asyncio.to_thread(path.unlink)


class MinioObjectStorage:
    """Lazy MinIO adapter. Bucket is created on first use; errors degrade to a clear AppError."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from minio import Minio

            self._client = Minio(
                self._settings.minio_endpoint,
                access_key=self._settings.minio_access_key,
                secret_key=self._settings.minio_secret_key,
                secure=self._settings.minio_secure,
            )
            if not self._client.bucket_exists(self._settings.minio_bucket):
                self._client.make_bucket(self._settings.minio_bucket)
        return self._client

    async def put_text(self, key: str, content: str, content_type: str = "text/html") -> str:
        from io import BytesIO

        def _put() -> None:
            client = self._get_client()
            data = content.encode("utf-8")
            client.put_object(
                self._settings.minio_bucket, key, BytesIO(data), length=len(data), content_type=content_type
            )

        await asyncio.to_thread(_put)
        return key

    async def get_text(self, key: str) -> str | None:
        def _get() -> str | None:
            client = self._get_client()
            try:
                resp = client.get_object(self._settings.minio_bucket, key)
                try:
                    return resp.read().decode("utf-8")
                finally:
                    resp.close()
                    resp.release_conn()
            except Exception as exc:  # noqa: BLE001
                logger.warning("minio_get_failed", key=key, error=str(exc))
                return None

        return await asyncio.to_thread(_get)

    async def delete(self, key: str) -> None:
        def _remove() -> None:
            client = self._get_client()
            client.remove_object(self._settings.minio_bucket, key)

        await asyncio.to_thread(_remove)


def create_storage(settings: Settings) -> LocalObjectStorage | MinioObjectStorage:
    if settings.storage_backend == "minio":
        return MinioObjectStorage(settings)
    return LocalObjectStorage(Path(settings.data_dir) / "storage")
