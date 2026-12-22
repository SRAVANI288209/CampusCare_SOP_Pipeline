"""Built-in SQLite vector store for RAG (default, zero-setup) with optional Qdrant remote backend.

Stores L2-normalized embeddings and metadata directly in the existing SQLite database
(`rag_vectors` table), so no external server, Docker container, or extra package is needed.
If QDRANT_URL is set, QdrantVectorStore is used instead.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import load_env, resolve_path
from research.qdrant_store import (
    DEFAULT_COLLECTION,
    DEFAULT_DIM,
    QdrantVectorStore,
    _cosine,
    _point_id,
    embed_text,
    source_to_chunks,
)
from research.supabase_store import SupabaseVectorStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_rag_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rag_vectors (
          id TEXT PRIMARY KEY,
          collection TEXT NOT NULL,
          execution_id TEXT DEFAULT '',
          source_id TEXT DEFAULT '',
          vector_json TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rag_vectors_coll_exec ON rag_vectors(collection, execution_id)"
    )


class SQLiteVectorStore:
    """Zero-setup persistent vector store backed by SQLite (`rag_vectors` table)."""

    def __init__(
        self,
        db_path: str | Path,
        collection: str = DEFAULT_COLLECTION,
        dim: int = DEFAULT_DIM,
    ):
        self.db_path = str(db_path)
        self.collection = (collection or DEFAULT_COLLECTION).strip()
        self.dim = dim
        self.backend = "sqlite"
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                _ensure_rag_table(conn)
                conn.commit()
            finally:
                conn.close()

    def upsert_chunks(self, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        """Embed and persist chunks directly in SQLite."""
        if not chunks:
            return {"backend": self.backend, "collection": self.collection, "upserted": 0}
        now = _now()
        rows = []
        for c in chunks:
            payload = c.get("payload", {"text": c["text"]})
            vec = embed_text(c["text"], dim=self.dim)
            rows.append(
                (
                    _point_id(f"{self.collection}:{c['id']}"),
                    self.collection,
                    str(payload.get("execution_id") or ""),
                    str(payload.get("source_id") or ""),
                    json.dumps(vec),
                    json.dumps(payload),
                    now,
                )
            )
        with self._lock:
            conn = self._connect()
            try:
                _ensure_rag_table(conn)
                conn.executemany(
                    """
                    INSERT INTO rag_vectors (id, collection, execution_id, source_id, vector_json, payload_json, updated_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                      execution_id=excluded.execution_id,
                      source_id=excluded.source_id,
                      vector_json=excluded.vector_json,
                      payload_json=excluded.payload_json,
                      updated_at=excluded.updated_at
                    """,
                    rows,
                )
                conn.commit()
            finally:
                conn.close()
        return {"backend": self.backend, "collection": self.collection, "upserted": len(rows)}

    def search(
        self,
        query: str,
        top_k: int = 4,
        execution_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve top-k semantically similar evidence chunks using cosine similarity."""
        qvec = embed_text(query, dim=self.dim)
        limit = max(1, min(int(top_k), 20))
        with self._lock:
            conn = self._connect()
            try:
                _ensure_rag_table(conn)
                if execution_id:
                    rows = conn.execute(
                        "SELECT id, vector_json, payload_json FROM rag_vectors WHERE collection=? AND execution_id=?",
                        (self.collection, execution_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, vector_json, payload_json FROM rag_vectors WHERE collection=?",
                        (self.collection,),
                    ).fetchall()
            finally:
                conn.close()

        scored: list[dict[str, Any]] = []
        for r in rows:
            vec = json.loads(r["vector_json"] or "[]")
            payload = json.loads(r["payload_json"] or "{}")
            sim = _cosine(qvec, vec)
            scored.append({"id": r["id"], "score": round(sim, 4), "payload": payload})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    def collection_info(self) -> dict[str, Any]:
        """Return SQLite vector store metadata and total stored vector count."""
        with self._lock:
            conn = self._connect()
            try:
                _ensure_rag_table(conn)
                count = conn.execute(
                    "SELECT COUNT(*) FROM rag_vectors WHERE collection=?",
                    (self.collection,),
                ).fetchone()[0]
            finally:
                conn.close()
        return {
            "backend": self.backend,
            "configured": True,
            "url": self.db_path,
            "api_key_configured": False,
            "collection": self.collection,
            "vectors_count": int(count),
            "dim": self.dim,
            "status": "ok",
            "note": "Stored in SQLite (rag_vectors table). Zero external server required. Set QDRANT_URL only if you want remote Qdrant.",
        }


def create_vector_store(
    config: dict | None = None,
    db_path: str | Path | None = None,
    collection: str | None = None,
):
    """Return SupabaseVectorStore (if configured), QdrantVectorStore (if explicitly chosen), or SQLiteVectorStore (default)."""
    load_env()
    cfg = config or {}
    qcfg = cfg.get("qdrant", {})
    scfg = cfg.get("supabase", {})
    vcfg = cfg.get("vector_store", {})
    backend = (os.environ.get("VECTOR_DB_BACKEND") or vcfg.get("backend") or "sqlite").strip().lower()
    coll = (
        collection
        or os.environ.get("SUPABASE_VECTOR_COLLECTION")
        or os.environ.get("QDRANT_COLLECTION")
        or vcfg.get("collection")
        or scfg.get("collection")
        or qcfg.get("collection")
        or DEFAULT_COLLECTION
    ).strip()

    supabase_url = (os.environ.get("SUPABASE_URL") or scfg.get("url") or "").strip()
    supabase_key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_KEY")
        or os.environ.get("SUPABASE_ANON_KEY")
        or ""
    ).strip()
    if backend == "supabase" or (backend not in ("sqlite", "sqlite_only", "qdrant") and supabase_url and supabase_key):
        return SupabaseVectorStore(url=supabase_url, api_key=supabase_key, collection=coll)

    qdrant_url = (os.environ.get("QDRANT_URL") or qcfg.get("url") or "").strip()
    if backend == "qdrant" and qdrant_url:
        return QdrantVectorStore(url=qdrant_url, collection=coll)

    resolved_db = db_path or vcfg.get("db_path") or cfg.get("paths", {}).get("db") or "database/crisis_sop.db"
    if str(resolved_db) != ":memory:":
        resolved_db = resolve_path(resolved_db)
    return SQLiteVectorStore(db_path=resolved_db, collection=coll)


__all__ = [
    "SQLiteVectorStore",
    "SupabaseVectorStore",
    "QdrantVectorStore",
    "create_vector_store",
    "source_to_chunks",
    "embed_text",
]
