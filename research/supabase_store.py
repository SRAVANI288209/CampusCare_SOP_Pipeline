"""Supabase pgvector REST store using httpx (zero extra SDK dependencies).

Reads credentials from environment variables only (never logged or exposed):
- SUPABASE_URL: e.g. https://xxxx.supabase.co
- SUPABASE_SERVICE_ROLE_KEY (preferred server-side) or SUPABASE_KEY / SUPABASE_ANON_KEY
- Optional SUPABASE_VECTOR_COLLECTION (default: crisis_sop_evidence)

Run database/supabase_pgvector.sql once in the Supabase SQL Editor to enable pgvector
and create the rag_vectors table + match_rag_vectors RPC function.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import httpx

from config import load_env
from research.qdrant_store import DEFAULT_COLLECTION, DEFAULT_DIM, _point_id, embed_text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pgvector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


def _parse_content_range_count(header_val: str | None) -> int:
    if not header_val or "/" not in header_val:
        return 0
    total = header_val.rsplit("/", 1)[-1].strip()
    return int(total) if total.isdigit() else 0


class SupabaseVectorStore:
    """Persistent cloud vector store backed by Supabase Postgres + pgvector REST API."""

    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        collection: str = DEFAULT_COLLECTION,
        dim: int = DEFAULT_DIM,
        timeout: float = 12.0,
    ):
        load_env()
        self.url = (url if url is not None else os.environ.get("SUPABASE_URL", "")).strip().rstrip("/")
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = (
                os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
                or os.environ.get("SUPABASE_KEY")
                or os.environ.get("SUPABASE_ANON_KEY")
                or ""
            ).strip()
        self.collection = (
            collection
            or os.environ.get("SUPABASE_VECTOR_COLLECTION")
            or DEFAULT_COLLECTION
        ).strip()
        self.dim = dim
        self.timeout = timeout
        self.backend = "supabase"
        self._last_error: str | None = None

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "apikey": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
        }
        if extra:
            h.update(extra)
        return h

    def upsert_chunks(self, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        """Embed and upsert chunks into Supabase public.rag_vectors via PostgREST."""
        if not chunks:
            return {"backend": self.backend, "collection": self.collection, "upserted": 0}
        if not self.url or not self.api_key:
            self._last_error = "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY / SUPABASE_KEY is not set."
            return {"backend": self.backend, "collection": self.collection, "upserted": 0, "error": self._last_error}

        now = _now()
        rows = []
        for c in chunks:
            payload = c.get("payload", {"text": c["text"]})
            vec = embed_text(c["text"], dim=self.dim)
            rows.append(
                {
                    "id": _point_id(f"{self.collection}:{c['id']}"),
                    "collection": self.collection,
                    "execution_id": str(payload.get("execution_id") or ""),
                    "source_id": str(payload.get("source_id") or ""),
                    "embedding": _pgvector_literal(vec),
                    "payload": payload,
                    "updated_at": now,
                }
            )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.post(
                    f"{self.url}/rest/v1/rag_vectors?on_conflict=id",
                    headers=self._headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                    json=rows,
                )
                r.raise_for_status()
            self._last_error = None
            return {"backend": self.backend, "collection": self.collection, "upserted": len(rows)}
        except Exception as e:
            self._last_error = str(e)
            return {"backend": self.backend, "collection": self.collection, "upserted": 0, "error": self._last_error}

    def search(
        self,
        query: str,
        top_k: int = 4,
        execution_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Run pgvector cosine similarity search via the match_rag_vectors RPC."""
        if not self.url or not self.api_key:
            self._last_error = "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY / SUPABASE_KEY is not set."
            return []
        qvec = embed_text(query, dim=self.dim)
        limit = max(1, min(int(top_k), 20))
        body = {
            "query_embedding": _pgvector_literal(qvec),
            "match_collection": self.collection,
            "match_execution_id": execution_id or None,
            "match_count": limit,
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.post(
                    f"{self.url}/rest/v1/rpc/match_rag_vectors",
                    headers=self._headers(),
                    json=body,
                )
                r.raise_for_status()
                rows = r.json() if r.content else []
            self._last_error = None
            return [
                {
                    "id": row.get("id"),
                    "score": round(float(row.get("score", 0.0)), 4),
                    "payload": row.get("payload") or {},
                }
                for row in rows
            ]
        except Exception as e:
            self._last_error = str(e)
            return []

    def collection_info(self) -> dict[str, Any]:
        """Return Supabase pgvector status and exact vector count (never exposes API keys)."""
        if not self.url or not self.api_key:
            return {
                "backend": self.backend,
                "configured": False,
                "url": self.url,
                "api_key_configured": bool(self.api_key),
                "collection": self.collection,
                "vectors_count": 0,
                "dim": self.dim,
                "status": "not_configured",
                "note": "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_KEY), then run database/supabase_pgvector.sql.",
            }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.head(
                    f"{self.url}/rest/v1/rag_vectors?collection=eq.{self.collection}&select=id",
                    headers=self._headers({"Prefer": "count=exact"}),
                )
                r.raise_for_status()
                count = _parse_content_range_count(r.headers.get("content-range"))
            self._last_error = None
            return {
                "backend": self.backend,
                "configured": True,
                "url": self.url,
                "api_key_configured": True,
                "collection": self.collection,
                "vectors_count": count,
                "dim": self.dim,
                "status": "ok",
                "note": "Stored in Supabase Postgres (pgvector rag_vectors table).",
            }
        except Exception as e:
            self._last_error = str(e)
            return {
                "backend": self.backend,
                "configured": True,
                "url": self.url,
                "api_key_configured": True,
                "collection": self.collection,
                "vectors_count": 0,
                "dim": self.dim,
                "status": "error",
                "note": f"Supabase check failed: {self._last_error}",
            }
