"""Supabase Storage client for photos, videos, frames, and report images.

The bucket can remain private. The backend uses the service-role key to upload,
generate short-lived signed URLs, download fallback streams, and delete objects.
When Supabase env vars are not configured, callers fall back to the SQLite /
PostgreSQL blob columns used for local development.
"""

from __future__ import annotations

import logging
import os
from typing import Optional
from urllib.parse import quote

import requests

logger = logging.getLogger("beram.storage")


class SupabaseStorageError(RuntimeError):
    """Raised when a Supabase Storage operation fails."""


def _response_error(response: requests.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            message = payload.get("message") or payload.get("error") or payload.get("statusCode")
            if message:
                return str(message)[:300]
    except Exception:
        pass
    return (response.text or response.reason or "request failed")[:300]


class SupabaseStorage:
    def __init__(
        self,
        *,
        url: Optional[str] = None,
        service_key: Optional[str] = None,
        bucket: Optional[str] = None,
        timeout: tuple[float, float] = (10.0, 120.0),
    ):
        self.base_url = (
            url
            or os.environ.get("SUPABASE_URL")
            or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
            or ""
        ).strip().rstrip("/")
        self.service_key = (
            service_key
            or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            or ""
        ).strip()
        self.bucket = (
            bucket
            or os.environ.get("SUPABASE_STORAGE_BUCKET")
            or "road-media"
        ).strip().strip("/")
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.service_key and self.bucket)

    @property
    def provider_name(self) -> str:
        return "supabase" if self.configured else "database"

    def _headers(self, extra: Optional[dict] = None) -> dict:
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
        }
        if extra:
            headers.update(extra)
        return headers

    def _storage_url(self, suffix: str) -> str:
        return f"{self.base_url}/storage/v1{suffix}"

    def _object_url(self, path: str, bucket: Optional[str] = None) -> str:
        clean_path = path.lstrip("/")
        clean_bucket = (bucket or self.bucket).strip("/")
        return self._storage_url(
            f"/object/{quote(clean_bucket, safe='')}/{quote(clean_path, safe='/')}"
        )

    def _require_configured(self) -> None:
        if not self.configured:
            raise SupabaseStorageError(
                "Supabase Storage is not configured (SUPABASE_URL / "
                "SUPABASE_SERVICE_ROLE_KEY / SUPABASE_STORAGE_BUCKET)"
            )

    def upload(
        self,
        path: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        upsert: bool = False,
        bucket: Optional[str] = None,
    ) -> dict:
        self._require_configured()
        clean_path = path.lstrip("/")
        headers = self._headers(
            {
                "Content-Type": content_type,
                "x-upsert": "true" if upsert else "false",
            }
        )
        try:
            response = requests.post(
                self._object_url(clean_path, bucket),
                headers=headers,
                data=data,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SupabaseStorageError(f"Supabase upload connection failed: {exc}") from exc
        if not response.ok:
            raise SupabaseStorageError(
                f"Supabase upload failed ({response.status_code}): {_response_error(response)}"
            )
        return {
            "provider": "supabase",
            "bucket": (bucket or self.bucket).strip("/"),
            "path": clean_path,
        }

    def download(self, path: str, *, bucket: Optional[str] = None) -> tuple[bytes, str]:
        self._require_configured()
        try:
            response = requests.get(
                self._object_url(path, bucket),
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SupabaseStorageError(f"Supabase download connection failed: {exc}") from exc
        if not response.ok:
            raise SupabaseStorageError(
                f"Supabase download failed ({response.status_code}): {_response_error(response)}"
            )
        content_type = (
            response.headers.get("Content-Type") or "application/octet-stream"
        )
        return response.content, content_type

    def download_stream(self, path: str, *, bucket: Optional[str] = None):
        """Return ``(content_type, chunk_iterator)`` for streaming large media."""
        self._require_configured()
        try:
            response = requests.get(
                self._object_url(path, bucket),
                headers=self._headers(),
                stream=True,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SupabaseStorageError(f"Supabase download connection failed: {exc}") from exc
        if not response.ok:
            status = response.status_code
            message = _response_error(response)
            response.close()
            raise SupabaseStorageError(
                f"Supabase download failed ({status}): {message}"
            )
        content_type = (
            response.headers.get("Content-Type") or "application/octet-stream"
        )

        def chunks():
            try:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if chunk:
                        yield chunk
            finally:
                response.close()

        return content_type, chunks()

    def signed_url(
        self,
        path: str,
        *,
        expires_in: int = 3600,
        bucket: Optional[str] = None,
    ) -> str:
        self._require_configured()
        clean_path = path.lstrip("/")
        clean_bucket = (bucket or self.bucket).strip("/")
        url = self._storage_url(
            f"/object/sign/{quote(clean_bucket, safe='')}/{quote(clean_path, safe='/')}"
        )
        try:
            response = requests.post(
                url,
                headers=self._headers({"Content-Type": "application/json"}),
                json={"expiresIn": int(expires_in)},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SupabaseStorageError(f"Supabase signed URL connection failed: {exc}") from exc
        if not response.ok:
            raise SupabaseStorageError(
                f"Supabase signed URL failed ({response.status_code}): {_response_error(response)}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise SupabaseStorageError("Supabase signed URL returned invalid JSON") from exc
        signed = payload.get("signedURL") or payload.get("signedUrl")
        if not isinstance(signed, str) or not signed:
            raise SupabaseStorageError("Supabase signed URL response missing signedURL")
        if signed.startswith("http://") or signed.startswith("https://"):
            return signed
        if not signed.startswith("/"):
            signed = "/" + signed
        if signed.startswith("/storage/v1/"):
            return f"{self.base_url}{signed}"
        return self._storage_url(signed)

    def delete(self, path: str, *, bucket: Optional[str] = None) -> bool:
        self._require_configured()
        try:
            response = requests.delete(
                self._object_url(path, bucket),
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SupabaseStorageError(f"Supabase delete connection failed: {exc}") from exc
        if response.status_code == 404:
            return False
        if not response.ok:
            raise SupabaseStorageError(
                f"Supabase delete failed ({response.status_code}): {_response_error(response)}"
            )
        return True


storage = SupabaseStorage()
