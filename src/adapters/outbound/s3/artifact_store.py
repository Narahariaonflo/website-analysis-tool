"""S3-compatible artifact store for docker/staging/production."""

from __future__ import annotations

from hashlib import sha256
from typing import Any, Callable, Optional

from adapters.outbound.storage_keys import tenant_run_artifact_key, tenant_run_prefix
from domain.exceptions.errors import ValidationError
from ports.outbound.artifact_store import ArtifactMetadata, ArtifactStorePort


class S3ArtifactStore(ArtifactStorePort):
    """Store private, checksum-verified, immutable artifacts."""

    def __init__(
        self,
        bucket: str,
        client_factory: Optional[Callable[[], Any]] = None,
        key_prefix: str = "artifacts",
        endpoint_url: Optional[str] = None,
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        region_name: str = "us-east-1",
    ) -> None:
        """Store bucket identity and injectable/configurable client factory."""
        if not bucket.strip():
            raise ValidationError("S3_BUCKET must not be empty for object storage")
        self._bucket = bucket
        self._key_prefix = key_prefix.strip("/")
        self._endpoint_url = endpoint_url
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._region_name = region_name
        self._client_factory = client_factory or self._build_client

    def save_text(self, relative_path: str, content: str) -> str:
        """Persist UTF-8 text and return the object URI."""
        return self.save_bytes(relative_path, content.encode("utf-8"))

    def read_text(self, relative_path: str) -> str:
        """Load UTF-8 text from object storage."""
        return self.read_bytes(relative_path).decode("utf-8")

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        """Persist a private object once and verify its checksum."""
        key = self._key(relative_path)
        digest = sha256(content).hexdigest()
        client = self._client_factory()
        if self._head_object(client, key) is not None:
            raise ValidationError("artifact object is immutable")
        client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ACL="private",
            ContentType="application/octet-stream",
            Metadata={"sha256": digest, "immutable": "true"},
        )
        stored = self.read_bytes(relative_path)
        if sha256(stored).hexdigest() != digest:
            self.delete(relative_path)
            raise ValidationError("artifact checksum mismatch")
        return f"s3://{self._bucket}/{key}"

    def read_bytes(self, relative_path: str) -> bytes:
        """Load binary content and verify the stored checksum."""
        key = self._key(relative_path)
        client = self._client_factory()
        try:
            response = client.get_object(Bucket=self._bucket, Key=key)
        except Exception as exc:
            if self._is_missing(exc):
                raise ValidationError("artifact object not found") from exc
            raise
        body = response["Body"].read()
        expected = (response.get("Metadata") or {}).get("sha256")
        if expected and sha256(body).hexdigest() != expected:
            self.delete(relative_path)
            raise ValidationError("artifact checksum mismatch")
        return body

    def head(self, relative_path: str) -> Optional[ArtifactMetadata]:
        """Return checksum metadata when the object exists."""
        key = self._key(relative_path)
        response = self._head_object(self._client_factory(), key)
        if response is None:
            return None
        metadata = response.get("Metadata") or {}
        return ArtifactMetadata(
            checksum_sha256=str(metadata.get("sha256", "")),
            size_bytes=int(response.get("ContentLength") or 0),
            content_type=str(response.get("ContentType") or "application/octet-stream"),
        )

    def delete(self, relative_path: str) -> None:
        """Idempotently delete an object key."""
        key = self._key(relative_path)
        self._client_factory().delete_object(Bucket=self._bucket, Key=key)

    def read_reference(self, storage_ref: str) -> bytes:
        """Load bytes from an s3://bucket/key reference."""
        return self.read_bytes(self._relative_from_reference(storage_ref))

    def delete_reference(self, storage_ref: str) -> None:
        """Idempotently delete from an s3://bucket/key reference."""
        self.delete(self._relative_from_reference(storage_ref))

    def delete_prefix(self, tenant_id: str, run_id: str) -> None:
        """Delete every object under one tenant/run prefix."""
        prefix = f"{self._key_prefix}/{tenant_run_prefix(tenant_id, run_id)}/"
        client = self._client_factory()
        continuation: Optional[str] = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self._bucket, "Prefix": prefix}
            if continuation:
                kwargs["ContinuationToken"] = continuation
            response = client.list_objects_v2(**kwargs)
            for item in response.get("Contents") or ():
                key = item.get("Key")
                if key:
                    client.delete_object(Bucket=self._bucket, Key=key)
            if not response.get("IsTruncated"):
                break
            continuation = response.get("NextContinuationToken")

    def ping(self) -> None:
        """Require the configured bucket to exist."""
        self._client_factory().head_bucket(Bucket=self._bucket)

    def _relative_from_reference(self, storage_ref: str) -> str:
        """Convert an s3 URI into the tenant-scoped relative key."""
        prefix = f"s3://{self._bucket}/{self._key_prefix}/"
        if not storage_ref.startswith(prefix):
            raise ValidationError("artifact storage_ref is not owned by this store")
        return storage_ref[len(prefix) :]

    def _key(self, relative_path: str) -> str:
        """Build a tenant-scoped object key below the artifact prefix."""
        return f"{self._key_prefix}/{tenant_run_artifact_key(relative_path)}"

    def _head_object(self, client: Any, key: str) -> Optional[dict[str, Any]]:
        """Return HeadObject output or None when the key is missing."""
        try:
            return client.head_object(Bucket=self._bucket, Key=key)
        except Exception as exc:
            if self._is_missing(exc):
                return None
            raise

    @staticmethod
    def _is_missing(exc: Exception) -> bool:
        """Detect S3 missing-object errors from boto3 or test doubles."""
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        return code in {"404", "NoSuchKey", "NotFound"} or isinstance(exc, KeyError)

    def _build_client(self) -> Any:
        """Create a boto3 S3 client for AWS or S3-compatible endpoints."""
        try:
            import boto3
            from botocore.client import Config
        except ImportError as exc:
            raise ValidationError(
                "boto3 is required for docker/staging/production artifact storage",
            ) from exc
        client_config = Config(signature_version="s3v4")
        if self._endpoint_url:
            client_config = Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            )
        kwargs: dict[str, Any] = {
            "service_name": "s3",
            "region_name": self._region_name,
            "config": client_config,
        }
        if self._endpoint_url:
            kwargs["endpoint_url"] = self._endpoint_url
        if self._access_key_id and self._secret_access_key:
            kwargs["aws_access_key_id"] = self._access_key_id
            kwargs["aws_secret_access_key"] = self._secret_access_key
        return boto3.client(**kwargs)
