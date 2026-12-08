from urllib.parse import quote

import boto3
from anyio import to_thread
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ..core.config import Settings


class ObjectStorageUnavailable(Exception):
    pass


class ObjectStore:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.object_store_bucket
        self.client = self._client(settings, settings.object_store_endpoint)
        self.signer = None
        if settings.object_store_download_endpoint:
            self.signer = self._client(settings, str(settings.object_store_download_endpoint))

    @staticmethod
    def _client(settings: Settings, endpoint: str | None):
        return boto3.client(
            "s3", endpoint_url=endpoint,
            aws_access_key_id=settings.object_store_access_key,
            aws_secret_access_key=settings.object_store_secret_key.get_secret_value(),
            region_name="us-east-1",
            config=Config(
                signature_version="s3v4", connect_timeout=3, read_timeout=30,
                retries={"total_max_attempts": 2}, s3={"addressing_style": "path"},
            ),
        )

    def presign_download(self, key: str, filename: str, expires_in: int) -> str:
        if self.signer is None:
            raise ObjectStorageUnavailable
        try:
            return self.signer.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentDisposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
                },
                ExpiresIn=expires_in,
            )
        except (ClientError, BotoCoreError) as exc:
            raise ObjectStorageUnavailable from exc

    async def put(self, key: str, content: bytes, media_type: str) -> None:
        def upload() -> None:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=content, ContentType=media_type)

        try:
            await to_thread.run_sync(upload)
        except (ClientError, BotoCoreError) as exc:
            raise ObjectStorageUnavailable from exc

    async def read(self, key: str, max_bytes: int) -> bytes:
        def download() -> bytes:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
            try:
                return body.read(max_bytes + 1)
            finally:
                body.close()

        try:
            return await to_thread.run_sync(download)
        except (ClientError, BotoCoreError) as exc:
            raise ObjectStorageUnavailable from exc

    def close(self) -> None:
        self.client.close()
        if self.signer is not None:
            self.signer.close()
