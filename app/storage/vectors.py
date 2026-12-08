import hashlib
import logging
import math
from dataclasses import dataclass
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..core.config import Settings
from ..core.telemetry import model_call, record_usage

logger = logging.getLogger("tci").getChild(__name__)


class VectorIndexUnavailable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class VectorMatch:
    document_id: UUID
    ordinal: int
    score: float


class VectorIndex:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, sessions: async_sessionmaker) -> None:
        self.client = client
        self.sessions = sessions
        self.base_url = str(settings.embedding_base_url).rstrip("/")
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions
        self.embedding_headers = {}
        if settings.embedding_api_key:
            self.embedding_headers["Authorization"] = "Bearer " + settings.embedding_api_key.get_secret_value()
        self.fingerprint = hashlib.sha256(
            f"{self.base_url}|{self.model}|{self.dimensions}".encode()
        ).hexdigest()

    async def embed(self, chunks: list[str]) -> list[list[float]]:
        with model_call("embedding", self.model) as usage:
            response = await self.client.post(
                f"{self.base_url}/embeddings", headers=self.embedding_headers,
                json={"model": self.model, "input": chunks},
            )
            response.raise_for_status()
            payload = response.json()
            record_usage(usage, payload)
            records = payload["data"]
            if len(records) != len(chunks):
                raise VectorIndexUnavailable
            # Gemini's compatibility endpoint can omit the zero-valued index.
            indices = [record.get("index", 0) for record in records]
            if any(type(index) is not int for index in indices) or sorted(indices) != list(range(len(chunks))):
                raise VectorIndexUnavailable
            records = [record for _, record in sorted(zip(indices, records), key=lambda pair: pair[0])]
            vectors = [record["embedding"] for record in records]
            if any(
                len(vector) != self.dimensions or not all(math.isfinite(value) for value in vector)
                for vector in vectors
            ):
                raise VectorIndexUnavailable
            return vectors

    async def index(self, document_id: UUID, chunks: list[tuple[int, str]]) -> None:
        stage = "embedding_request"
        try:
            rows = []
            for start in range(0, len(chunks), 16):
                batch = chunks[start:start + 16]
                vectors = await self.embed([content for _, content in batch])
                rows.extend({
                    "document_id": document_id,
                    "ordinal": ordinal,
                    "fingerprint": self.fingerprint,
                    "embedding": str(vector),
                } for (ordinal, _), vector in zip(batch, vectors, strict=True))
            stage = "pgvector_write"
            async with self.sessions.begin() as session:
                await session.execute(text("""
                    INSERT INTO document_chunk_embeddings (document_id, ordinal, fingerprint, embedding)
                    VALUES (:document_id, :ordinal, :fingerprint, CAST(:embedding AS vector))
                    ON CONFLICT (document_id, ordinal, fingerprint)
                    DO UPDATE SET embedding = EXCLUDED.embedding
                """), rows)
        except (VectorIndexUnavailable, SQLAlchemyError, httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError) as exc:
            logger.warning("vector_index_stage_failed", extra={"event_fields": {
                "document_id": str(document_id),
                "stage": stage,
                "exception": type(exc).__name__,
                "upstream_status": exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None,
            }})
            raise VectorIndexUnavailable from exc

    async def search(self, knowledge_base_id: UUID | list[UUID], query: str, limit: int) -> list[VectorMatch]:
        try:
            async with self.sessions() as session:
                base_ids = [knowledge_base_id] if isinstance(knowledge_base_id, UUID) else knowledge_base_id
                params = {"base_ids": base_ids, "fingerprint": self.fingerprint}
                eligible = """
                    FROM document_chunk_embeddings AS e
                    JOIN documents AS d ON d.id = e.document_id
                    JOIN ingestion_jobs AS j ON j.document_id = d.id
                    WHERE d.knowledge_base_id = ANY(CAST(:base_ids AS uuid[])) AND d.storage_status = 'stored'
                      AND d.superseded_at IS NULL AND j.status = 'ready' AND e.fingerprint = :fingerprint
                """
                if not await session.scalar(text("SELECT 1 " + eligible + " LIMIT 1"), params):
                    return []
            vector, = await self.embed([query])
            async with self.sessions() as session:
                result = await session.execute(text("""
                    SELECT e.document_id, e.ordinal,
                           1 - (e.embedding <=> CAST(:embedding AS vector)) AS score
                """ + eligible + " ORDER BY score DESC, e.document_id, e.ordinal LIMIT :limit"),
                    {**params, "embedding": str(vector), "limit": limit},
                )
                return [VectorMatch(row.document_id, row.ordinal, row.score)
                        for row in result if math.isfinite(row.score)]
        except (SQLAlchemyError, httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError) as exc:
            raise VectorIndexUnavailable from exc
