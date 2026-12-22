"""Qdrant vector store integration for grounded RAG rechecks.

Supports two backends with the exact same interface:
1. Remote Qdrant (Cloud or self-hosted Docker) via REST API when QDRANT_URL is set.
   Reads optional QDRANT_API_KEY from environment (never persisted or exposed).
2. Local Qdrant-compatible persistent vector store (JSON + cosine similarity)
   when QDRANT_URL is not set, so offline/mock/serverless runs work out of the box.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any

import httpx

from config import load_env, resolve_path

DEFAULT_COLLECTION = "crisis_sop_evidence"
DEFAULT_DIM = 128
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def embed_text(text: str, dim: int = DEFAULT_DIM) -> list[float]:
    """Deterministic L2-normalized hashed bag-of-words + bigram embedding."""
    vec = [0.0] * dim
    tokens = _TOKEN_RE.findall(str(text or "").lower())
    if not tokens:
        return vec
    features = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    for feat in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(h, "little")
        idx = val % dim
        sign = 1.0 if ((val >> 16) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _point_id(raw_id: str) -> str:
    """Qdrant requires UUID or unsigned int point IDs; derive a stable UUIDv5."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"crisis-sop:{raw_id}"))


def source_to_chunks(sources: list[dict], execution_id: str = "") -> list[dict[str, Any]]:
    """Convert normalized source registry entries into RAG vector chunks."""
    chunks: list[dict[str, Any]] = []
    for src in sources:
        sid = src.get("source_id") or ""
        if not sid:
            continue
        status = str(src.get("status") or src.get("verification_status") or "unverified")
        text = " | ".join(
            part for part in (
                f"Source {sid}",
                src.get("title", ""),
                src.get("organization", ""),
                f"Year: {src.get('publication_date') or src.get('publication_year') or 'N/A'}",
                f"Jurisdiction: {src.get('jurisdiction') or 'UNSPECIFIED'}",
                f"Type: {src.get('source_type') or src.get('evidence_type') or 'guidance'}",
                f"Provision: {src.get('provision') or 'TO_BE_CONFIRMED'}",
                f"Status: {status}",
                src.get("notes") or "",
            )
            if part
        )
        chunks.append(
            {
                "id": f"{execution_id}:{sid}" if execution_id else sid,
                "text": text,
                "payload": {
                    "execution_id": execution_id,
                    "source_id": sid,
                    "title": src.get("title", ""),
                    "organization": src.get("organization", ""),
                    "jurisdiction": src.get("jurisdiction") or "UNSPECIFIED",
                    "provision": src.get("provision") or "",
                    "url": src.get("url") or "",
                    "source_type": src.get("source_type") or src.get("evidence_type") or "guidance",
                    "status": status,
                    "text": text,
                },
            }
        )
    return chunks


class QdrantVectorStore:
    """Qdrant REST client with automatic local Qdrant-compatible fallback."""

    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        collection: str = DEFAULT_COLLECTION,
        local_path: str | Path | None = None,
        dim: int = DEFAULT_DIM,
        timeout: float = 10.0,
    ):
        load_env()
        self.url = (url if url is not None else os.environ.get("QDRANT_URL", "")).strip().rstrip("/")
        self.api_key = (api_key if api_key is not None else os.environ.get("QDRANT_API_KEY", "")).strip()
        self.collection = (collection or os.environ.get("QDRANT_COLLECTION") or DEFAULT_COLLECTION).strip()
        self.dim = dim
        self.timeout = timeout
        default_dir = Path("/tmp/crisis_sop/qdrant_local") if os.environ.get("VERCEL") else resolve_path("database/qdrant_local")
        self.local_dir = Path(local_path) if local_path else default_dir
        self.local_file = self.local_dir / f"{self.collection}.json"
        self.backend = "qdrant_remote" if self.url else "qdrant_local"
        self._last_error: str | None = None

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["api-key"] = self.api_key
        return h

    def _ensure_remote_collection(self, client: httpx.Client) -> None:
        resp = client.get(f"{self.url}/collections/{self.collection}", headers=self._headers())
        if resp.status_code == 200:
            return
        create = client.put(
            f"{self.url}/collections/{self.collection}",
            headers=self._headers(),
            json={"vectors": {"size": self.dim, "distance": "Cosine"}},
        )
        create.raise_for_status()

    def _read_local(self) -> dict[str, dict[str, Any]]:
        if not self.local_file.exists():
            return {}
        try:
            data = json.loads(self.local_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_local(self, points: dict[str, dict[str, Any]]) -> None:
        self.local_dir.mkdir(parents=True, exist_ok=True)
        self.local_file.write_text(json.dumps(points, indent=2), encoding="utf-8")

    def upsert_chunks(self, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        """Embed and store chunks in Qdrant (falls back to local store if remote unreachable)."""
        if not chunks:
            return {"backend": self.backend, "collection": self.collection, "upserted": 0}

        points_payload = [
            {
                "id": _point_id(c["id"]),
                "vector": embed_text(c["text"], dim=self.dim),
                "payload": c.get("payload", {"text": c["text"]}),
            }
            for c in chunks
        ]

        if self.url:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    self._ensure_remote_collection(client)
                    r = client.put(
                        f"{self.url}/collections/{self.collection}/points?wait=true",
                        headers=self._headers(),
                        json={"points": points_payload},
                    )
                    r.raise_for_status()
                self.backend = "qdrant_remote"
                self._last_error = None
                return {"backend": self.backend, "collection": self.collection, "upserted": len(points_payload)}
            except Exception as e:
                self._last_error = str(e)
                self.backend = "qdrant_local_fallback"

        store = self._read_local()
        for pt in points_payload:
            store[pt["id"]] = pt
        self._write_local(store)
        return {
            "backend": self.backend,
            "collection": self.collection,
            "upserted": len(points_payload),
            "fallback_reason": self._last_error,
        }

    def search(
        self,
        query: str,
        top_k: int = 4,
        execution_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve top-k semantically similar evidence chunks from Qdrant."""
        qvec = embed_text(query, dim=self.dim)
        limit = max(1, min(int(top_k), 20))

        if self.url and self.backend == "qdrant_remote":
            try:
                body: dict[str, Any] = {"vector": qvec, "limit": limit, "with_payload": True}
                if execution_id:
                    body["filter"] = {
                        "must": [{"key": "execution_id", "match": {"value": execution_id}}]
                    }
                with httpx.Client(timeout=self.timeout) as client:
                    r = client.post(
                        f"{self.url}/collections/{self.collection}/points/search",
                        headers=self._headers(),
                        json=body,
                    )
                    r.raise_for_status()
                    hits = r.json().get("result", [])
                return [
                    {
                        "id": h.get("id"),
                        "score": round(float(h.get("score", 0.0)), 4),
                        "payload": h.get("payload", {}),
                    }
                    for h in hits
                ]
            except Exception as e:
                self._last_error = str(e)
                self.backend = "qdrant_local_fallback"

        store = self._read_local()
        scored: list[dict[str, Any]] = []
        for pt in store.values():
            payload = pt.get("payload", {})
            if execution_id and payload.get("execution_id") != execution_id:
                continue
            sim = _cosine(qvec, pt.get("vector", []))
            scored.append({"id": pt["id"], "score": round(sim, 4), "payload": payload})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    def collection_info(self) -> dict[str, Any]:
        """Return backend, collection name, vector count, and connection status (never exposes API keys)."""
        if self.url:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    r = client.get(f"{self.url}/collections/{self.collection}", headers=self._headers())
                    if r.status_code == 200:
                        info = r.json().get("result", {})
                        return {
                            "backend": "qdrant_remote",
                            "configured": True,
                            "url": self.url,
                            "api_key_configured": bool(self.api_key),
                            "collection": self.collection,
                            "vectors_count": info.get("points_count", info.get("vectors_count", 0)),
                            "dim": self.dim,
                            "status": "ok",
                        }
            except Exception as e:
                self._last_error = str(e)

        store = self._read_local()
        return {
            "backend": "qdrant_local_fallback" if self.url else "qdrant_local",
            "configured": bool(self.url),
            "url": self.url or str(self.local_file),
            "api_key_configured": bool(self.api_key),
            "collection": self.collection,
            "vectors_count": len(store),
            "dim": self.dim,
            "status": "ok" if not self._last_error else "fallback",
            "note": self._last_error or "Using local Qdrant-compatible vector store. Set QDRANT_URL to connect to Qdrant Cloud/Docker.",
        }
